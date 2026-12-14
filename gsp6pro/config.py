"""Giải mã và đóng gói khối cấu hình của GSP-6 Pro."""

from datetime import datetime

from . import Gsp6Error
from .protocol import OP_PARAM, OP_STATS, write_request

# tên khối -> (mã lệnh, địa chỉ, độ dài)
BLOCKS = {
    "info": (OP_PARAM, 0, 48),
    "main": (OP_PARAM, 48, 48),
    "alarm": (OP_PARAM, 96, 48),
    "proto": (OP_PARAM, 144, 8),
    "desc1": (OP_PARAM, 152, 52),
    "desc2": (OP_PARAM, 204, 48),
    "custom": (OP_PARAM, 253, 48),
    "name": (OP_PARAM, 300, 48),
    "start": (OP_STATS, 0, 32),
}

MODELS = {53254: "GSP-6 Pro", 53259: "GSP-6 Pro Ink", 53258: "GSP-6 Pro WHO"}
# Model được phép ghi cấu hình. Bản WHO khoá nhiều tuỳ chọn nên chỉ cho đọc.
WRITABLE_MODELS = (53254, 53259)

CAPACITY = 100000

STATES = {
    1: "Chưa cấu hình",
    2: "Chưa có tham số",
    3: "Đã cấu hình, chưa ghi",
    4: "Chờ bấm nút để ghi",
    5: "Đang trễ khởi động",
    6: "Chờ giờ hẹn",
    7: "Đang ghi",
    8: "Tạm dừng",
    9: "Đã dừng",
    10: "USB",
    63: "Kiểm tra nhà máy",
}
STATE_RECORDING = 7
BUSY_STATES = (5, 6, 7, 8)

START_MODES = {0: "now", 1: "button", 2: "timed"}
# Máy không có lệnh bắt đầu ghi riêng: đặt lại với kiểu "Ghi ngay" để máy tự ghi tiếp.
RECORD_NOW = {"start_mode": "now"}
# mã trên máy -> phút giữa hai lần còi
BUZZER_INTERVALS = {1: 5, 2: 10, 3: 15, 4: 20, 5: 25, 6: 30}
BUZZER_INTERVAL_CHOICES = (5, 10, 20, 30)
BEEPS = (0, 3, 10)
# mã trên máy -> số giây màn hình sáng, 0 là luôn sáng
DISPLAY_TIMES = {15: 0, 1: 15, 2: 30, 3: 45, 4: 60}
MAX_DELAY = 12 * 3600

# mã đầu dò -> (tên, các kênh đo)
SENSORS = {
    2: ("Đầu dò bình gel (glycol)", "t"),
    4: ("Đầu dò nhiệt độ - độ ẩm", "th"),
    5: ("Đầu dò siêu lạnh", "t"),
    7: ("Một nhiệt + một nhiệt ẩm (lấy độ ẩm)", "th"),
    8: ("Hai đầu dò bình gel", "tt"),
    9: ("Một nhiệt + một nhiệt ẩm (lấy nhiệt độ)", "tt"),
}


def u16(data, i):
    return data[i] << 8 | data[i + 1]


def u32(data, i):
    return data[i] << 24 | data[i + 1] << 16 | data[i + 2] << 8 | data[i + 3]


def decode_value(raw: int) -> float:
    """Số 16 bit dạng dấu-độ lớn, đơn vị 0,1."""
    if raw == 0xFFFF:
        return 0.0
    if raw >= 0x8000:
        return -(raw - 0x8000) / 10
    return raw / 10


def encode_value(value: float) -> bytes:
    magnitude = round(abs(value) * 10)
    raw = magnitude + 0x8000 if value < 0 else magnitude
    return raw.to_bytes(2, "big")


def decode_datetime(data) -> datetime | None:
    """7 byte: năm-2000, tháng, thứ, ngày, giờ, phút, giây."""
    try:
        return datetime(2000 + data[0], data[1], data[3], data[4], data[5], data[6])
    except ValueError:
        return None


def encode_datetime(when: datetime) -> bytes:
    weekday = (when.weekday() + 1) % 7  # Chủ nhật = 0
    return bytes(
        [when.year % 100, when.month, weekday, when.day, when.hour, when.minute, when.second]
    )


def text(data) -> str:
    return bytes(data).split(b"\0")[0].decode("utf-8", "replace").replace("�", "?").strip()


