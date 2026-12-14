"""Asyncio TCP server for PES 2018 Gate/Account/Menu/Lobby (port 10000)."""

from __future__ import annotations

import asyncio
import logging

from .config import MSGID_KEEPALIVE, ServerConfig
from .crypto import NclCryptAes, NclCryptBlowfish
from .handlers import ClientSession, CommandDispatcher
from .mio import (
    MioMessageAssembler,
    MioProtocolError,
    encode_message_frames,
    parse_frame_from_buffer,
    serialize_frame,
)

log = logging.getLogger("pes18.tcp")

MAX_RECV_BUFFER = 256 * 1024


class Pes18TcpServer:
    def __init__(
        self,
        cfg: ServerConfig,
        dispatcher: CommandDispatcher,
        aes_key: bytes | None = None,
    ) -> None:
        self.cfg = cfg
        self.dispatcher = dispatcher
        self.blowfish = NclCryptBlowfish()
        self.aes = NclCryptAes(aes_key) if aes_key else None
        self._server: asyncio.AbstractServer | None = None
        self.active_sessions: dict[str, tuple[ClientSession, asyncio.StreamWriter]] = {}

    def list_active_sessions(self) -> list[dict[str, object]]:
        out: list[dict[str, object]] = []
        for peer, (sess, _) in list(self.active_sessions.items()):
            out.append(
                {
                    "peer": peer,
                    "username": sess.username,
                    "account_id": sess.account_id,
                    "current_pid": sess.current_pid,
                }
            )
        return out

    def kick_all_sessions(self) -> int:
        count = 0
        for peer, (sess, writer) in list(self.active_sessions.items()):
            self.dispatcher.cleanup_session(sess)
            try:
                writer.close()
            except Exception:
                pass
            self.active_sessions.pop(peer, None)
            count += 1
        if count:
            log.info("Kicked %d active TCP session(s) via server-side logout", count)
        return count

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._handle_client,
            host=self.cfg.bind_host,
            port=self.cfg.gate_tcp_port,
        )
        addrs = ", ".join(str(s.getsockname()) for s in (self._server.sockets or []))
        log.info("PES 2018 Gate/Lobby TCP server listening on %s", addrs)

    @property
    def bound_port(self) -> int:
        if not self._server or not self._server.sockets:
            return self.cfg.gate_tcp_port
        return int(self._server.sockets[0].getsockname()[1])

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        peer_info = writer.get_extra_info("peername")
        peer = f"{peer_info[0]}:{peer_info[1]}" if peer_info else "unknown"
        session = ClientSession(peer=peer)
        assembler = MioMessageAssembler()
        buf = bytearray()

        log.info("[%s] TCP connected", peer)
        self.active_sessions[peer] = (session, writer)
        try:
            while True:
                chunk = await reader.read(4096)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > MAX_RECV_BUFFER:
                    raise MioProtocolError(f"Receive buffer exceeded {MAX_RECV_BUFFER} bytes")

                while True:
                    frame = parse_frame_from_buffer(buf, self.blowfish, self.aes)
                    if frame is None:
                        break

                    if frame.msg_id == MSGID_KEEPALIVE:
                        reply = serialize_frame(
                            MSGID_KEEPALIVE,
                            session.seq_out,
                            b"",
                            self.blowfish,
                            self.aes,
                        )
                        session.seq_out += 1
                        writer.write(reply)
                        await writer.drain()
                        continue

                    has_msg, payload = assembler.feed(frame)
                    if not has_msg:
                        continue
                    if not isinstance(payload, dict):
                        raise MioProtocolError(f"Expected MessagePack map, got {type(payload).__name__}")

                    session.enhanced_mode = frame.enhanced
                    resp = self.dispatcher.dispatch(session, payload)
                    messages_to_send = [resp]
                    if session.pending_pushes:
                        for pmsg in session.pending_pushes:
                            log.info("[%s] <- PUSH %s (rqid=0)", peer, pmsg.get("msgid"))
                        messages_to_send.extend(session.pending_pushes)
                        session.pending_pushes.clear()
                    for msg in messages_to_send:
                        out_frames, session.seq_out = encode_message_frames(
                            msg,
                            session.seq_out,
                            self.blowfish,
                            self.aes,
                            enhanced=frame.enhanced,
                        )
                        for wire in out_frames:
                            writer.write(wire)
                    await writer.drain()

                    # Flush any real-time WatchList pushes queued for other connected sessions
                    for other_peer, (other_sess, other_writer) in list(self.active_sessions.items()):
                        if other_peer == peer or not other_sess.pending_pushes:
                            continue
                        pushes = list(other_sess.pending_pushes)
                        other_sess.pending_pushes.clear()
                        try:
                            for pmsg in pushes:
                                log.info("[%s] <- PUSH %s (rqid=0)", other_peer, pmsg.get("msgid"))
                                p_frames, other_sess.seq_out = encode_message_frames(
                                    pmsg,
                                    other_sess.seq_out,
                                    self.blowfish,
                                    self.aes,
                                    enhanced=other_sess.enhanced_mode,
                                )
                                for wire in p_frames:
                                    other_writer.write(wire)
                            await other_writer.drain()
                        except Exception:
                            log.debug("[%s] Failed flushing push to peer", other_peer)

                    if payload.get("msgid") == "CMD_DISCONNECT":
                        return
        except (MioProtocolError, ConnectionResetError, BrokenPipeError) as exc:
            log.warning("[%s] Protocol/connection closed: %s", peer, exc)
        except Exception:
            log.exception("[%s] Unhandled error in TCP client loop", peer)
        finally:
            self.active_sessions.pop(peer, None)
            self.dispatcher.cleanup_session(session)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
            log.info("[%s] TCP disconnected", peer)
