"""PES 2018 Revived — Python Opponent Simulator (Real NclMio TCP Protocol).

Modes:
  - simulate : Spawns 2 encrypted clients (Host + Bot) and runs a full 2-player
               Lobby -> Block -> Room -> Join -> PlayerList -> Chat -> EntryGame flow.
  - host     : Logs in as BotOpponent, creates a room in Lobby 1 / Block 1, and
               waits online (with heartbeats) for a real PES2018.exe player to join.
  - join     : Logs in as BotOpponent, watches Lobby 1 / Block 1, and auto-joins
               the first room created by a real PES2018.exe player.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import logging
import socket
import struct
import sys
from pathlib import Path
from typing import Any

# Allow running directly as `python tools/bot_opponent.py` from repo root
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pes18_server.config import RESULT_OK
from pes18_server.crypto import NclCryptBlowfish
from pes18_server.mio import (
    MioMessageAssembler,
    encode_message_frames,
    parse_frame_from_buffer,
)
from pes18_server.msgpack_codec import packb, unpackb

log = logging.getLogger("pes18.bot")


class Pes18BotClient:
    def __init__(self, host: str, port: int, username: str, player_name: str) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.player_name = player_name
        self.bf = NclCryptBlowfish()
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None
        self.seq = 1
        self.rqid = 1
        self.pid: int = 0
        self._buf = bytearray()
        self._asm = MioMessageAssembler()

    async def connect(self) -> None:
        self.reader, self.writer = await asyncio.open_connection(self.host, self.port)
        log.info("[%s] Connected to %s:%d", self.player_name, self.host, self.port)

    async def close(self) -> None:
        if self.writer is not None:
            try:
                await self.rpc("CMD_DISCONNECT", svrtype="P2PMATCH", logoutstat=0)
            except Exception:
                pass
            self.writer.close()
            try:
                await self.writer.wait_closed()
            except Exception:
                pass
            self.writer = None
            self.reader = None

    async def rpc(self, msgid: str, svrtype: str = "P2PMATCH", **kwargs: Any) -> dict[str, Any]:
        assert self.reader is not None and self.writer is not None
        req_rqid = self.rqid
        payload: dict[str, Any] = {
            "msgid": msgid,
            "rqid": req_rqid,
            "svrtype": svrtype,
            "client": "WIN",
            **kwargs,
        }
        self.rqid += 1
        frames, self.seq = encode_message_frames(payload, self.seq, self.bf, enhanced=False)
        for wire in frames:
            self.writer.write(wire)
        await self.writer.drain()

        while True:
            while True:
                frame = parse_frame_from_buffer(self._buf, self.bf)
                if frame is None:
                    break
                ok, msg = self._asm.feed(frame)
                if ok:
                    if not isinstance(msg, dict):
                        raise ValueError(f"Expected dict response for {msgid}, got {type(msg).__name__}")
                    if int(msg.get("rqid", -1)) == req_rqid:
                        return msg
            chunk = await asyncio.wait_for(self.reader.read(4096), timeout=5.0)
            if not chunk:
                raise ConnectionError(f"[{self.player_name}] Server closed connection during {msgid}")
            self._buf.extend(chunk)

    async def login_and_enter_block(self, lobby_id: int = 1, block_id: int = 1) -> None:
        r = await self.rpc("CMD_GET_CHALLENGECODE", svrtype="ACCOUNT")
        assert r["result"] == RESULT_OK, f"Challenge failed: {r}"

        r = await self.rpc("CMD_LOGIN", svrtype="ACCOUNT", username=self.username)
        assert r["result"] == RESULT_OK, f"Login failed: {r}"

        r = await self.rpc("CMD_GET_PLAYERLIST", svrtype="ACCOUNT")
        assert r["result"] == RESULT_OK
        if int(r.get("player_count", 0)) == 0:
            c = await self.rpc("CMD_CREATE_PLAYER", svrtype="ACCOUNT", name=self.player_name)
            assert c["result"] == RESULT_OK, f"Create player failed: {c}"
            self.pid = int(c["pid"])
            log.info("[%s] Created new player pid=%d", self.player_name, self.pid)
        else:
            pdata = unpackb(r["player_data"])
            self.pid = int(pdata["pid"])
            self.player_name = str(pdata["name"])
            log.info("[%s] Restored existing player pid=%d", self.player_name, self.pid)

        r = await self.rpc("CMD_LOGIN", svrtype="MENU", username=self.username)
        assert r["result"] == RESULT_OK, f"Menu login failed: {r}"

        r = await self.rpc("CMD_SET_CURRENTPLAYER", svrtype="MENU", name=self.player_name)
        assert r["result"] == RESULT_OK

        # Verified from real PES2018.exe CMD_SEND_IPANDPORT_NTL:
        # address_family: 1=IPv4, 0=none; sa_data: Base64 of 14 bytes [BE16 port][2B pad][4B IPv4][6B pad]
        sa_local = base64.b64encode(struct.pack(">HH4s6x", 5739, 0, socket.inet_aton("192.168.18.10"))).decode("ascii")
        sa_zero = base64.b64encode(b"\x00" * 14).decode("ascii")
        r = await self.rpc(
            "CMD_SEND_IPANDPORT_NTL",
            svrtype="P2PMATCH",
            host_addr=packb({"address_family": 1, "sa_data": sa_local}),
            reflexive_addr=packb({"address_family": 1, "sa_data": sa_local}),
            relayed_addr=packb({"address_family": 0, "sa_data": sa_zero}),
            ntl_nat_type=271581235,
        )
        assert r["result"] == RESULT_OK

        r = await self.rpc("CMD_GET_LOBBYLIST", svrtype="P2PMATCH", lobby_type="FREE", lang="en")
        assert r["result"] == RESULT_OK and r["lobby_list_num"] >= 1

        r = await self.rpc("CMD_JOIN_LOBBY", svrtype="P2PMATCH", lobby_id=lobby_id)
        assert r["result"] == RESULT_OK

        r = await self.rpc("CMD_GET_BLOCKLIST", svrtype="P2PMATCH")
        assert r["result"] == RESULT_OK and r["count"] >= 1

        r = await self.rpc("CMD_JOIN_BLOCK", svrtype="P2PMATCH", block_id=block_id)
        assert r["result"] == RESULT_OK
        log.info("[%s] Ready in Lobby %d / Block %d (pid=%d)", self.player_name, lobby_id, block_id, self.pid)


async def run_simulate(host: str, port: int) -> int:
    p1 = Pes18BotClient(host, port, username="bot_sim_host_01", player_name="SimHostFC")
    p2 = Pes18BotClient(host, port, username="bot_sim_away_02", player_name="BotOpponentFC")
    try:
        await p1.connect()
        await p2.connect()

        await p1.login_and_enter_block(lobby_id=1, block_id=1)
        await p2.login_and_enter_block(lobby_id=1, block_id=1)

        # 1. Host creates room & sets options
        r = await p1.rpc("CMD_CREATEJOIN_ROOM", name="Sim Friendly 1v1", match_type="PL_VS_PL", max_players=2, password="")
        assert r["result"] == RESULT_OK
        room_id = int(r["room_id"])
        log.info("[SimHostFC] Created room_id=%d ('Sim Friendly 1v1')", room_id)

        r = await p1.rpc("CMD_SET_ROOM_OPTION", room_id=room_id, gametime=10, injury=1, exGame=0, pkOnOff=1)
        assert r["result"] == RESULT_OK
        log.info("[SimHostFC] Room options applied (10 min, PK ON)")

        # 2. Bot lists rooms & joins Host's room
        r = await p2.rpc("CMD_REQWATCHL_ROOMLIST", lobby_id=1)
        assert r["result"] == RESULT_OK and r["list_num"] >= 1
        rooms = [unpackb(item) for item in r["list_data"]]
        target = next((rm for rm in rooms if rm["room_id"] == room_id), None)
        assert target is not None, f"Room {room_id} not found in room list!"
        owner_pn = unpackb(target["owner_pname"])["name"] if isinstance(target["owner_pname"], bytes) else target["owner_pname"]
        log.info("[BotOpponentFC] Found room_id=%d owner=%s users=%d/%d", room_id, owner_pn, target["room_user_count"], target["max_players"])

        r = await p2.rpc("CMD_JOIN_ROOM_NTL", room_id=room_id, password="")
        assert r["result"] == RESULT_OK
        owner_info = unpackb(r["room_owner"])
        log.info("[BotOpponentFC] Joined room_id=%d -> owner=%s stat=%s", room_id, owner_info["name"], r["room_stat"])

        # 3. Both players verify room player list (2 players: HOME & AWAY)
        for cl in (p1, p2):
            pl = await cl.rpc("CMD_REQWATCHL_ROOMPLAYERLIST_NTL", room_id=room_id)
            assert pl["result"] == RESULT_OK and pl["list_num"] == 2
            members = [unpackb(m) for m in pl["list_data"]]
            summary = ", ".join(f"{m['name']}({m['side']}, owner={m['is_owner']})" for m in members)
            log.info("[%s] Room players (%d): %s", cl.player_name, pl["list_num"], summary)

        # 4. Pre-match chat & team/game entry ready
        r = await p2.rpc("CMD_SEND_TEXTCHAT", message="GG! Ready for kickoff!")
        assert r["result"] == RESULT_OK
        log.info("[BotOpponentFC] Sent chat: 'GG! Ready for kickoff!'")

        for cl, team in ((p1, "FC Barcelona"), (p2, "Real Madrid")):
            st = await cl.rpc("CMD_WATCH_ROOMSTATE")
            assert st["result"] == RESULT_OK
            eg = await cl.rpc("CMD_ENTRY_GAME", entryflag="TRUE", team_name=team)
            assert eg["result"] == RESULT_OK and str(eg.get("entryflag", "")).upper() in ("TRUE", "1")
            log.info("[%s] Selected team='%s' & CMD_ENTRY_GAME OK (entryflag=%s, gameNum=%s)", cl.player_name, team, eg["entryflag"], eg["gameNum"])

        # 5. Clean teardown
        await p2.rpc("CMD_LEAVE_ROOM")
        await p1.rpc("CMD_LEAVE_ROOM")
        log.info("SUCCESS: 2-player simulated Online Match Lobby flow completed cleanly!")
        return 0
    finally:
        await p2.close()
        await p1.close()


async def run_live_bot(host: str, port: int, mode: str, room_name: str) -> int:
    bot = Pes18BotClient(host, port, username="bot_sim_away_02", player_name="BotOpponentFC")
    await bot.connect()
    try:
        await bot.login_and_enter_block(lobby_id=1, block_id=1)
        joined_room_id: int | None = None

        if mode == "host":
            r = await bot.rpc("CMD_CREATEJOIN_ROOM", name=room_name, match_type="PL_VS_PL", max_players=2, password="")
            assert r["result"] == RESULT_OK
            joined_room_id = int(r["room_id"])
            await bot.rpc("CMD_ENTRY_GAME")
            log.info("[BotOpponentFC] Hosting room_id=%d ('%s') in Lobby 1 / Block 1. Waiting for player...", joined_room_id, room_name)

        tick = 0
        while True:
            await asyncio.sleep(2.0)
            tick += 1
            if tick % 12 == 0:
                await bot.rpc("CMD_SEND_HEARTBEAT")

            if mode == "join" and joined_room_id is None:
                rl = await bot.rpc("CMD_REQWATCHL_ROOMLIST", lobby_id=1)
                if rl.get("list_num", 0) > 0:
                    rm = unpackb(rl["list_data"][0])
                    rid = int(rm["room_id"])
                    jr = await bot.rpc("CMD_JOIN_ROOM_NTL", room_id=rid, password="")
                    if jr.get("result") == RESULT_OK:
                        joined_room_id = rid
                        await bot.rpc("CMD_SEND_TEXTCHAT", message="BotOpponentFC joined! Ready!")
                        await bot.rpc("CMD_ENTRY_GAME")
                        log.info("[BotOpponentFC] Auto-joined room_id=%d ('%s') & marked READY!", rid, rm.get("name"))
            elif joined_room_id is not None and tick % 3 == 0:
                pl = await bot.rpc("CMD_REQWATCHL_ROOMPLAYERLIST_NTL", room_id=joined_room_id)
                if pl.get("list_num", 0) >= 2:
                    members = [unpackb(m)["name"] for m in pl["list_data"]]
                    log.info("[BotOpponentFC] Match room_id=%d has %d players: %s", joined_room_id, len(members), members)
    except (KeyboardInterrupt, asyncio.CancelledError):
        return 0
    finally:
        await bot.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="PES 2018 Revived Python Opponent Simulator")
    parser.add_argument("positional_mode", nargs="?", choices=("simulate", "host", "join"), help="Optional positional mode")
    parser.add_argument("--host", default="127.0.0.1", help="Server TCP host (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=10000, help="Server TCP port (default 10000)")
    parser.add_argument("--mode", choices=("simulate", "host", "join"), default=None, help="Bot mode (default simulate)")
    parser.add_argument("--room-name", default="Bot Friendly 1v1", help="Room name in host mode")
    args = parser.parse_args()
    mode = args.mode or args.positional_mode or "simulate"

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    if mode == "simulate":
        return asyncio.run(run_simulate(args.host, args.port))
    return asyncio.run(run_live_bot(args.host, args.port, mode, args.room_name))


if __name__ == "__main__":
    sys.exit(main())
