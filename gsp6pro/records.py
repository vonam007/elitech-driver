"""Giải mã bản ghi 4 byte và dựng lại mốc thời gian."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from . import Gsp6Error
from .config import Config

RECORD_SIZE = 4
RECORDS_PER_PACKET = 12

# Giá trị thô báo lỗi cảm biến
ERRORS = {-409.5: "Mất đầu dò", -100.0: "Mất đầu dò", -101.0: "Lỗi cảm biến", -111.0: "Lỗi cảm biến"}


@dataclass
class Record:
    index: int
    time: datetime
    value1: float | None  # nhiệt độ
    value2: float | None  # độ ẩm, hoặc nhiệt độ kênh 2
    stop: bool = False
    error: str = ""


def decode_sample(raw: bytes, channels: str):
    """Trả về (value1, value2, stop, lỗi) từ 4 byte."""
    values, errors = [], []
    for high, low in ((raw[0], raw[1]), (raw[2], raw[3])):
        value = ((high & 0x0F) << 8 | low) / 10
        if high & 0x10:
            value = -value
        if high & 0x40 and value in ERRORS:
            errors.append(ERRORS[value])
            value = None
        values.append(value)
    value1, value2 = values
    if value2 == 400.0 or channels == "t":
        value2 = None
    if channels == "t":
        errors = errors if value1 is None else []
    return value1, value2, bool(raw[0] & 0x20), ", ".join(dict.fromkeys(errors))


def _over_limit(config: Config, value1, value2) -> bool:
    def outside(value, highs, lows):
        if value is None:
            return False
        return any(h is not None and value > h for h in highs) or any(
            low is not None and value < low for low in lows
        )

    if outside(value1, config.temp_highs, config.temp_lows):
        return True
    if config.channels == "th":
        return outside(value2, [config.hum_high], [config.hum_low])
    if config.channels == "tt":
        return outside(value2, config.temp_highs, config.temp_lows)
    return False


def decode_records(config: Config, data: bytes) -> list[Record]:
    """`data` là chuỗi các mẫu 4 byte, theo thứ tự từ cũ đến mới.

    Máy chỉ lưu giờ bắt đầu. Giờ của từng mẫu được cộng dồn theo chu kỳ ghi,
    hoặc theo chu kỳ rút ngắn nếu mẫu trước đó vượt ngưỡng.
    """
    count = len(data) // RECORD_SIZE
    if not count:
        return []
    time = config.start_time
    if time is None:
        raise Gsp6Error("Máy chưa lưu giờ bắt đầu ghi hợp lệ")
    interval = timedelta(seconds=config.interval)
    if config.circular and config.record_count > config.capacity:
        time += (config.record_count - config.capacity) * interval

    short = timedelta(minutes=1 if config.shorten_on_alarm else 0)
    records = []
    for i in range(count):
        raw = data[i * RECORD_SIZE : (i + 1) * RECORD_SIZE]
        value1, value2, stop, error = decode_sample(raw, config.channels)
        records.append(Record(i + 1, time, value1, value2, stop, error))
        step = interval
        if short and not stop and interval > short and _over_limit(config, value1, value2):
            step = short
        time += step
    return records
