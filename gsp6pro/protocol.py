"""Khung lệnh HID của GSP-6 Pro (xem docs/protocol.md)."""

HEADER = b"\x33\xcc\x00"
REPORT_SIZE = 64

OP_RECORD = 0x01
OP_PARAM = 0x03
OP_WRITE = 0x04
OP_STATS = 0x05
OP_CONTROL = 0xC0

CONTROL_FORMAT = 0x02
CONTROL_STOP = 0x03

DATA_START = 11


def checksum(data: bytes) -> int:
    return sum(data) & 0xFF


def read_request(op: int, offset: int, length: int) -> bytes:
    """Yêu cầu đọc. Với OP_RECORD, offset và length tính theo số mẫu."""
    body = HEADER + bytes(
        [12, op, 0, 0, (offset >> 8) & 0xFF, offset & 0xFF, (offset >> 16) & 0xFF, length]
    )
    return body + bytes([checksum(body)])


def write_request(address: int, data: bytes, declared: int | None = None) -> bytes:
    """Khung ghi cấu hình.

    `declared` là độ dài ghi trong header. ElitechLog khai 48 cho khối ở địa chỉ 96
    nhưng chỉ gửi 47 byte, ta giữ nguyên hành vi đó.
    """
    declared = len(data) if declared is None else declared
    total = DATA_START + len(data) + 1
    body = HEADER + bytes(
        [total, OP_WRITE, 0, 0, (address >> 8) & 0xFF, address & 0xFF, 0, declared]
    ) + data
    return body + bytes([checksum(body)])


def control_request(code: int) -> bytes:
    """Lệnh xoá bộ nhớ (CONTROL_FORMAT) hoặc dừng ghi (CONTROL_STOP)."""
    body = HEADER + bytes([13, OP_CONTROL, code, 0, 0, 0, 0, 1, 0])
    return body + bytes([checksum(body)])
