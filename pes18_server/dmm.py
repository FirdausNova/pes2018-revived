"""Menu notification wire format shared by the gate and editor."""

from .msgpack_codec import packb

TOP_PATH = "/pes18/dmm/top"
BODY_PATH = "/pes18/dmm/body"
SAVE_PATH = "/admin/dmm/save"
SIZES = {"top": (594, 264), "body_image": (1422, 132)}
MAX_BYTES = 250_000
# Two base64 images plus the JSON text fields.
MAX_REQUEST = 720_000
TEXT_LIMITS = {"title": 120, "panel_body": 200, "body": 4000}


class EditorError(ValueError):
    """Keep the API message and provide a stable key for the admin translator."""

    def __init__(self, code: str, message: str, **params):
        super().__init__(message)
        self.code = code
        self.params = params


def pack_notification(item: dict) -> bytes:
    # sub_14192D490 unpacks both each row and its storelinkinfo separately.
    # EXTRA_EVENT = 6 (0x1402BC3FC) passes the DMM_TOP filter at 0x140BC9E21.
    return packb({
        "date": item["date"],
        "id": item["id"],
        "type": "EXTRA_EVENT",
        "title": item["title"],
        "body": item["body"],
        "compe_name": "",
        "compe_time": 0,
        "link_url": "",
        "panel_body": item["panel_body"],
        "storelinkinfo": packb({"link": "", "service_id": 0}),
    })