class Config:
    def __init__(self, blocks: dict[str, bytes]):
        missing = [n for n, (_, _, size) in BLOCKS.items() if len(blocks.get(n, b"")) < size]
        if missing:
            raise Gsp6Error(f"Thiếu dữ liệu cấu hình: {', '.join(missing)}")
        self.blocks = {name: bytes(data) for name, data in blocks.items()}

    # --- thông tin thiết bị ---
    @property
    def model_code(self):
        return u16(self.blocks["info"], 0)

    @property
    def model(self):
        return MODELS.get(self.model_code, f"Không rõ (mã {self.model_code})")

    @property
    def serial(self):
        return "".join(chr(b) for b in self.blocks["info"][2:14] if b)

    @property
    def trip_number(self):
        return text(self.blocks["info"][16:29])

    @property
    def name(self):
        return text(self.blocks["name"][16:41])

    @property
    def description(self):
        return text(self.blocks["desc1"][:52] + self.blocks["desc2"][:48])

    @property
    def firmware(self):
        bcd = self.blocks["info"][31]
        return (bcd >> 4) * 10 + (bcd & 0x0F)

    @property
    def protocol_version(self):
        return self.blocks["proto"][5]

    @property
    def battery_level(self):
        return self.blocks["info"][39] & 0x0F

    @property
    def state_code(self):
        return self.blocks["info"][37] & 0x3F

    @property
    def state(self):
        return STATES.get(self.state_code, f"Không rõ ({self.state_code})")

    @property
    def unit(self):
        return "°F" if self.blocks["info"][33] >> 3 & 1 else "°C"

    @property
    def sensor_code(self):
        info = self.blocks["info"]
        extended = info[35] & 0x0F
        return extended + 1 if extended else info[33] >> 1 & 1

    @property
    def sensor(self):
        return SENSORS.get(self.sensor_code, (f"Không rõ ({self.sensor_code})", "th"))[0]

    @property
    def channels(self):
        """'t' một kênh nhiệt, 'th' nhiệt + ẩm, 'tt' hai kênh nhiệt."""
        return SENSORS.get(self.sensor_code, ("", "th"))[1]

    @property
    def device_time(self):
        return decode_datetime(self.blocks["alarm"][40:47])

    @property
    def configured_at(self):
        return decode_datetime(self.blocks["info"][40:47])

    @property
    def start_time(self):
        return decode_datetime(self.blocks["start"][8:15])

    # --- tham số ---
    @property
    def interval(self):
        return u16(self.blocks["main"], 28) * 10

    @property
    def start_mode(self):
        return START_MODES.get(self.blocks["info"][32] & 7, "button")

    @property
    def start_at(self):
        """Giờ hẹn bắt đầu ghi, chỉ có nghĩa khi start_mode là 'timed'."""
        return decode_datetime(self.blocks["main"][0:7]) if self.start_mode == "timed" else None

    @property
    def delay(self):
        """Trễ khởi động tính bằng giây (máy lưu theo đơn vị 10 giây)."""
        return u16(self.blocks["main"], 16) * 10

    @property
    def stop_button(self):
        return bool(self.blocks["info"][32] >> 3 & 1)

    @property
    def circular(self):
        return bool(self.blocks["info"][30] >> 7 & 1)

    @property
    def record_count(self):
        main = self.blocks["main"]
        return u32(main, 22) if self.protocol_version >= 36 else u16(main, 24)

    @property
    def capacity(self):
        stored = u32(self.blocks["main"], 18)
        return stored if 0 < stored <= CAPACITY else CAPACITY

    @property
    def shorten_on_alarm(self):
        """Ghi mỗi phút khi vượt ngưỡng."""
        return bool(self.blocks["alarm"][20])

    @property
    def key_tone(self):
        return bool(self.blocks["alarm"][21])

    @property
    def buzzer(self):
        """Số tiếng còi khi báo động: 0 (tắt), 3 hoặc 10."""
        value = self.blocks["alarm"][28]
        return value if value in BEEPS else 0

    @property
    def buzzer_interval(self):
        return BUZZER_INTERVALS.get(self.blocks["alarm"][29], 5)

    @property
    def display_time(self):
        return DISPLAY_TIMES.get(self.blocks["info"][38] >> 4, 15)

    @property
    def max_min_days(self):
        """Cực trị trên màn hình tính trong bao nhiêu ngày, 0 là từ lúc bắt đầu."""
        return self.blocks["alarm"][23] >> 3 & 0x0F

    @property
    def cal_temp(self):
        return decode_value(u16(self.blocks["main"], 30))

    @property
    def cal_hum(self):
        return decode_value(u16(self.blocks["main"], 46))

    @property
    def sensor_selectable(self):
        return self.firmware >= 16

    @property
    def sensor_choices(self):
        codes = [4, 2, 5]
        if self.firmware >= 15 or self.model_code == 53259:
            codes += [8, 9, 7]
        return codes

    @property
    def disabled_limit(self):
        return 400.0 if self.protocol_version >= 35 else 300.0

    def _limit(self, block, offset):
        value = decode_value(u16(self.blocks[block], offset))
        return None if abs(value) in (300.0, 400.0) else value

    @property
    def temp_highs(self):
        """[H1, H2, H3]. ElitechLog cho GSP-6 Pro chỉ dùng H1."""
        return [self._limit("main", o) for o in (36, 34, 32)]

    @property
    def temp_lows(self):
        return [self._limit("main", o) for o in (38, 40)]

    @property
    def temp_high(self):
        return self.temp_highs[0]

    @property
    def temp_low(self):
        return self.temp_lows[0]

    @property
    def hum_high(self):
        return self._limit("alarm", 16)

    @property
    def hum_low(self):
        return self._limit("alarm", 18)

    def to_dict(self):
        def stamp(value):
            return value.isoformat(sep=" ") if value else None

        data = {key: getattr(self, key) for key in (
            "model", "model_code", "serial", "name", "trip_number", "description", "firmware",
            "protocol_version", "battery_level", "state_code", "state", "unit", "sensor",
            "sensor_code", "channels", "record_count", "capacity", "interval",
            "shorten_on_alarm", "start_mode", "delay", "stop_button", "circular", "key_tone",
            "buzzer", "buzzer_interval", "display_time", "max_min_days", "cal_temp", "cal_hum",
            "temp_high", "temp_low", "hum_high", "hum_low", "sensor_selectable", "sensor_choices",
        )}
        for key in ("device_time", "start_time", "start_at"):
            data[key] = stamp(getattr(self, key))
        data["sensor_names"] = {code: name for code, (name, _) in SENSORS.items()}
        data["writable"] = self.model_code in WRITABLE_MODELS
        return data

    def settings(self) -> dict:
        """Các mục cài đặt hiện tại, dùng làm mẫu cấu hình cho máy khác."""
        data = {key: getattr(self, key) for key in CHANGE_KEYS
                if key not in ("unit", "start_at", "sensor_type")}
        data["unit"] = self.unit[-1]
        if self.sensor_selectable and self.sensor_code in self.sensor_choices:
            data["sensor_type"] = self.sensor_code
        if self.start_at:
            data["start_at"] = f"{self.start_at:%Y-%m-%d %H:%M}"
        return data


