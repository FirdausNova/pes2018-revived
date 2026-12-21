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
TCP_IDLE_TIMEOUT = 300.0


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
        self._bg_tasks: set[asyncio.Task[object]] = set()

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
        self.dispatcher.clear_login_leases()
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

    def flush_all_pushes(self) -> None:
        """Schedule an immediate flush of queued pushes across all active TCP sessions."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(self._flush_other_pushes(""))

    def schedule_playoff_match_start(self, compe_id: int, delay_sec: float = 15.0) -> None:
        """Sync Playoff MenuMode=3, then push CMD_WATCH_COMPLG_MATCH_START when countdown ends."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        async def _fire() -> None:
            wait = max(0.0, float(delay_sec))
            pre_wait = max(0.0, wait - 1.5)
            if pre_wait > 0:
                await asyncio.sleep(pre_wait)
            if self.dispatcher.broadcast_playoff_menu_sync(compe_id) > 0:
                await self._flush_other_pushes("")
            if wait > pre_wait:
                await asyncio.sleep(wait - pre_wait)
            if self.dispatcher.broadcast_playoff_match_start(compe_id) > 0:
                await self._flush_other_pushes("")

        task = loop.create_task(_fire())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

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
        for t in list(self._bg_tasks):
            t.cancel()
        self._bg_tasks.clear()
        self.kick_all_sessions()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _send_keepalive(self, session: ClientSession, writer: asyncio.StreamWriter) -> None:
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

    async def _send_messages(
        self,
        session: ClientSession,
        writer: asyncio.StreamWriter,
        messages: list[dict],
        *,
        enhanced: bool,
    ) -> None:
        for msg in messages:
            out_frames, session.seq_out = encode_message_frames(
                msg,
                session.seq_out,
                self.blowfish,
                self.aes,
                enhanced=enhanced,
            )
            for wire in out_frames:
                writer.write(wire)
        await writer.drain()

    async def _flush_other_pushes(self, sender_peer: str) -> None:
        for other_peer, (other_sess, other_writer) in list(self.active_sessions.items()):
            if other_peer == sender_peer or not other_sess.pending_pushes:
                continue
            pushes = list(other_sess.pending_pushes)
            other_sess.pending_pushes.clear()
            try:
                for pmsg in pushes:
                    log.info("[%s] <- PUSH %s (rqid=0)", other_peer, pmsg.get("msgid"))
                await self._send_messages(
                    other_sess,
                    other_writer,
                    pushes,
                    enhanced=other_sess.enhanced_mode,
                )
            except Exception:
                log.debug("[%s] Failed flushing push to peer; closing dead socket", other_peer)
                try:
                    other_writer.close()
                except Exception:
                    pass

    async def _process_frame(
        self,
        session: ClientSession,
        writer: asyncio.StreamWriter,
        assembler: MioMessageAssembler,
        frame: object,
    ) -> bool:
        """Process one decoded MIO frame; return True if connection should close."""
        if frame.msg_id == MSGID_KEEPALIVE:  # type: ignore[attr-defined]
            await self._send_keepalive(session, writer)
            return False

        has_msg, payload = assembler.feed(frame)  # type: ignore[arg-type]
        if not has_msg:
            return False
        if not isinstance(payload, dict):
            raise MioProtocolError(f"Expected MessagePack map, got {type(payload).__name__}")

        session.enhanced_mode = frame.enhanced  # type: ignore[attr-defined]
        resp = self.dispatcher.dispatch(session, payload)
        messages_to_send = [resp]
        if session.pending_pushes:
            for pmsg in session.pending_pushes:
                log.info("[%s] <- PUSH %s (rqid=0)", session.peer, pmsg.get("msgid"))
            messages_to_send.extend(session.pending_pushes)
            session.pending_pushes.clear()
        await self._send_messages(session, writer, messages_to_send, enhanced=frame.enhanced)  # type: ignore[attr-defined]
        await self._flush_other_pushes(session.peer)
        return payload.get("msgid") == "CMD_DISCONNECT"

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        peer_info = writer.get_extra_info("peername")
        peer = f"{peer_info[0]}:{peer_info[1]}" if peer_info else "unknown"
        peer_ip = str(peer_info[0]) if peer_info else "unknown"
        max_per_ip = int(getattr(self.cfg, "max_tcp_connections_per_ip", 0) or 0)
        if max_per_ip > 0:
            active_same_ip = sum(1 for p in self.active_sessions if p.rsplit(":", 1)[0] == peer_ip)
            if active_same_ip >= max_per_ip:
                log.warning("[%s] TCP connection cap reached (%d/%d for IP %s)", peer, active_same_ip, max_per_ip, peer_ip)
                writer.close()
                await writer.wait_closed()
                return
        session = ClientSession(peer=peer)
        assembler = MioMessageAssembler()
        buf = bytearray()

        log.info("[%s] TCP connected", peer)
        self.active_sessions[peer] = (session, writer)
        try:
            while True:
                chunk = await asyncio.wait_for(reader.read(4096), timeout=TCP_IDLE_TIMEOUT)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > MAX_RECV_BUFFER:
                    raise MioProtocolError(f"Receive buffer exceeded {MAX_RECV_BUFFER} bytes")

                while True:
                    frame = parse_frame_from_buffer(buf, self.blowfish, self.aes)
                    if frame is None:
                        break
                    if await self._process_frame(session, writer, assembler, frame):
                        return
                if not buf:
                    buf = bytearray()
        except asyncio.TimeoutError:
            log.info("[%s] TCP idle timeout after %.0fs; closing session", peer, TCP_IDLE_TIMEOUT)
        except (MioProtocolError, ConnectionResetError, BrokenPipeError) as exc:
            log.warning("[%s] Protocol/connection closed: %s", peer, exc)
        except Exception:
            log.exception("[%s] Unhandled error in TCP client loop", peer)
        finally:
            assembler._reset()
            buf.clear()
            self.active_sessions.pop(peer, None)
            self.dispatcher.cleanup_session(session)
            await self._flush_other_pushes(peer)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
            log.info("[%s] TCP disconnected", peer)
