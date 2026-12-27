"""Launcher for PES 2018 Revived Private Server (Gate TCP + HTTP + UDP STUN)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
from pathlib import Path

from pes18_server.config import BUILD_ID, ServerConfig
from pes18_server.database import Database
from pes18_server.store.dlc_store import DlcStore
from pes18_server.gamerelay_server import Pes18GameRelayServer
from pes18_server.handlers import CommandDispatcher
from pes18_server.httpd.http_server import Pes18HttpServer
from pes18_server.myclub_store.recruit_catalog import activate_local_cpk_catalog
from pes18_server.stun_server import Pes18StunServer
from pes18_server.tcp_server import Pes18TcpServer


async def serve(cfg: ServerConfig) -> None:
    st = activate_local_cpk_catalog(cfg.pes_game_dir or None)
    logging.info("myClub player catalog: %s (%d players)", st["source"], st["player_count"])
    db = Database(cfg.db_path)
    dlc_store = DlcStore(cfg.dlc_dir)
    dispatcher = CommandDispatcher(cfg, db, dlc_store=dlc_store)
    tcp_srv = Pes18TcpServer(cfg, dispatcher)
    http_srv = Pes18HttpServer(cfg, db, tcp_server=tcp_srv, dlc_store=dlc_store)
    stun_srv = Pes18StunServer(cfg)
    relay_srv = Pes18GameRelayServer(cfg)

    await tcp_srv.start()
    await http_srv.start()
    http_srv.weekly_scheduler.start()
    await stun_srv.start()
    await relay_srv.start()

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    logging.info("PES 2018 Revived ready (verified target: %s). Press Ctrl+C to stop.", BUILD_ID)
    try:
        await stop_event.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        logging.info("Shutting down servers...")
        await http_srv.weekly_scheduler.stop()
        await tcp_srv.stop()
        await http_srv.stop()
        await stun_srv.stop()
        await relay_srv.stop()
        dispatcher.close()
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="PES 2018 Revived Private Server")
    parser.add_argument("--config", default="config.json", help="Path to config.json")
    parser.add_argument("--tcp-port", type=int, default=None, help="Override Gate TCP port (default 10000)")
    parser.add_argument("--http-port", type=int, default=None, help="Override HTTP port")
    parser.add_argument("--stun-port", type=int, default=None, help="Override UDP STUN port")
    parser.add_argument("--gamerelay-port", type=int, default=None, help="Override UDP GameRelay (SC) port")
    parser.add_argument("--pes-dir", default=None, help="Optional local PES 2018 install dir for CPK Player.bin scanner")
    args = parser.parse_args()

    cfg_path = Path(args.config)
    cfg = ServerConfig.load(cfg_path) if cfg_path.exists() else ServerConfig()
    if args.tcp_port is not None:
        cfg.gate_tcp_port = args.tcp_port
    if args.http_port is not None:
        cfg.http_port = args.http_port
    if args.stun_port is not None:
        cfg.stun_udp_port = args.stun_port
    if args.gamerelay_port is not None:
        cfg.gamerelay_udp_port = args.gamerelay_port
    if args.pes_dir is not None:
        cfg.pes_game_dir = args.pes_dir

    logging.basicConfig(
        level=getattr(logging, cfg.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    try:
        asyncio.run(serve(cfg))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