CHANGE_KEYS = (
    "name", "description", "interval", "start_mode", "start_at", "delay", "stop_button",
    "circular", "shorten_on_alarm", "unit", "temp_high", "temp_low", "hum_high", "hum_low",
    "cal_temp", "cal_hum", "buzzer", "buzzer_interval", "key_tone", "display_time",
    "max_min_days", "sensor_type",
)


def parse_start_at(value) -> datetime:
    try:
        return datetime.fromisoformat(str(value)).replace(second=0, microsecond=0)
    except ValueError:
        raise Gsp6Error("Giờ hẹn phải có dạng YYYY-MM-DD HH:MM") from None


def convert_temperature(value: float, unit: str) -> float:
    """Đổi một mốc nhiệt độ sang đơn vị `unit` ('C' hoặc 'F')."""
    return round(value * 1.8 + 32, 1) if unit == "F" else round((value - 32) / 1.8, 1)


def complete_changes(config: Config, changes: dict) -> dict:
    """Kiểm tra tham số, và đổi sẵn ngưỡng nếu người dùng đổi đơn vị nhiệt độ."""
    unknown = set(changes) - set(CHANGE_KEYS)
    if unknown:
        raise Gsp6Error(f"Tham số không hỗ trợ: {', '.join(sorted(unknown))}")
    changes = dict(changes)

    def choice(key, options):
        if key in changes and (isinstance(changes[key], bool) or changes[key] not in options):
            shown = ", ".join(str(o) for o in options)
            raise Gsp6Error(f"{key} chỉ nhận: {shown}")

    def integer(key, low, high):
        value = changes.get(key, low)
        if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
            raise Gsp6Error(f"{key} phải là số nguyên từ {low} đến {high}")

    def number(key, low, high):
        value = changes.get(key)
        if value is None:
            return
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise Gsp6Error(f"{key} phải nằm trong khoảng {low:g} đến {high:g}")

    integer("interval", 10, 86400)
    integer("delay", 0, MAX_DELAY)
    for key in ("interval", "delay"):
        if changes.get(key, 0) % 10:
            raise Gsp6Error(f"{key} phải chia hết cho 10 giây")
    integer("max_min_days", 0, 15)
    for key in ("stop_button", "circular", "shorten_on_alarm", "key_tone"):
        if key in changes and not isinstance(changes[key], bool):
            raise Gsp6Error(f"{key} phải là bật hoặc tắt")
    choice("start_mode", ("now", "button", "timed"))
    choice("unit", ("C", "F"))
    choice("buzzer", BEEPS)
    choice("buzzer_interval", BUZZER_INTERVAL_CHOICES)
    choice("display_time", tuple(DISPLAY_TIMES.values()))
    if "sensor_type" in changes:
        if not config.sensor_selectable:
            raise Gsp6Error("Firmware máy này không cho chọn loại đầu dò")
        choice("sensor_type", tuple(config.sensor_choices))
    for key in ("cal_temp", "cal_hum"):
        if key in changes and changes[key] is None:
            raise Gsp6Error(f"{key} không được để trống")
    number("cal_temp", -5, 5)
    number("cal_hum", -20, 20)

    old_unit = config.unit[-1]
    unit = changes.get("unit", old_unit)
    if unit != old_unit:
        for key in ("temp_high", "temp_low"):
            current = getattr(config, key)
            if key not in changes and current is not None:
                changes[key] = convert_temperature(current, unit)
    temp_range = (-40.0, 185.0) if unit == "F" else (-40.0, 85.0)
    number("temp_high", *temp_range)
    number("temp_low", *temp_range)
    number("hum_high", 0, 100)
    number("hum_low", 0, 100)
    for high_key, low_key in (("temp_high", "temp_low"), ("hum_high", "hum_low")):
        if high_key in changes or low_key in changes:
            high = changes.get(high_key, getattr(config, high_key))
            low = changes.get(low_key, getattr(config, low_key))
            if None not in (high, low) and high - low < 0.5:
                raise Gsp6Error(f"{high_key} phải cao hơn {low_key} ít nhất 0,5")

    if "name" in changes:
        name = changes["name"]
        if not isinstance(name, str) or len(name.encode()) > 25:
            raise Gsp6Error("Tên máy tối đa 25 byte")
    if "description" in changes:
        description = changes["description"]
        if not (isinstance(description, str) and len(description) <= 100
                and all(32 <= ord(c) < 127 for c in description)):
            raise Gsp6Error("Mô tả chuyến tối đa 100 ký tự, không dấu (chỉ ASCII)")
    if "start_at" in changes:
        parse_start_at(changes["start_at"])
        if changes.get("start_mode", config.start_mode) != "timed":
            raise Gsp6Error("start_at chỉ dùng khi start_mode là 'timed'")
    return changes


