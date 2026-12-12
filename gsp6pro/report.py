"""Báo cáo PDF: thông tin máy, thống kê, báo động, đồ thị và bảng số liệu."""

import io
from datetime import datetime
from pathlib import Path

from . import Gsp6Error
from .analysis import analyze, format_duration
from .export import columns

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
COLORS = ("#3b78d8", "#17a05e")
LIMIT_COLOR = "#e8760c"
ALARM_COLOR = "#c92a2a"
START = {"now": "Ghi ngay", "button": "Bấm nút", "timed": "Hẹn giờ"}


def _load():
    try:
        from reportlab.lib.colors import HexColor, black, grey
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfgen.canvas import Canvas
    except ImportError:
        raise Gsp6Error(
            "Cần thư viện để xuất PDF: sudo apt install python3-reportlab fonts-dejavu-core"
        ) from None
    try:
        pdfmetrics.registerFont(TTFont("Sans", str(FONT_DIR / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("Bold", str(FONT_DIR / "DejaVuSans-Bold.ttf")))
    except Exception:
        raise Gsp6Error("Thiếu phông chữ: sudo apt install fonts-dejavu-core") from None
    return Canvas, A4, HexColor, black, grey


def build_pdf(config, records) -> bytes:
    Canvas, A4, HexColor, black, grey = _load()
    width, height = A4
    left, right = 40, width - 40
    out = io.BytesIO()
    pdf = Canvas(out, pagesize=A4)
    pdf.setTitle(f"Báo cáo {config.model} {config.serial}")
    result = analyze(config, records)
    names = columns(config)
    page = 1

    def text(x, y, value, size=9, bold=False, color=black):
        pdf.setFillColor(color)
        pdf.setFont("Bold" if bold else "Sans", size)
        pdf.drawString(x, y, str(value))

    def footer():
        text(left, 24, f"Tạo lúc {datetime.now():%Y-%m-%d %H:%M} bởi gsp6pro (không chính thức)",
             7, color=grey)
        pdf.setFont("Sans", 7)
        pdf.drawRightString(right, 24, f"Trang {page}")

    def heading(y, value):
        text(left, y, value, 11, bold=True)
        pdf.setStrokeColor(HexColor("#cccccc"))
        pdf.line(left, y - 4, right, y - 4)
        return y - 18

    def pairs(y, items):
        for i in range(0, len(items), 2):
            for column, (label, value) in enumerate(items[i : i + 2]):
                x = left + column * (right - left) / 2
                text(x, y, label, color=grey)
                text(x + 100, y, "--" if value in (None, "") else value)
            y -= 14
        return y - 8

    y = height - 50
    text(left, y, "Báo cáo dữ liệu nhiệt độ, độ ẩm", 16, bold=True)
    y -= 28
    y = heading(y, "Thiết bị")
    y = pairs(y, [
        ("Model", config.model), ("Số serial", config.serial),
        ("Tên máy", config.name), ("Firmware", config.firmware),
        ("Đầu dò", config.sensor), ("Đơn vị", config.unit),
        ("Chu kỳ ghi", f"{config.interval} giây"), ("Khởi động", START[config.start_mode]),
    ])
    if config.description:
        text(left, y + 8, "Mô tả", color=grey)
        text(left + 100, y + 8, config.description[:90])
        y -= 14

    y = heading(y, "Thống kê")
    summary = [("Số mẫu", result["count"]), ("Thời gian ghi", result["elapsed"]),
               ("Mẫu đầu", result["from"]), ("Mẫu cuối", result["to"])]
    for i, name in enumerate(names):
        stats = result[f"value{i + 1}"]
        if stats:
            summary += [(name.split(" (")[0] + " thấp / cao", f"{stats['min']} / {stats['max']}"),
                        ("Trung bình", stats["avg"])]
    for i, mkt in enumerate(result["mkt"]):
        summary.append((f"MKT{' kênh ' + str(i + 1) if i else ''}",
                        None if mkt is None else f"{mkt} {config.unit}"))
    y = pairs(y, summary)

    y = heading(y, "Báo động")
    heads = ("Loại", "Ngưỡng", "Số đợt", "Tổng thời gian", "Lần đầu", "Cực trị")
    stops = (0, 100, 155, 200, 290, 410)
    for x, head in zip(stops, heads):
        text(left + x, y, head, 8, bold=True)
    y -= 13
    for alarm in result["alarms"]:
        color = HexColor(ALARM_COLOR) if alarm["events"] else black
        row = (alarm["label"], f"{alarm['limit']:g}", alarm["events"],
               format_duration(alarm["seconds"]), alarm["first"] or "--",
               "--" if alarm["extreme"] is None else alarm["extreme"])
        for x, value in zip(stops, row):
            text(left + x, y, value, 8, color=color)
        y -= 12
    if not result["alarms"]:
        text(left, y, "Máy không đặt ngưỡng báo động.", 8, color=grey)
        y -= 12
    y -= 14

    # Đồ thị: mỗi kênh một khung.
    for channel, name in enumerate(names):
        box = 150
        if y - box - 30 < 40:
            footer()
            pdf.showPage()
            page += 1
            y = height - 50
        y = heading(y, name)
        values = [(r.time, (r.value1, r.value2)[channel]) for r in records]
        numbers = [v for _, v in values if v is not None]
        if not numbers:
            text(left, y, "Không có số liệu.", 8, color=grey)
            y -= 20
            continue
        limits = ((config.hum_high, config.hum_low) if channel == 1 and config.channels == "th"
                  else (config.temp_high, config.temp_low))
        limits = [v for v in limits if v is not None]
        low, high = min(numbers + limits), max(numbers + limits)
        pad = (high - low) * 0.08 or 1
        low, high = low - pad, high + pad
        x0, x1, y1 = left + 34, right, y
        y0 = y1 - box
        first, last = values[0][0], values[-1][0]
        span = (last - first).total_seconds() or 1

        def px(time):
            return x0 + (time - first).total_seconds() / span * (x1 - x0)

        def py(value):
            return y0 + (value - low) / (high - low) * box

        pdf.setLineWidth(0.3)
        for i in range(6):
            level = low + (high - low) * i / 5
            pdf.setStrokeColor(HexColor("#dddddd"))
            pdf.line(x0, py(level), x1, py(level))
            text(left, py(level) - 3, f"{level:.1f}", 7, color=grey)
        pdf.setStrokeColor(HexColor(LIMIT_COLOR))
        pdf.setDash(4, 3)
        for limit in limits:
            pdf.line(x0, py(limit), x1, py(limit))
        pdf.setDash()
        pdf.setStrokeColor(HexColor(COLORS[channel]))
        pdf.setLineWidth(0.8)
        # Gộp theo cột để file gọn mà vẫn giữ đỉnh và đáy.
        step = max(1, -(-len(values) // 500))
        path, pen = pdf.beginPath(), False
        for i in range(0, len(values), step):
            chunk = [p for p in values[i : i + step] if p[1] is not None]
            if not chunk:
                pen = False
                continue
            extremes = {min(chunk, key=lambda p: p[1]), max(chunk, key=lambda p: p[1])}
            for time, value in sorted(extremes, key=lambda p: p[0]):
                (path.lineTo if pen else path.moveTo)(px(time), py(value))
                pen = True
        pdf.drawPath(path)
        text(x0, y0 - 10, f"{first:%Y-%m-%d %H:%M}", 7, color=grey)
        pdf.setFont("Sans", 7)
        pdf.drawRightString(x1, y0 - 10, f"{last:%Y-%m-%d %H:%M}")
        y = y0 - 30

    y -= 6
    text(left, max(y, 50), "Người kiểm tra: ______________________      Ngày: ______________", 9)
    footer()
    pdf.showPage()
    page += 1

    # Bảng số liệu, 3 cột mỗi trang.
    per_column, columns_per_page = 68, 3
    column_width = (right - left) / columns_per_page
    values_header = " / ".join(n.split(" (")[0] for n in names)
    for start in range(0, len(records), per_column * columns_per_page):
        text(left, height - 40, f"Số liệu: Thời gian   {values_header}", 10, bold=True)
        for column in range(columns_per_page):
            chunk = records[start + column * per_column : start + (column + 1) * per_column]
            x = left + column * column_width
            for row, record in enumerate(chunk):
                channels = (record.value1, record.value2)[: len(names)]
                alarm = any(
                    value is not None and (
                        (high is not None and value > high) or (low is not None and value < low))
                    for value, high, low in zip(
                        channels, *_limits_by_channel(config, len(names)))
                )
                shown = " / ".join("--" if v is None else f"{v:g}" for v in channels)
                text(x, height - 58 - row * 10.8, f"{record.time:%d/%m/%y %H:%M:%S}  {shown}", 7,
                     color=HexColor(ALARM_COLOR) if alarm else black)
        footer()
        pdf.showPage()
        page += 1

    pdf.save()
    return out.getvalue()


def _limits_by_channel(config, count):
    highs, lows = [config.temp_high, config.temp_high], [config.temp_low, config.temp_low]
    if config.channels == "th":
        highs[1], lows[1] = config.hum_high, config.hum_low
    return highs[:count], lows[:count]
