"""Cửa sổ ứng dụng (GTK + WebKit) bọc giao diện trong index.html."""

import threading
from urllib.parse import urlsplit

from . import Gsp6Error
from .web import make_server

APP_ID = "io.github.gsp6pro"
MISSING = (
    "Máy tính thiếu thư viện giao diện. Cài bằng lệnh:\n"
    "  sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1\n"
    "Hoặc dùng giao diện trên trình duyệt: gsp6 web"
)


def load_gtk():
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        try:
            gi.require_version("WebKit2", "4.1")
        except ValueError:
            gi.require_version("WebKit2", "4.0")
        from gi.repository import Gio, GLib, Gtk, WebKit2
    except (ImportError, ValueError):
        raise Gsp6Error(MISSING) from None
    return Gio, GLib, Gtk, WebKit2


def run(app, demo=False):
    Gio, GLib, Gtk, WebKit2 = load_gtk()
    GLib.set_prgname("gsp6pro")  # để khớp file .desktop (icon trên thanh tác vụ)
    server = make_server(app, 0)  # cổng ngẫu nhiên
    url = f"http://localhost:{server.server_address[1]}/"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    title = "GSP-6 Pro" + (" (demo)" if demo else "")

    def show_error(window, message):
        dialog = Gtk.MessageDialog(
            transient_for=window, modal=True, message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.CLOSE, text=message,
        )
        dialog.run()
        dialog.destroy()

    def save_file(window, kind, query):
        try:
            name, _, body = app.export(kind, query)
        except Gsp6Error as error:
            return show_error(window, str(error))
        dialog = Gtk.FileChooserNative.new(
            "Lưu file", window, Gtk.FileChooserAction.SAVE, "Lưu", "Huỷ"
        )
        dialog.set_do_overwrite_confirmation(True)
        dialog.set_current_name(name)
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            try:
                with open(dialog.get_filename(), "wb") as file:
                    file.write(body)
            except OSError as error:
                show_error(window, f"Không lưu được: {error.strerror}")
        dialog.destroy()

    def on_policy(view, decision, kind):
        if kind != WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            return False
        target = urlsplit(decision.get_navigation_action().get_request().get_uri())
        if target[:2] != urlsplit(url)[:2]:  # không cho cửa sổ đi ra ngoài
            decision.ignore()
            return True
        if target.path.startswith("/export/"):
            decision.ignore()
            save_file(view.get_toplevel(), target.path[8:], target.query)
            return True
        return False

    def on_activate(application):
        if application.get_windows():
            application.get_windows()[0].present()
            return
        window = Gtk.ApplicationWindow(application=application, title=title)
        window.set_default_size(1240, 800)
        window.set_icon_name("gsp6pro")
        view = WebKit2.WebView()
        view.connect("decide-policy", on_policy)
        view.load_uri(url)
        window.add(view)
        window.show_all()

    application = Gtk.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE)
    application.connect("activate", on_activate)
    try:
        application.run([])
    finally:
        server.shutdown()
        server.server_close()
