"""RFC 5389 UDP STUN server for pes18-pc-stun.cs.konami.net (VA 0x1422de548)."""

from __future__ import annotations

import asyncio
import logging
import socket
import struct

from .config import ServerConfig

log = logging.getLogger("pes18.stun")

STUN_MAGIC_COOKIE = 0x2112A442
STUN_BINDING_REQUEST = 0x0001
STUN_BINDING_RESPONSE = 0x0101
ATTR_MAPPED_ADDRESS = 0x0001
ATTR_XOR_MAPPED_ADDRESS = 0x0020


def build_stun_binding_response(request: bytes, addr: tuple[str, int]) -> bytes | None:
    """Parse an RFC 5389 Binding Request and return a Binding Success Response."""
    if len(request) < 20:
        return None
    msg_type, msg_len, cookie = struct.unpack_from(">HHI", request, 0)
    tx_id = request[8:20]
    if msg_type != STUN_BINDING_REQUEST:
        return None

    ip_str, port = addr[0], addr[1]
    try:
        ip_bytes = socket.inet_aton(ip_str)
    except OSError:
        ip_bytes = socket.inet_aton("127.0.0.1")

    # MAPPED-ADDRESS (0x0001): family=0x01 (IPv4), port, ip
    mapped_val = struct.pack(">BBH", 0, 0x01, port) + ip_bytes
    mapped_attr = struct.pack(">HH", ATTR_MAPPED_ADDRESS, len(mapped_val)) + mapped_val

    attrs = mapped_attr
    if cookie == STUN_MAGIC_COOKIE:
        # XOR-MAPPED-ADDRESS (0x0020)
        xport = port ^ (STUN_MAGIC_COOKIE >> 16)
        xip = struct.unpack(">I", ip_bytes)[0] ^ STUN_MAGIC_COOKIE
        xmapped_val = struct.pack(">BBHI", 0, 0x01, xport, xip)
        attrs += struct.pack(">HH", ATTR_XOR_MAPPED_ADDRESS, len(xmapped_val)) + xmapped_val
        resp_cookie = STUN_MAGIC_COOKIE
    else:
        resp_cookie = cookie

    header = struct.pack(">HHI", STUN_BINDING_RESPONSE, len(attrs), resp_cookie) + tx_id
    return header + attrs


class _StunProtocol(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        resp = build_stun_binding_response(data, addr)
        if resp and self.transport:
            log.info("STUN Binding Request from %s:%d (%dB) -> %dB", addr[0], addr[1], len(data), len(resp))
            self.transport.sendto(resp, addr)
        else:
            log.info("STUN non-binding UDP packet from %s:%d (%dB): %s", addr[0], addr[1], len(data), data[:24].hex())


class Pes18StunServer:
    def __init__(self, cfg: ServerConfig) -> None:
        self.cfg = cfg
        self._transport: asyncio.DatagramTransport | None = None

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(
            _StunProtocol,
            local_addr=(self.cfg.bind_host, self.cfg.stun_udp_port),
        )
        self._transport = transport
        sockname = transport.get_extra_info("sockname")
        log.info("PES 2018 UDP STUN server listening on %s", sockname)

    @property
    def bound_port(self) -> int:
        if not self._transport:
            return self.cfg.stun_udp_port
        return int(self._transport.get_extra_info("sockname")[1])

    async def stop(self) -> None:
        if self._transport is not None:
            self._transport.close()
            self._transport = None
