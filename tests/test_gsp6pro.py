import contextlib
import importlib.util
import io
import json
import tempfile
import threading
import unittest
import zipfile
from datetime import datetime, timedelta
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from gsp6pro import Gsp6Error, cli, doctor
from gsp6pro.analysis import analyze, mean_kinetic_temperature
from gsp6pro.config import build_write_frames, decode_value, encode_value
from gsp6pro.device import Device
from gsp6pro.export import filter_records, render, table
from gsp6pro.fake import FakeTransport, encode_sample
from gsp6pro.history import History
from gsp6pro.protocol import (
    CONTROL_FORMAT, CONTROL_STOP, OP_PARAM, OP_RECORD, checksum, control_request, read_request,
)
from gsp6pro.records import decode_records, decode_sample
from gsp6pro.web import App, make_server

START = datetime(2026, 12, 1, 8, 0, 0)


class ProtocolTest(unittest.TestCase):
    def test_read_request_matches_elitechlog(self):
        self.assertEqual(read_request(OP_PARAM, 0, 48).hex(), "33cc000c030000000000303e")
        # địa chỉ 300 = 0x012C: byte 7 là phần giữa, byte 8 là phần thấp
        self.assertEqual(read_request(OP_PARAM, 300, 48)[7:11], bytes([1, 0x2C, 0, 48]))
        self.assertEqual(read_request(OP_RECORD, 70000, 12)[7:11], bytes([0x11, 0x70, 0x01, 12]))

    def test_control_requests(self):
        for code in (CONTROL_FORMAT, CONTROL_STOP):
            frame = control_request(code)
            self.assertEqual(len(frame), 13)
            self.assertEqual(frame[:11], bytes([0x33, 0xCC, 0, 13, 0xC0, code, 0, 0, 0, 0, 1]))
            self.assertEqual(frame[12], checksum(frame[:12]))

    def test_values(self):
        for value in (0.0, 8.0, -40.0, 85.5, 400.0, -400.0):
            self.assertEqual(decode_value(int.from_bytes(encode_value(value), "big")), value)


class RecordTest(unittest.TestCase):
    def test_sample(self):
        self.assertEqual(decode_sample(encode_sample(-18.5, 60.0), "th")[:2], (-18.5, 60.0))
        self.assertIsNone(decode_sample(encode_sample(5.0, 60.0), "t")[1])

    def test_probe_error(self):
        raw = bytearray(encode_sample(-100.0, 50.0))
        raw[0] |= 0x40
        value1, value2, _, error = decode_sample(bytes(raw), "th")
        self.assertEqual((value1, value2, error), (None, 50.0, "Mất đầu dò"))
        # cùng giá trị nhưng không có cờ lỗi thì là số đo thật
        self.assertEqual(decode_sample(encode_sample(-100.0, 50.0), "th")[0], -100.0)

    def test_shortened_interval_after_alarm(self):
        fake = FakeTransport(count=0, interval=600, start=START)
        fake.blocks["alarm"][20] = 1
        config = Device(fake).read_config()
        data = b"".join(encode_sample(v, 50) for v in (5, 9, 9, 5, 5))
        steps = [(r.time - START).total_seconds() for r in decode_records(config, data)]
        self.assertEqual(steps, [0, 600, 660, 720, 1320])

    def test_circular_start_offset(self):
        fake = FakeTransport(count=0, interval=60, start=START)
        fake.blocks["info"][30] |= 0x80
        fake.blocks["main"][22:26] = (100010).to_bytes(4, "big")
        config = Device(fake).read_config()
        first = decode_records(config, encode_sample(5, 50))[0]
        self.assertEqual(first.time, START + timedelta(minutes=10))


