"""Giao diện đồ hoạ: máy chủ nhỏ chỉ nghe trên 127.0.0.1."""

import json
import secrets
import subprocess
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import Gsp6Error
from .analysis import analyze
from .config import BUSY_STATES, RECORD_NOW, STATE_RECORDING
from .export import FORMATS, columns, filter_records, render
from .history import History

PAGE = Path(__file__).with_name("index.html")


def documents_dir() -> Path:
    """Thư mục lưu file Excel tự động: <Tài liệu>/GSP-6 Pro."""
    try:
        found = subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True,
                               timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        found = ""
    base = Path(found) if found and Path(found) != Path.home() else Path.home() / "Documents"
    return base / "GSP-6 Pro"


def file_stem(config, records) -> str:
    stem = "".join(c for c in config.serial if c.isalnum()) or "gsp6pro"
    if records:
        stem += f"-{records[0].time:%Y%m%d-%H%M}"
    return stem


def dataset(config, records, item_id):
    return {
        "id": item_id,
        "config": config.to_dict(),
        "columns": columns(config),
        "analysis": analyze(config, records),
        "records": [
            [f"{r.time:%Y-%m-%d %H:%M:%S}", r.value1, r.value2, r.error] for r in records
        ],
    }


class App:
    def __init__(self, connect, history=None, present=None, save_dir=None):
        self.connect = connect
        self.save_dir = save_dir or documents_dir
        self.history = history or History()
        self.present = present or (lambda: True)
        self.lock = threading.Lock()  # chỉ một yêu cầu được nói chuyện với máy
        self.token = secrets.token_hex(16)
        self.config = None  # cấu hình đọc gần nhất từ máy đang cắm
        self.latest = None  # (id, config, records) của lần tải gần nhất
        self._progress = (0, 0)

    def set_progress(self, done, total):
        self._progress = (done, total)

    def _data(self, item_id):
        """(config, records) theo id trong lịch sử; id rỗng là lần tải gần nhất."""
        if self.latest and item_id in (None, self.latest[0]):
            return self.latest[1:]
        if item_id is None:
            raise Gsp6Error("Chưa có dữ liệu")
        return self.history.load(item_id)

    # --- các lệnh POST ---
    def api_progress(self, _body):  # không lấy khoá: phải trả lời được trong lúc đang tải
        return {"done": self._progress[0], "total": self._progress[1]}

    def api_present(self, _body):
        return {"present": bool(self.present())}

    def api_info(self, _body):
        with self.lock, self.connect() as device:
            self.config = device.read_config()
        return self.config.to_dict()

    def api_download(self, _body):
        with self.lock, self.connect() as device:
            self.set_progress(0, 0)
            config, records = device.download(self.set_progress)
        self.config = config
        item_id = self.history.save(config, records)
        self.latest = (item_id, config, records)
        return dataset(config, records, item_id)

    def api_configure(self, body):
        with self.lock, self.connect() as device:
            self.set_progress(0, 0)
            backup, config = device.configure(
                body, progress=self.set_progress, on_backup=self.history.save)
        self.config, self.latest = config, None
        return {"backup": str(backup), "config": config.to_dict()}

    def api_export_reset(self, _body):
        """Dừng ghi nếu cần, tải dữ liệu, lưu file Excel, xoá bộ nhớ máy rồi ghi ngay."""
        with self.lock, self.connect() as device:
            self.set_progress(0, 0)
            if device.read_config().state_code == STATE_RECORDING:
                device.stop()
            return self._export_then_record(device)

    def api_start(self, _body):
        """Bắt đầu ghi ngay. Máy còn mẫu thì lưu file Excel trước khi xoá."""
        with self.lock, self.connect() as device:
            self.set_progress(0, 0)
            config = device.read_config()
            if config.state_code in BUSY_STATES:
                raise Gsp6Error(f"Máy đang ở trạng thái '{config.state}', không cần bắt đầu ghi.")
            if config.record_count:
                return self._export_then_record(device)
            backup, self.config = device.configure(dict(RECORD_NOW), progress=self.set_progress)
        self.latest = None
        return {"file": None, "count": 0, "backup": str(backup),
                "config": self.config.to_dict(), "id": None}

    def _export_then_record(self, device):
        """Gọi khi đang giữ khoá. Chưa ghi xong file Excel thì không đụng vào dữ liệu trong máy."""
        config, records = device.download(self.set_progress)
        item_id = self.history.save(config, records)
        self.latest = (item_id, config, records)
        folder = Path(self.save_dir())
        path = folder / f"{file_stem(config, records)}-{datetime.now():%Y%m%d-%H%M%S}.xlsx"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            path.write_bytes(render("xlsx", config, records))
        except OSError as error:
            raise Gsp6Error(f"Không lưu được file Excel, chưa xoá gì: {error.strerror}") from None
        # Đã có file Excel và bản trong Lịch sử; configure còn tự sao lưu dữ liệu thô.
        backup, self.config = device.configure(dict(RECORD_NOW), progress=self.set_progress)
        return {"file": str(path), "count": len(records), "backup": str(backup),
                "config": self.config.to_dict(), "id": item_id}

    def api_stop(self, _body):
        with self.lock, self.connect() as device:
            self.config = device.stop()
        return self.config.to_dict()

    def api_analyze(self, body):
        config, records = self._data(body.get("id"))
        return analyze(config, filter_records(records, body.get("from", ""), body.get("to", "")))

    def api_history(self, body):
        action, item_id = body.get("action"), body.get("id")
        if action == "load":
            config, records = self.history.load(item_id)
            return dataset(config, records, item_id)
        if action == "remark":
            self.history.set_remark(item_id, body.get("remark", ""))
        elif action == "delete":
            self.history.delete(item_id)
            if self.latest and self.latest[0] == item_id:
                self.latest = None
        return {"items": self.history.list()}

    # --- tải file ---
    def export(self, kind, query):
        """(tên file, kiểu nội dung, nội dung) cho đường dẫn /export/<kind>."""
        args = {key: values[0] for key, values in parse_qs(query).items()}
        if kind == "template.json":
            if not self.config:
                raise Gsp6Error("Chưa đọc được cấu hình máy")
            settings = self.config.settings()
            for key in ("cal_temp", "cal_hum"):  # hiệu chỉnh riêng từng đầu dò
                settings.pop(key)
            body = json.dumps(settings, ensure_ascii=False, indent=2).encode()
            return "mau-cau-hinh.json", "application/json", body
        if kind not in FORMATS:
            raise Gsp6Error(f"Định dạng không hỗ trợ: {kind}")
        item_id = int(args["id"]) if args.get("id", "").isdigit() else None
        config, records = self._data(item_id)
        records = filter_records(records, args.get("from", ""), args.get("to", ""))
        return f"{file_stem(config, records)}.{kind}", FORMATS[kind], render(kind, config, records)


