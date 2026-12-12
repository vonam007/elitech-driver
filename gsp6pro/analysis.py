"""Thống kê: cực trị, trung bình, MKT và các đợt vượt ngưỡng."""

import math
from datetime import timedelta

from .config import Config

# Hằng số chuẩn khi tính MKT: ΔH = 83,144 kJ/mol, nên ΔH/R = 10000 K.
DELTA_H_OVER_R = 10000.0


def mean_kinetic_temperature(values, unit="°C"):
    values = [v for v in values if v is not None]
    if not values:
        return None
    kelvin = [((v - 32) / 1.8 if unit == "°F" else v) + 273.15 for v in values]
    mean = sum(math.exp(-DELTA_H_OVER_R / k) for k in kelvin) / len(kelvin)
    celsius = DELTA_H_OVER_R / -math.log(mean) - 273.15
    return round(celsius * 1.8 + 32 if unit == "°F" else celsius, 2)


def _stats(values):
    values = [v for v in values if v is not None]
    if not values:
        return None
    return {"min": min(values), "max": max(values), "avg": round(sum(values) / len(values), 2)}


def _durations(records, interval):
    """Mỗi mẫu đại diện cho khoảng thời gian tới mẫu kế tiếp."""
    default = timedelta(seconds=interval)
    for record, following in zip(records, records[1:] + [None]):
        gap = following.time - record.time if following else default
        yield min(gap, default) if gap > timedelta(0) else default


def alarm_summary(config: Config, records) -> list[dict]:
    checks = [("Nhiệt độ cao", "value1", config.temp_high, True),
              ("Nhiệt độ thấp", "value1", config.temp_low, False)]
    if config.channels == "th":
        checks += [("Độ ẩm cao", "value2", config.hum_high, True),
                   ("Độ ẩm thấp", "value2", config.hum_low, False)]
    elif config.channels == "tt":
        checks += [("Nhiệt độ 2 cao", "value2", config.temp_high, True),
                   ("Nhiệt độ 2 thấp", "value2", config.temp_low, False)]

    durations = list(_durations(records, config.interval))
    result = []
    for label, field, limit, above in checks:
        if limit is None:
            continue
        events, total, first, extreme, inside = 0, timedelta(0), None, None, False
        for record, duration in zip(records, durations):
            value = getattr(record, field)
            over = value is not None and (value > limit if above else value < limit)
            if over:
                events += not inside
                total += duration
                first = first or record.time
                if extreme is None or (value > extreme if above else value < extreme):
                    extreme = value
            inside = over
        result.append({
            "label": label, "limit": limit, "events": events,
            "seconds": int(total.total_seconds()),
            "first": first.isoformat(sep=" ") if first else None, "extreme": extreme,
        })
    return result


def format_duration(seconds: int) -> str:
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, seconds = divmod(rest, 60)
    return (f"{days} ngày " if days else "") + f"{hours:02}:{minutes:02}:{seconds:02}"


def analyze(config: Config, records) -> dict:
    first = records[0].time if records else None
    last = records[-1].time if records else None
    temperature_channels = ["value1"] + (["value2"] if config.channels == "tt" else [])
    return {
        "count": len(records),
        "from": first.isoformat(sep=" ") if first else None,
        "to": last.isoformat(sep=" ") if last else None,
        "elapsed": format_duration(int((last - first).total_seconds())) if records else None,
        "value1": _stats(r.value1 for r in records),
        "value2": _stats(r.value2 for r in records),
        "mkt": [
            mean_kinetic_temperature((getattr(r, field) for r in records), config.unit)
            for field in temperature_channels
        ],
        "alarms": alarm_summary(config, records),
    }
