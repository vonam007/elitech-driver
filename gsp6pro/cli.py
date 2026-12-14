"""Giao diện dòng lệnh."""

import argparse
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from . import Gsp6Error, __version__
from .analysis import analyze
from .config import RECORD_NOW
from .device import Device, open_device
from .doctor import report, udev_help
from .export import columns, write
from .fake import FakeTransport
from .history import History
from .transport import list_hidraw


def on_off(value: str) -> bool:
    if value not in ("on", "off"):
        raise argparse.ArgumentTypeError("chỉ nhận on hoặc off")
    return value == "on"


def limit(value: str):
    return None if value == "off" else float(value)


# tên tham số của configure -> (tên tuỳ chọn, hàm chuyển đổi, mô tả)
OPTIONS = {
    "name": ("--name", str, "tên máy (tối đa 25 byte)"),
    "description": ("--description", str, "mô tả chuyến (không dấu, tối đa 100 ký tự)"),
    "interval": ("--interval", int, "chu kỳ ghi, giây (10..86400, chia hết cho 10)"),
    "start_mode": ("--start", str, "now, button hoặc timed"),
    "start_at": ("--start-at", str, "giờ hẹn 'YYYY-MM-DD HH:MM' (với --start timed)"),
    "delay": ("--delay", int, "trễ khởi động khi bấm nút, giây (tối đa 43200)"),
    "unit": ("--unit", str, "đơn vị nhiệt độ: C hoặc F"),
    "sensor_type": ("--sensor", int, "mã đầu dò: 4 nhiệt-ẩm, 2 gel, 5 siêu lạnh, 8, 9, 7"),
    "temp_high": ("--temp-high", limit, "ngưỡng nhiệt cao, hoặc off"),
    "temp_low": ("--temp-low", limit, "ngưỡng nhiệt thấp, hoặc off"),
    "hum_high": ("--hum-high", limit, "ngưỡng ẩm cao, hoặc off"),
    "hum_low": ("--hum-low", limit, "ngưỡng ẩm thấp, hoặc off"),
    "shorten_on_alarm": ("--short-on-alarm", on_off, "ghi mỗi phút khi vượt ngưỡng: on/off"),
    "buzzer": ("--buzzer", int, "số tiếng còi báo động: 0, 3, 10"),
    "buzzer_interval": ("--buzzer-interval", int, "phút giữa hai lần còi: 5, 10, 20, 30"),
    "key_tone": ("--key-tone", on_off, "tiếng bấm nút: on/off"),
    "display_time": ("--display-time", int, "giây sáng màn hình: 0 (luôn), 15, 30, 45, 60"),
    "max_min_days": ("--max-min-days", int, "cực trị trên màn hình theo số ngày, 0..15"),
    "stop_button": ("--stop-button", on_off, "cho dừng bằng nút: on/off"),
    "circular": ("--circular", on_off, "ghi vòng khi đầy: on/off"),
    "cal_temp": ("--cal-temp", float, "hiệu chỉnh nhiệt độ, -5..5"),
    "cal_hum": ("--cal-hum", float, "hiệu chỉnh độ ẩm, -20..20"),
}


