"""Single notification for the in-game DMM image test."""

import time
from pathlib import Path

from .msgpack_codec import packb

NOTIFICATION_ID = 18001
TOP_PATH = "/pes18/dmm/top"
BODY_PATH = "/pes18/dmm/body"
IMAGE = Path(__file__).with_name("static") / "dmm-top.png"


def _serve_image(params: dict[str, str]) -> tuple[int, str, bytes]:
    # Both views use the same test card. Never resolve a client-supplied path.
    if params.get("fname") != str(NOTIFICATION_ID):
        return 404, "text/plain", b"Notification Not Found"
    return 200, "image/png", IMAGE.read_bytes()


IMAGE_ROUTES = {("GET", TOP_PATH): _serve_image, ("GET", BODY_PATH): _serve_image}


def pack_notification() -> bytes:
    # sub_14192D490 unpacks both each row and its storelinkinfo separately.
    # EXTRA_EVENT = 6 (0x1402BC3FC) passes the DMM_TOP filter at 0x140BC9E21.
    return packb({
        "date": int(time.time()),
        "id": NOTIFICATION_ID,
        "type": "EXTRA_EVENT",
        "title": "PES 2018 Revived",
        "body": "Welcome to PES 2018 Revived. Server banner test 01.",
        "compe_name": "",
        "compe_time": 0,
        "link_url": "",
        "panel_body": "Server banner test 01",
        "storelinkinfo": packb({"link": "", "service_id": 0}),
    })