def build_write_frames(config: Config, changes: dict, now: datetime, utc_offset: int) -> list[bytes]:
    """Dựng 7 khung ghi cấu hình, theo đúng thứ tự ElitechLog gửi.

    Bắt đầu từ dữ liệu vừa đọc khỏi máy, chỉ sửa trường được yêu cầu, rồi áp
    những giá trị mà ElitechLog luôn ghi. `utc_offset` tính bằng phút.
    """
    if config.model_code not in WRITABLE_MODELS:
        raise Gsp6Error(f"Chưa hỗ trợ ghi cấu hình cho {config.model}")
    changes = complete_changes(config, changes)
    disabled = config.disabled_limit

    def limit(value, sign):
        return encode_value(sign * disabled if value is None else value)

    info = bytearray(config.blocks["info"][:48])
    info[14:16] = b"\0\0"
    info[31] = 0
    if "sensor_type" in changes:
        info[33] &= ~0x02 & 0xFF
        info[35] = info[35] & 0xF0 | (changes["sensor_type"] - 1)
    if info[35] & 0x0F:  # đầu dò mã > 1 ghi ở byte 35, bit cũ phải tắt
        info[33] &= ~0x02 & 0xFF
    if "unit" in changes:
        info[33] = info[33] & ~0x08 | (changes["unit"] == "F") << 3
    info[33] = info[33] & 0x0F | 0xA0  # chế độ báo động ElitechLog luôn ghi
    if "circular" in changes:
        info[30] = info[30] & 0x7F | changes["circular"] << 7
    if "start_mode" in changes:
        code = {name: code for code, name in START_MODES.items()}[changes["start_mode"]]
        info[32] = info[32] & ~0x07 | code
    if "stop_button" in changes:
        info[32] = info[32] & ~0x08 | changes["stop_button"] << 3
    info[32] |= 0x10  # luôn cho dừng bằng phần mềm
    hours, minutes = divmod(abs(utc_offset), 60)
    info[36] = (-hours) % 24 if utc_offset < 0 else hours
    info[37] &= 0xC0
    info[38] &= 0xF8
    if "display_time" in changes:
        code = {seconds: code for code, seconds in DISPLAY_TIMES.items()}[changes["display_time"]]
        info[38] = info[38] & 0x0F | code << 4
    info[39] &= 0x10
    info[40:47] = encode_datetime(now)
    info[47] = minutes

    main = bytearray(config.blocks["main"][:48])
    placeholder = bytes([12, 1, 1, 1, 1, 1, 1, 0])
    mode = info[32] & 7
    if mode == 2:
        when = parse_start_at(changes["start_at"]) if "start_at" in changes else config.start_at
        if when is None or (when - now.replace(tzinfo=None)).total_seconds() <= 60:
            raise Gsp6Error("Giờ hẹn phải sau hiện tại ít nhất 1 phút")
        main[0:8] = encode_datetime(when) + b"\0"
    else:
        main[0:8] = placeholder
    main[8:16] = placeholder
    if "delay" in changes:
        main[16:18] = (changes["delay"] // 10).to_bytes(2, "big")
    if mode != 1:  # trễ khởi động chỉ dùng khi bấm nút
        main[16:18] = b"\0\0"
    main[18:22] = CAPACITY.to_bytes(4, "big")
    main[22:28] = bytes(6)  # bộ đếm bản ghi
    if "interval" in changes:
        main[28:30] = (changes["interval"] // 10).to_bytes(2, "big")
    if "cal_temp" in changes:
        main[30:32] = encode_value(changes["cal_temp"])
    # GSP-6 Pro chỉ có một mức ngưỡng: H2, H3, L2 luôn tắt.
    main[32:36] = limit(None, 1) * 2
    main[40:42] = limit(None, -1)
    if "temp_high" in changes:
        main[36:38] = limit(changes["temp_high"], 1)
    if "temp_low" in changes:
        main[38:40] = limit(changes["temp_low"], -1)
    main[42:44] = b"\0\0"
    main[45] = 0
    if "cal_hum" in changes:
        main[46:48] = encode_value(changes["cal_hum"])

    alarm = bytearray(config.blocks["alarm"][:47])
    alarm[10:16] = bytes(6)
    if "hum_high" in changes:
        alarm[16:18] = limit(changes["hum_high"], 1)
    if "hum_low" in changes:
        alarm[18:20] = limit(changes["hum_low"], -1)
    if "shorten_on_alarm" in changes:
        alarm[20] = int(changes["shorten_on_alarm"])
    alarm[20] = bool(alarm[20]) and u16(main, 28) * 10 > 60  # chu kỳ ngắn sẵn thì tắt
    if "key_tone" in changes:
        alarm[21] = int(changes["key_tone"])
    alarm[21] = bool(alarm[21])
    if "max_min_days" in changes:
        alarm[23] = alarm[23] & 0x01 | changes["max_min_days"] << 3
    if "buzzer" in changes:
        alarm[28] = changes["buzzer"]
    if alarm[28] not in BEEPS:  # máy coi giá trị lạ là tắt còi
        alarm[28] = 0
    if "buzzer_interval" in changes:
        code = {m: code for code, m in BUZZER_INTERVALS.items()}[changes["buzzer_interval"]]
        alarm[29] = code
    alarm[30:32] = b"\0\0"
    if not info[33] & 1:  # không đặt mật khẩu
        alarm[32:38] = bytes(6)
    alarm[38:] = bytes(len(alarm) - 38)

    desc1, desc2 = config.blocks["desc1"][:52], config.blocks["desc2"][:48]
    if "description" in changes:
        padded = changes["description"].encode("ascii").ljust(100, b"\0")
        desc1, desc2 = padded[:52], padded[52:]

    name = config.blocks["name"][16:41]
    if "name" in changes:
        name = changes["name"].encode().ljust(25, b"\0")

    return [
        write_request(0, bytes(info)),
        write_request(48, bytes(main)),
        write_request(96, bytes(alarm), declared=48),
        write_request(152, desc1),
        write_request(204, desc2),
        write_request(253, config.blocks["custom"][:47]),
        write_request(316, bytes(name)),
    ]
