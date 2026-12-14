"""Các thao tác cấp cao: đọc cấu hình, tải dữ liệu, cài đặt, dừng."""

import json
from datetime import datetime
from pathlib import Path

from . import Gsp6Error
from .config import (
    BLOCKS, BUSY_STATES, MODELS, STATE_RECORDING, Config, build_write_frames, complete_changes,
    parse_start_at,
)
from .export import write_csv
from .protocol import (
    CONTROL_FORMAT, CONTROL_STOP, DATA_START, HEADER, OP_CONTROL, OP_RECORD, OP_WRITE,
    control_request, read_request,
)
from .records import RECORD_SIZE, RECORDS_PER_PACKET, decode_records
from .transport import HidrawTransport, list_hidraw

RETRIES = 3


def default_backup_dir() -> Path:
    return Path.home() / ".local" / "share" / "gsp6pro" / "backups"


class Device:
    def __init__(self, transport):
        self.transport = transport

    def close(self):
        self.transport.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def _read(self, op, offset, length, data_size) -> bytes:
        request = read_request(op, offset, length)
        answer = None
        for _ in range(RETRIES):
            answer = self.transport.exchange(request)
            if (
                answer
                and len(answer) >= DATA_START + data_size
                and answer.startswith(HEADER)
                and answer[4] == op
                and (answer[9] << 16 | answer[7] << 8 | answer[8]) == offset
            ):
                return answer[DATA_START : DATA_START + data_size]
        got = answer.hex(" ") if answer else "không có phản hồi"
        raise Gsp6Error(
            f"Thiết bị trả lời không đúng.\n  gửi:  {request.hex(' ')}\n  nhận: {got}"
        )

    def _send(self, frame, op, timeout) -> None:
        # Không gửi lại: lặp một lệnh ghi hay xoá là không an toàn.
        answer = self.transport.exchange(frame, timeout=timeout)
        if not answer or not answer.startswith(HEADER) or answer[4] != op:
            got = answer.hex(" ") if answer else "không có phản hồi"
            raise Gsp6Error(f"Lệnh không được xác nhận.\n  gửi:  {frame.hex(' ')}\n  nhận: {got}")

    def read_blocks(self) -> dict[str, bytes]:
        return {name: self._read(op, addr, size, size) for name, (op, addr, size) in BLOCKS.items()}

    def read_config(self) -> Config:
        return Config(self.read_blocks())

    def read_raw_records(self, config: Config, progress=None) -> bytes:
        total = min(config.record_count, config.capacity)
        data = bytearray()
        for start in range(0, total, RECORDS_PER_PACKET):
            count = min(RECORDS_PER_PACKET, total - start)
            # ElitechLog luôn xin đủ 12 mẫu, gói cuối chỉ lấy phần còn lại.
            data += self._read(OP_RECORD, start, RECORDS_PER_PACKET, count * RECORD_SIZE)
            if progress:
                progress(start + count, total)
        return bytes(data)

    def download(self, progress=None):
        config = self.read_config()
        return config, decode_records(config, self.read_raw_records(config, progress))

    def backup(self, directory: Path | None = None, progress=None, on_backup=None) -> Path:
        """Lưu cấu hình và bản ghi thô (kèm CSV) trước khi làm gì phá huỷ."""
        directory = Path(directory or default_backup_dir())
        directory.mkdir(parents=True, exist_ok=True)
        config = self.read_config()
        raw = self.read_raw_records(config, progress)
        stem = f"{config.serial or 'gsp6pro'}-{datetime.now():%Y%m%d-%H%M%S-%f}"
        path = directory / f"{stem}.json"
        path.write_text(
            json.dumps(
                {
                    "config": config.to_dict(),
                    "blocks": {name: block.hex() for name, block in config.blocks.items()},
                    "records": raw.hex(),
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        # Dữ liệu thô đã an toàn rồi mới giải mã: giải mã lỗi vẫn còn file JSON.
        if raw:
            try:
                records = decode_records(config, raw)
                write_csv(directory / f"{stem}.csv", config, records)
                if on_backup:
                    on_backup(config, records)
            except Gsp6Error:
                pass
        return path

    def configure(self, changes: dict, backup_dir: Path | None = None, progress=None,
                  on_backup=None):
        """Ghi cấu hình và đồng bộ giờ máy tính. XOÁ toàn bộ dữ liệu trong máy.

        Trả về (đường dẫn bản sao lưu, cấu hình đọc lại).
        """
        config = self.read_config()
        if config.state_code in BUSY_STATES:
            raise Gsp6Error(f"Máy đang ở trạng thái '{config.state}'. Hãy dừng trước bằng nút trên máy, hoặc lệnh: gsp6 stop")
        now = datetime.now().astimezone()
        offset = int(now.utcoffset().total_seconds() // 60)
        # Dựng khung trước để tham số sai bị chặn trước khi đụng vào máy.
        changes = complete_changes(config, changes)
        build_write_frames(config, changes, now, offset)

        backup = self.backup(backup_dir, progress, on_backup)

        now = datetime.now().astimezone()
        for frame in build_write_frames(config, changes, now, offset):
            self._send(frame, OP_WRITE, timeout=5)
        self._send(control_request(CONTROL_FORMAT), OP_CONTROL, timeout=20)

        updated = self.read_config()
        # Máy chủ động bỏ qua vài mục tuỳ theo kiểu khởi động và chu kỳ.
        skipped = set()
        if updated.start_mode != "button":
            skipped.add("delay")
        if updated.interval <= 60:
            skipped.add("shorten_on_alarm")
        wrong = [
            key for key, value in changes.items()
            if key not in skipped and not _matches(updated, key, value)
        ]
        if wrong:
            raise Gsp6Error(
                f"Đã ghi nhưng máy không nhận các mục: {', '.join(wrong)}. Sao lưu: {backup}"
            )
        return backup, updated

    def stop(self) -> Config:
        config = self.read_config()
        if config.model_code not in MODELS:
            raise Gsp6Error(f"Thiết bị chưa được hỗ trợ: {config.model}")
        if config.state_code != STATE_RECORDING:
            raise Gsp6Error(f"Máy không ở trạng thái đang ghi (hiện tại: {config.state})")
        self._send(control_request(CONTROL_STOP), OP_CONTROL, timeout=5)
        return self.read_config()


def _matches(config: Config, key: str, value) -> bool:
    if key == "sensor_type":
        return config.sensor_code == value
    actual = getattr(config, key)
    if key == "unit":
        actual = actual[-1]
    if key == "start_at":
        value = parse_start_at(value)
    if key in ("name", "description"):
        value = value.strip()
    if isinstance(value, (int, float)) and isinstance(actual, (int, float)):
        return abs(actual - value) < 0.05
    return actual == value


def open_device(path: str | None = None) -> Device:
    """Mở GSP-6 Pro đầu tiên tìm thấy, xác nhận model bằng cách đọc khối đầu."""
    candidates = [path] if path else [item[0] for item in list_hidraw()]
    if not candidates:
        raise Gsp6Error(
            "Không thấy máy. Cắm máy bằng cáp USB rồi bấm Đọc thông tin lại.\n"
            "Nếu vẫn không thấy, chạy lệnh: gsp6 doctor"
        )
    problems = []
    for candidate in candidates:
        try:
            device = Device(HidrawTransport(candidate))
        except Gsp6Error as error:
            problems.append(str(error))
            continue
        try:
            op, address, size = BLOCKS["info"]
            info = device._read(op, address, size, size)
            code = info[0] << 8 | info[1]
            if code in MODELS:
                return device
            problems.append(f"{candidate}: model mã {code} chưa được hỗ trợ")
        except Gsp6Error as error:
            problems.append(f"{candidate}: {error}")
        device.close()
    raise Gsp6Error("Không mở được GSP-6 Pro.\n" + "\n".join(problems))