def build_parser():
    parser = argparse.ArgumentParser(
        prog="gsp6", description="Phần mềm Linux cho Elitech GSP-6 Pro (không chính thức)."
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--device", help="chỉ định /dev/hidrawN")
    parser.add_argument("--demo", action="store_true", help="dùng máy giả lập, không cần cắm gì")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("app", help="mở cửa sổ ứng dụng (mặc định)")
    sub.add_parser("doctor", help="kiểm tra kết nối và quyền truy cập")
    sub.add_parser("udev", help="hướng dẫn cấp quyền truy cập USB")
    sub.add_parser("info", help="xem thông tin và cài đặt của máy").add_argument(
        "--json", action="store_true"
    )
    download = sub.add_parser("download", help="tải dữ liệu (csv, txt, xlsx, pdf theo đuôi file)")
    download.add_argument("-o", "--output", help="đường dẫn file")
    sub.add_parser("history", help="liệt kê các lần tải đã lưu")
    export = sub.add_parser("export", help="xuất một lần tải trong lịch sử ra file")
    export.add_argument("id", type=int)
    export.add_argument("output")
    sub.add_parser("backup", help="lưu cấu hình và dữ liệu thô (dùng khi báo lỗi)")
    template = sub.add_parser("template", help="lưu cài đặt hiện tại thành mẫu")
    template.add_argument("output")

    configure = sub.add_parser(
        "configure", help="cài đặt máy + đồng bộ giờ (XOÁ dữ liệu trong máy)"
    )
    configure.add_argument("--template", help="nạp mẫu cấu hình .json")
    for key, (flag, kind, help_text) in OPTIONS.items():
        # SUPPRESS để phân biệt "không truyền" với "--temp-high off" (None).
        configure.add_argument(
            flag, dest=key, type=kind, help=help_text, default=argparse.SUPPRESS
        )
    sync = sub.add_parser("sync-time", help="đồng bộ giờ rồi ghi ngay (XOÁ dữ liệu trong máy)")
    stop = sub.add_parser("stop", help="dừng ghi")
    for command in (configure, sync, stop):
        command.add_argument("-y", "--yes", action="store_true", help="không hỏi xác nhận")

    web = sub.add_parser("web", help="mở giao diện đồ hoạ trên trình duyệt")
    web.add_argument("--port", type=int, default=8765)
    web.add_argument("--no-browser", action="store_true")
    return parser


def progress(done, total):
    if sys.stderr.isatty():
        print(f"\rĐang tải {done}/{total} mẫu", end="" if done < total else "\n", file=sys.stderr)


def confirm(question, assume_yes):
    if assume_yes:
        return
    if input(f"{question} Gõ 'yes' để tiếp tục: ").strip().lower() != "yes":
        raise Gsp6Error("Đã huỷ.")


def fmt_limit(value, unit):
    return "tắt" if value is None else f"{value:g}{unit}"


def on(value):
    return "bật" if value else "tắt"


def print_info(config):
    d = config.to_dict()
    unit = d["unit"]
    rows = [
        ("Model", f"{d['model']}  (firmware {d['firmware']}, giao thức {d['protocol_version']})"),
        ("Số serial", d["serial"]),
        ("Tên máy", d["name"]),
        ("Mô tả", d["description"]),
        ("Đầu dò", d["sensor"]),
        ("Trạng thái", d["state"]),
        ("Mức pin", d["battery_level"]),
        ("Giờ trên máy", d["device_time"]),
        ("Bắt đầu ghi", d["start_time"]),
        ("Số mẫu", f"{d['record_count']} / {d['capacity']}"),
        ("Chu kỳ ghi", f"{d['interval']} giây"),
        ("Khởi động", {"now": "ghi ngay", "button": "bấm nút", "timed": "hẹn giờ"}[d["start_mode"]]),
        ("Giờ hẹn", d["start_at"]),
        ("Trễ khởi động", f"{d['delay']} giây"),
        ("Ngưỡng nhiệt cao/thấp",
         f"{fmt_limit(d['temp_high'], unit)} / {fmt_limit(d['temp_low'], unit)}"),
        ("Ngưỡng ẩm cao/thấp", f"{fmt_limit(d['hum_high'], '%')} / {fmt_limit(d['hum_low'], '%')}"),
        ("Ghi mỗi phút khi vượt", on(d["shorten_on_alarm"])),
        ("Còi báo động", f"{d['buzzer']} tiếng, mỗi {d['buzzer_interval']} phút"
         if d["buzzer"] else "tắt"),
        ("Tiếng bấm nút", on(d["key_tone"])),
        ("Màn hình sáng", f"{d['display_time']} giây" if d["display_time"] else "luôn sáng"),
        ("Dừng bằng nút", "có" if d["stop_button"] else "không"),
        ("Ghi vòng", "có" if d["circular"] else "không"),
        ("Hiệu chỉnh nhiệt/ẩm", f"{d['cal_temp']:g} / {d['cal_hum']:g}"),
    ]
    width = max(len(label) for label, _ in rows)
    for label, value in rows:
        print(f"{label:<{width}}  {value if value not in (None, '') else '-'}")


def read_template(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Gsp6Error(f"Không đọc được mẫu {path}: {error}") from None
    if not isinstance(data, dict):
        raise Gsp6Error("Mẫu cấu hình không hợp lệ")
    return data


def run(args):
    args.command = args.command or "app"
    if args.command == "doctor":
        print(report())
        return
    if args.command == "udev":
        print(udev_help())
        return

    # Demo dùng lịch sử tạm, không lẫn vào dữ liệu thật.
    history = History(Path(tempfile.mkdtemp()) / "demo.db" if args.demo else None)
    demo = FakeTransport() if args.demo else None

    def connect():
        return Device(demo) if args.demo else open_device(args.device)

    if args.command in ("app", "web"):
        from .web import App, serve

        app = App(connect, history, present=(lambda: True) if args.demo else list_hidraw)
        if args.command == "app":
            from .desktop import run as run_app

            run_app(app, demo=args.demo)
        else:
            serve(app, args.port, open_browser=not args.no_browser, demo=args.demo)
        return
    if args.command == "history":
        for item in history.list():
            print(f"{item['id']:>4}  {item['serial']}  {item['first']} → {item['last']}  "
                  f"{item['count']} mẫu  {item['remark']}")
        return
    if args.command == "export":
        config, records = history.load(args.id)
        write(args.output, config, records)
        print(f"Đã lưu {args.output}")
        return

    with connect() as device:
        if args.command == "info":
            config = device.read_config()
            if args.json:
                print(json.dumps(config.to_dict(), ensure_ascii=False, indent=2))
            else:
                print_info(config)
        elif args.command == "template":
            settings = device.read_config().settings()
            for key in ("cal_temp", "cal_hum"):
                settings.pop(key)
            Path(args.output).write_text(
                json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"Đã lưu {args.output}")
        elif args.command == "download":
            config, records = device.download(progress)
            if not records:
                raise Gsp6Error("Máy không có dữ liệu.")
            history.save(config, records)
            path = Path(args.output or f"{config.serial}-{datetime.now():%Y%m%d-%H%M%S}.csv")
            write(path, config, records)
            result = analyze(config, records)
            print(f"Đã lưu {result['count']} mẫu vào {path}")
            print(f"Từ {result['from']} đến {result['to']}")
            for key, name in zip(("value1", "value2"), columns(config)):
                if result[key]:
                    s = result[key]
                    print(f"{name}: thấp nhất {s['min']}, cao nhất {s['max']}, trung bình {s['avg']}")
            if result["mkt"][0] is not None:
                print(f"MKT: {result['mkt'][0]} {config.unit}")
        elif args.command == "backup":
            print(f"Đã lưu: {device.backup(progress=progress)}")
        elif args.command == "stop":
            confirm("Dừng ghi?", args.yes)
            print(f"Trạng thái mới: {device.stop().state}")
        else:
            changes = dict(RECORD_NOW) if args.command == "sync-time" else {}
            if getattr(args, "template", None):
                changes = read_template(args.template)
            changes.update({k: getattr(args, k) for k in OPTIONS if hasattr(args, k)})
            if args.command == "configure" and not changes:
                raise Gsp6Error("Chưa có gì để đổi. Xem: gsp6 configure --help")
            confirm(
                "Thao tác này XOÁ toàn bộ dữ liệu trong máy (sẽ tự sao lưu trước).", args.yes
            )
            backup, config = device.configure(changes, progress=progress, on_backup=history.save)
            print(f"Sao lưu: {backup}")
            print("Đã ghi cấu hình và đồng bộ giờ.\n")
            print_info(config)


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        run(args)
    except Gsp6Error as error:
        print(f"Lỗi: {error}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nĐã huỷ.", file=sys.stderr)
        return 130
    return 0
