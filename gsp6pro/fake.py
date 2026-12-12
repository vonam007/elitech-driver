"""Máy GSP-6 Pro giả lập, dùng cho --demo và kiểm thử.

Nó mô phỏng giao thức theo cách đọc được từ code ElitechLog, nên KHÔNG chứng
minh được rằng máy thật trả lời y hệt.
"""

import math
from datetime import datetime, timedelta

from .config import BLOCKS, encode_datetime, encode_value
from .protocol import (
    CONTROL_FORMAT, CONTROL_STOP, DATA_START, HEADER, OP_CONTROL, OP_PARAM, OP_RECORD, OP_WRITE,
)


def encode_sample(value1: float, value2: float) -> bytes:
    out = bytearray()
    for value in (value1, value2):
        magnitude = round(abs(value) * 10)
        out += bytes([(magnitude >> 8 & 0x0F) | (0x10 if value < 0 else 0), magnitude & 0xFF])
    return bytes(out)


def demo_blocks(count: int, interval: int, start: datetime) -> dict[str, bytearray]:
    blocks = {name: bytearray(size) for name, (_, _, size) in BLOCKS.items()}
    info = blocks["info"]
    info[0:2] = (53254).to_bytes(2, "big")
    info[2:14] = b"EFTDEMO00001"
    info[31] = 0x21
    info[32] = 1 | 1 << 3 | 1 << 4  # bấm nút để ghi, cho phép dừng
    info[35] = 3  # đầu dò nhiệt - ẩm (mã 4)
    info[36] = 7
    info[37] = 9  # đã dừng
    info[39] = 4
    info[40:47] = encode_datetime(start - timedelta(minutes=5))

    main = blocks["main"]
    main[18:22] = (100000).to_bytes(4, "big")
    main[22:26] = count.to_bytes(4, "big")
    main[28:30] = (interval // 10).to_bytes(2, "big")
    for offset in (32, 34):  # H3, H2 tắt
        main[offset : offset + 2] = encode_value(400)
    main[36:38] = encode_value(8)
    main[38:40] = encode_value(2)
    main[40:42] = encode_value(-400)

    alarm = blocks["alarm"]
    info[38] = 1 << 4
    alarm[29] = 1
    alarm[16:18] = encode_value(75)
    alarm[18:20] = encode_value(30)
    alarm[40:47] = encode_datetime(datetime.now())

    blocks["proto"][5] = 68
    blocks["desc1"][:22] = b"Temperature recording."
    blocks["name"][16:24] = b"Tu thuoc"
    blocks["start"][8:15] = encode_datetime(start)
    return blocks


class FakeTransport:
    def __init__(self, count=720, interval=300, start=None):
        start = start or (datetime.now() - timedelta(seconds=count * interval)).replace(microsecond=0)
        self.blocks = demo_blocks(count, interval, start)
        self.records = b"".join(
            encode_sample(
                round(5 + 2 * math.sin(i / 30) + (4.5 if 400 <= i < 430 else 0), 1),
                round(55 + 8 * math.sin(i / 47), 1),
            )
            for i in range(count)
        )
        self.sent = []

    def close(self):
        pass

    def _memory(self, op):
        """Bộ nhớ phẳng của một không gian địa chỉ."""
        memory = bytearray(512)
        for name, (block_op, address, _) in BLOCKS.items():
            if block_op == op:
                data = self.blocks[name]
                memory[address : address + len(data)] = data
        return memory

    def _store(self, address, data):
        for name, (op, start, _) in BLOCKS.items():
            block = self.blocks[name]
            if op != OP_PARAM:  # chỉ không gian tham số mới ghi được
                continue
            for i, byte in enumerate(data):
                position = address + i - start
                if 0 <= position < len(block):
                    block[position] = byte

    def exchange(self, frame: bytes, timeout: float = 2.0):
        self.sent.append(frame)
        op = frame[4]
        answer = bytearray(64)
        answer[:11] = HEADER + frame[3:11]
        if op == OP_WRITE:
            address = frame[7] << 8 | frame[8]
            firmware = self.blocks["info"][31]
            state = self.blocks["info"][37]
            self._store(address, frame[DATA_START:-1])
            self.blocks["info"][31] = firmware  # trường chỉ-đọc trên máy thật
            self.blocks["info"][37] = state
            answer[11] = 1
        elif op == OP_CONTROL:
            if frame[5] == CONTROL_FORMAT:
                self.records = b""
                self.blocks["main"][22:28] = bytes(6)
                self.blocks["info"][37] = 3 if self.blocks["info"][32] & 7 else 7
            elif frame[5] == CONTROL_STOP:
                self.blocks["info"][37] = 9
            answer[11] = 1
        elif op == OP_RECORD:
            start = frame[9] << 16 | frame[7] << 8 | frame[8]
            data = self.records[start * 4 : (start + frame[10]) * 4]
            answer[DATA_START : DATA_START + len(data)] = data
        else:
            address = frame[7] << 8 | frame[8]
            data = self._memory(op)[address : address + frame[10]]
            answer[DATA_START : DATA_START + len(data)] = data
        return bytes(answer)