class DeviceTest(unittest.TestCase):
    def test_download_uneven_last_packet(self):
        fake = FakeTransport(count=29, interval=60, start=START)
        config, records = Device(fake).download()
        self.assertEqual(len(records), 29)
        self.assertEqual(records[-1].time, START + timedelta(minutes=28))
        self.assertEqual((config.model, config.name, config.channels), ("GSP-6 Pro", "Tu thuoc", "th"))
        self.assertEqual(config.temp_highs, [8.0, None, None])
        self.assertEqual(config.temp_lows, [2.0, None])

    def test_write_frames_layout(self):
        config = Device(FakeTransport(count=5)).read_config()
        frames = build_write_frames(config, {}, START, 420)
        self.assertEqual([len(f) for f in frames], [60, 60, 59, 64, 60, 59, 37])
        self.assertEqual([f[10] for f in frames], [48, 48, 48, 52, 48, 47, 25])
        self.assertEqual([f[7] << 8 | f[8] for f in frames], [0, 48, 96, 152, 204, 253, 316])
        for frame in frames:
            self.assertEqual(frame[3], len(frame))
            self.assertEqual(frame[-1], checksum(frame[:-1]))
        info = frames[0][11:-1]
        self.assertEqual(info[40:47], bytes([26, 12, 2, 1, 8, 0, 0]))  # thứ Ba
        self.assertEqual((info[36], info[47]), (7, 0))

    def test_negative_timezone(self):
        config = Device(FakeTransport(count=1)).read_config()
        info = build_write_frames(config, {}, START, -210)[0][11:-1]
        self.assertEqual((info[36], info[47]), (21, 30))

    def test_configure_backs_up_then_writes(self):
        fake = FakeTransport(count=40, interval=300, start=START)
        changes = {
            "interval": 60, "temp_high": -15.0, "temp_low": -25.0, "hum_high": None,
            "name": "Kho lanh", "start_mode": "now", "buzzer": 10,
        }
        with tempfile.TemporaryDirectory() as directory:
            backup, config = Device(fake).configure(changes, backup_dir=directory)
            saved = json.loads(backup.read_text(encoding="utf-8"))
            self.assertEqual(len(bytes.fromhex(saved["records"])), 160)
            self.assertEqual(len(list(Path(directory).glob("*.csv"))), 1)
        self.assertEqual((config.interval, config.name), (60, "Kho lanh"))
        self.assertEqual((config.temp_high, config.temp_low, config.hum_high), (-15.0, -25.0, None))
        self.assertEqual(config.hum_low, 30.0)  # không đổi thì giữ nguyên
        self.assertEqual(config.record_count, 0)

    def test_bad_change_touches_nothing(self):
        for changes in ({"interval": 15}, {"temp_high": 1.0}, {"oops": 1}, {"temp_low": 200}):
            fake = FakeTransport(count=3)
            with tempfile.TemporaryDirectory() as directory, self.assertRaises(Gsp6Error):
                Device(fake).configure(changes, backup_dir=directory)
            self.assertNotIn(4, [frame[4] for frame in fake.sent], changes)

    def test_refuses_to_write_while_recording(self):
        fake = FakeTransport(count=3)
        fake.blocks["info"][37] = 7
        with self.assertRaises(Gsp6Error):
            Device(fake).configure({"interval": 60})
        self.assertEqual(Device(fake).stop().state_code, 9)

    def test_unknown_model_is_read_only(self):
        fake = FakeTransport(count=3)
        fake.blocks["info"][0:2] = (53258).to_bytes(2, "big")
        with self.assertRaises(Gsp6Error):
            Device(fake).configure({"interval": 60})

    def test_wrong_reply_is_an_error(self):
        class Garbage(FakeTransport):
            def exchange(self, frame, timeout=2.0):
                return bytes(64)

        with self.assertRaises(Gsp6Error):
            Device(Garbage(count=1)).read_config()


def frames_for(changes, fake=None, now=START):
    config = Device(fake or FakeTransport(count=1)).read_config()
    frames = build_write_frames(config, changes, now, 420)
    return [f[11:-1] for f in frames]


