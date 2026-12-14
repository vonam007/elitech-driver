"""Giao tiếp với thiết bị qua /dev/hidraw*, không cần thư viện ngoài."""

import os
import select
from pathlib import Path

from . import Gsp6Error
from .protocol import HEADER, REPORT_SIZE

# Elitech dùng VID của Microchip (0x04D8), Nuvoton (0x0416) và FMSH (0x246C, GSP-6 Pro đời mới).
VENDOR_IDS = (0x04D8, 0x0416, 0x246C)

SYS_HIDRAW = Path("/sys/class/hidraw")


def list_hidraw(vendor_ids=VENDOR_IDS):
    """Trả về [(đường dẫn /dev, vid, pid, tên)] của các thiết bị HID hãng Elitech."""
    found = []
    if not SYS_HIDRAW.is_dir():
        return found
    for entry in sorted(SYS_HIDRAW.iterdir()):
        try:
            uevent = (entry / "device" / "uevent").read_text()
        except OSError:
            continue
        fields = dict(line.split("=", 1) for line in uevent.splitlines() if "=" in line)
        parts = fields.get("HID_ID", "").split(":")
        if len(parts) != 3:
            continue
        vid, pid = int(parts[1], 16), int(parts[2], 16)
        if vendor_ids is None or vid in vendor_ids:
            found.append((f"/dev/{entry.name}", vid, pid, fields.get("HID_NAME", "")))
    return found


class HidrawTransport:
    def __init__(self, path: str):
        self.path = path
        try:
            self._fd = os.open(path, os.O_RDWR)
        except PermissionError:
            raise Gsp6Error(
                f"Không có quyền mở {path}. Xem cách cấp quyền: gsp6 udev"
            ) from None
        except OSError as error:
            raise Gsp6Error(f"Không mở được {path}: {error.strerror}") from None

    def close(self):
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def _wait(self, timeout: float) -> bool:
        return bool(select.select([self._fd], [], [], timeout)[0])

    def exchange(self, frame: bytes, timeout: float = 2.0) -> bytes | None:
        """Gửi một khung, trả về phản hồi hoặc None nếu hết giờ."""
        try:
            while self._wait(0):  # bỏ phản hồi cũ còn tồn
                os.read(self._fd, REPORT_SIZE + 1)
            # Byte 0 đầu tiên là report ID (thiết bị không đánh số report).
            os.write(self._fd, b"\0" + frame.ljust(REPORT_SIZE, b"\0"))
            if not self._wait(timeout):
                return None
            answer = os.read(self._fd, REPORT_SIZE + 1)
        except OSError as error:
            raise Gsp6Error(f"Mất kết nối với thiết bị: {error.strerror}") from None
        if not answer.startswith(HEADER) and answer[1:4] == HEADER:
            answer = answer[1:]
        return answer