def make_handler(app: App, port: int):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    routes = {f"/api/{name[4:]}": getattr(app, name) for name in dir(app) if name.startswith("api_")}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _reply(self, status, body: bytes, content_type, extra=()):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for name, value in extra:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status, data):
            self._reply(status, json.dumps(data, ensure_ascii=False).encode(),
                        "application/json; charset=utf-8")

        def _host_ok(self):
            # Chặn DNS rebinding từ trang web lạ.
            if self.headers.get("Host") in allowed_hosts:
                return True
            self._json(403, {"error": "Host không hợp lệ"})
            return False

        def do_GET(self):
            if not self._host_ok():
                return
            url = urlsplit(self.path)
            if url.path == "/":
                page = PAGE.read_text(encoding="utf-8").replace("__TOKEN__", app.token)
                self._reply(200, page.encode(), "text/html; charset=utf-8")
            elif url.path.startswith("/export/"):
                try:
                    name, content_type, body = app.export(url.path[8:], url.query)
                except Gsp6Error as error:
                    return self._json(400, {"error": str(error)})
                self._reply(200, body, content_type,
                            [("Content-Disposition", f'attachment; filename="{name}"')])
            else:
                self._json(404, {"error": "Không có"})

        def do_POST(self):
            if not self._host_ok():
                return
            if not secrets.compare_digest(self.headers.get("X-Token", ""), app.token):
                return self._json(403, {"error": "Phiên đã cũ, hãy tải lại trang"})
            action = routes.get(self.path)
            if not action:
                return self._json(404, {"error": "Không có"})
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 <= length <= 10000:
                    raise ValueError
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._json(400, {"error": "Yêu cầu không hợp lệ"})
            try:
                self._json(200, action(body))
            except Gsp6Error as error:
                self._json(400, {"error": str(error)})
            except Exception as error:  # hiện lỗi ra giao diện thay vì treo
                self._json(500, {"error": f"Lỗi nội bộ: {error!r}"})

    return Handler


def make_server(app: App, port: int):
    """port=0 để hệ điều hành chọn cổng trống."""
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), None)
    except OSError as error:
        raise Gsp6Error(f"Không mở được cổng {port}: {error.strerror}. Thử --port khác.") from None
    server.RequestHandlerClass = make_handler(app, server.server_address[1])
    return server


def serve(app: App, port=8765, open_browser=True, demo=False):
    server = make_server(app, port)
    url = f"http://localhost:{port}/"
    print(f"Giao diện: {url}{'  (chế độ demo)' if demo else ''}\nBấm Ctrl+C để thoát.", flush=True)
    if open_browser:
        webbrowser.open(url)
    with server:
        server.serve_forever()