class SettingsTest(unittest.TestCase):
    def test_delay_is_stored_in_ten_second_units(self):
        main = frames_for({"delay": 600})[1]
        self.assertEqual(main[16:18], (60).to_bytes(2, "big"))

    def test_delay_only_applies_to_button_start(self):
        main = frames_for({"delay": 600, "start_mode": "now"})[1]
        self.assertEqual(main[16:18], b"\0\0")

    def test_sound_and_screen(self):
        info, _, alarm = frames_for({
            "buzzer": 3, "buzzer_interval": 30, "key_tone": True,
            "display_time": 0, "max_min_days": 7,
        })[:3]
        self.assertEqual((alarm[28], alarm[29], alarm[21], alarm[23] >> 3), (3, 6, 1, 7))
        self.assertEqual(info[38] >> 4, 15)

    def test_shorten_on_alarm_is_a_flag(self):
        self.assertEqual(frames_for({"shorten_on_alarm": True})[2][20], 1)
        self.assertEqual(frames_for({"shorten_on_alarm": True, "interval": 60})[2][20], 0)

    def test_unit_change_converts_limits(self):
        info, main = frames_for({"unit": "F"})[:2]
        self.assertTrue(info[33] & 0x08)
        self.assertEqual(main[36:40], encode_value(46.4) + encode_value(35.6))

    def test_timed_start(self):
        info, main = frames_for({"start_mode": "timed", "start_at": "2026-12-02 06:30"})[:2]
        self.assertEqual(info[32] & 7, 2)
        self.assertEqual(main[0:7], bytes([26, 12, 3, 2, 6, 30, 0]))
        with self.assertRaises(Gsp6Error):
            frames_for({"start_mode": "timed", "start_at": "2026-12-01 07:00"})

    def test_description_is_split_over_two_blocks(self):
        text = "x" * 60
        frames = frames_for({"description": text})
        self.assertEqual(frames[3] + frames[4][:8], text.encode())
        for bad in ("thuốc", "x" * 101):
            with self.assertRaises(Gsp6Error):
                frames_for({"description": bad})

    def test_sensor_and_calibration(self):
        info, main = frames_for({"sensor_type": 2, "cal_temp": -0.5, "cal_hum": 3})[:2]
        self.assertEqual((info[35] & 0x0F, info[33] & 0x02), (1, 0))
        self.assertEqual(main[30:32], encode_value(-0.5))
        self.assertEqual(main[46:48], encode_value(3))

    def test_every_setting_survives_a_write(self):
        changes = {
            "name": "Kho 2", "description": "Lo 15 vaccine", "interval": 600, "start_mode": "button",
            "delay": 1800, "stop_button": False, "circular": True, "shorten_on_alarm": True,
            "unit": "F", "temp_high": 46.0, "temp_low": 36.0, "hum_high": 70.0, "hum_low": 20.0,
            "cal_temp": 0.3, "cal_hum": -2.0, "buzzer": 3, "buzzer_interval": 20, "key_tone": True,
            "display_time": 60, "max_min_days": 3, "sensor_type": 4,
        }
        with tempfile.TemporaryDirectory() as directory:
            _, config = Device(FakeTransport(count=3)).configure(changes, backup_dir=directory)
        actual = config.settings()
        self.assertEqual({k: actual[k] for k in changes}, changes)

    def test_template_from_one_logger_applies_to_another(self):
        template = Device(FakeTransport(count=1)).read_config().settings()
        with tempfile.TemporaryDirectory() as directory:
            Device(FakeTransport(count=1)).configure(template, backup_dir=directory)


class HistoryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.history = History(Path(directory.name) / "h.db")

    def test_redownload_updates_the_same_row(self):
        fake = FakeTransport(count=20, interval=60, start=START)
        config, records = Device(fake).download()
        first = self.history.save(config, records[:10])
        self.history.set_remark(first, "kho A")
        self.assertEqual(self.history.save(config, records), first)
        self.assertEqual(self.history.save(config, records[:5]), first)  # không mất dữ liệu
        [item] = self.history.list()
        self.assertEqual((item["count"], item["remark"]), (20, "kho A"))
        loaded_config, loaded = self.history.load(first)
        self.assertEqual(loaded, records)
        self.assertEqual(loaded_config.blocks, config.blocks)
        self.history.delete(first)
        self.assertEqual(self.history.list(), [])
        with self.assertRaises(Gsp6Error):
            self.history.load(first)


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.config, self.records = Device(FakeTransport(count=500, interval=300, start=START)).download()

    def test_alarm_summary(self):
        result = analyze(self.config, self.records)
        high = result["alarms"][0]
        self.assertEqual((high["label"], high["events"] >= 1), ("Nhiệt độ cao", True))
        over = sum(r.value1 > 8 for r in self.records)
        self.assertEqual(high["seconds"], over * 300)

    def test_mkt(self):
        self.assertEqual(mean_kinetic_temperature([5.0, 5.0]), 5.0)
        self.assertEqual(mean_kinetic_temperature([41.0], "°F"), 41.0)
        self.assertGreater(mean_kinetic_temperature([2.0, 8.0]), 5.0)  # nghiêng về phía nóng

    def test_text_formats(self):
        self.assertEqual(len(render("txt", self.config, self.records).decode("utf-8-sig").splitlines()), 501)
        archive = zipfile.ZipFile(io.BytesIO(render("xlsx", self.config, self.records)))
        self.assertIsNone(archive.testzip())
        from xml.dom.minidom import parseString
        for name in archive.namelist():
            parseString(archive.read(name))
        sheet = archive.read("xl/worksheets/sheet1.xml").decode()
        self.assertEqual(sheet.count("<row>"), len(table(self.config, self.records)[1]) + 1)

    @unittest.skipUnless(importlib.util.find_spec("reportlab"), "chưa có reportlab")
    def test_pdf(self):
        body = render("pdf", self.config, self.records)
        self.assertTrue(body.startswith(b"%PDF"))
        self.assertTrue(render("pdf", self.config, []).startswith(b"%PDF"))


class DoctorTest(unittest.TestCase):
    def test_udev_help_detects_outdated_rules(self):
        new = doctor.SOURCE_RULES.read_text(encoding="utf-8")
        old = "".join(line for line in new.splitlines(True) if "246c" not in line)
        cases = [  # (luật ở /etc, luật ở /usr/lib, lời khuyên)
            (None, None, "sudo cp"),
            (None, old, "sudo cp"),
            (None, new, "đã được cài"),
            (old, None, "sudo cp"),
            (old, new, "sudo rm"),
            (new, old, "đã được cài"),
        ]
        for local, installed, expected in cases:
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as directory:
                paths = [Path(directory) / "etc", Path(directory) / "lib"]
                for path, text in zip(paths, (local, installed)):
                    if text is not None:
                        path.write_text(text, encoding="utf-8")
                with mock.patch.object(doctor, "LOCAL_RULES", paths[0]), \
                        mock.patch.object(doctor, "INSTALLED_RULES", paths[1]):
                    self.assertIn(expected, doctor.udev_help())


class WebTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        fake = FakeTransport(count=30)
        self.app = App(lambda: Device(fake), History(Path(directory.name) / "h.db"))
        self.server = make_server(self.app, 0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def request(self, method, path, headers=None, body=None):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response.status, data

    def post(self, path, body=None):
        status, data = self.request(
            "POST", f"/api/{path}", {"X-Token": self.app.token}, json.dumps(body or {}))
        return status, json.loads(data)

    def test_token_and_host_are_required(self):
        self.assertEqual(self.request("POST", "/api/info")[0], 403)
        headers = {"X-Token": self.app.token, "Host": "evil.example"}
        self.assertEqual(self.request("POST", "/api/info", headers)[0], 403)

    def test_download_then_export(self):
        status, data = self.post("download")
        self.assertEqual((status, len(data["records"])), (200, 30))
        status, body = self.request("GET", f"/export/csv?id={data['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(len(body.decode("utf-8-sig").splitlines()), 31)

        times = [data["records"][i][0][:16] for i in (5, 14)]
        query = "from={}&to={}".format(*(t.replace(" ", "%20") for t in times))
        body = self.request("GET", f"/export/csv?{query}")[1]
        self.assertEqual(len(body.decode("utf-8-sig").splitlines()), 11)
        filtered = self.post("analyze", {"id": data["id"], "from": times[0], "to": times[1]})[1]
        self.assertEqual(filtered["count"], 10)
        self.assertEqual(self.post("progress")[1], {"done": 30, "total": 30})

    def test_history_survives_configure(self):
        item = self.post("download")[1]["id"]
        self.assertEqual(len(self.post("history")[1]["items"]), 1)
        self.post("history", {"action": "remark", "id": item, "remark": "abc"})
        self.assertEqual(self.post("history", {"action": "load", "id": item})[1]["id"], item)
        self.assertEqual(self.post("history")[1]["items"][0]["remark"], "abc")
        template = self.request("GET", "/export/template.json")
        self.assertEqual(template[0], 200)
        self.assertNotIn("cal_temp", json.loads(template[1]))
        self.assertEqual(self.post("history", {"action": "delete", "id": item})[1]["items"], [])
        self.assertEqual(self.request("GET", f"/export/csv?id={item}")[0], 400)

    def test_export_excel_then_reset(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = FakeTransport(count=30)
            fake.blocks["info"][37] = 7  # đang ghi: phải tự dừng trước khi xoá
            folder = Path(directory) / "out"
            app = App(lambda: Device(fake), History(Path(directory) / "h.db"),
                      save_dir=lambda: folder)
            result = app.api_export_reset({})
            saved = Path(result["file"])
            self.assertEqual((saved.parent, saved.suffix, result["count"]), (folder, ".xlsx", 30))
            with zipfile.ZipFile(saved) as book:
                self.assertIn("xl/worksheets/sheet1.xml", book.namelist())
            config = Device(fake).read_config()
            self.assertEqual((config.record_count, config.start_mode), (0, "now"))
            self.assertEqual(len(app.history.list()), 1)

    def start_app(self, count, state=9):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        fake = FakeTransport(count=count)
        fake.blocks["info"][37] = state
        folder = Path(directory.name) / "out"
        app = App(lambda: Device(fake), History(Path(directory.name) / "h.db"),
                  save_dir=lambda: folder)
        return app, fake, folder

    def test_start_saves_excel_when_samples_remain(self):
        app, fake, folder = self.start_app(count=30)
        result = app.api_start({})
        self.assertEqual([str(p) for p in folder.iterdir()], [result["file"]])
        self.assertEqual((result["count"], len(app.history.list())), (30, 1))
        config = Device(fake).read_config()
        self.assertEqual((config.record_count, config.start_mode, config.state_code), (0, "now", 7))

    def test_start_on_empty_device_writes_no_excel(self):
        app, fake, folder = self.start_app(count=0, state=4)
        self.assertIsNone(app.api_start({})["file"])
        self.assertFalse(folder.exists())
        self.assertEqual(Device(fake).read_config().start_mode, "now")

    def test_start_refuses_busy_device(self):
        for state in (5, 6, 7, 8):
            app, fake, folder = self.start_app(count=30, state=state)
            with self.subTest(state=state), self.assertRaises(Gsp6Error):
                app.api_start({})
            self.assertFalse({4, 0xC0} & {frame[4] for frame in fake.sent})
            self.assertFalse(folder.exists())

    def test_cli_sync_time_records_now(self):
        fake = FakeTransport(count=3)
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(cli, "open_device", lambda path: Device(fake)), \
                mock.patch.object(cli, "History", lambda path: History(Path(directory) / "h.db")), \
                mock.patch("gsp6pro.device.default_backup_dir", lambda: Path(directory)), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["sync-time", "-y"]), 0)
        self.assertEqual(Device(fake).read_config().start_mode, "now")

    def test_export_reset_keeps_data_if_file_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = FakeTransport(count=30)
            blocked = Path(directory) / "file"
            blocked.write_text("")
            app = App(lambda: Device(fake), History(Path(directory) / "h.db"),
                      save_dir=lambda: blocked / "sub")
            with self.assertRaises(Gsp6Error):
                app.api_export_reset({})
            self.assertEqual(Device(fake).read_config().record_count, 30)

    def test_export_errors(self):
        self.assertEqual(self.request("GET", "/export/csv")[0], 400)
        self.assertEqual(self.request("GET", "/export/exe")[0], 400)


if __name__ == "__main__":
    unittest.main()
