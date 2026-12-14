"""Kiểm tra vì sao máy tính chưa thấy thiết bị."""

import os
import platform
from pathlib import Path

from .transport import VENDOR_IDS, list_hidraw

RULES_NAME = "60-gsp6pro.rules"
INSTALLED_RULES = Path("/usr/lib/udev/rules.d") / RULES_NAME  # do gói .deb cài
LOCAL_RULES = Path("/etc/udev/rules.d") / RULES_NAME  # chép tay; che file cùng tên ở /usr/lib
SOURCE_RULES = Path(__file__).resolve().parent.parent / RULES_NAME


def is_wsl() -> bool:
    return "microsoft" in platform.release().lower()


def _covers_all_vendors(rules: Path) -> bool:
    try:
        text = rules.read_text(encoding="utf-8").lower()
    except OSError:
        return False
    return all(f'"{vid:04x}"' in text for vid in VENDOR_IDS)


def udev_help() -> str:
    active = LOCAL_RULES if LOCAL_RULES.exists() else INSTALLED_RULES
    if _covers_all_vendors(active):
        return (
            "Luật udev đã được cài. Rút máy ra cắm lại, hoặc chạy:\n"
            "  sudo udevadm control --reload && sudo udevadm trigger"
        )
    if active == LOCAL_RULES and _covers_all_vendors(INSTALLED_RULES):
        return (
            "Luật udev cũ chép tay đang che luật mới của app. Xoá luật cũ:\n"
            f"  sudo rm {LOCAL_RULES}\n"
            "  sudo udevadm control --reload && sudo udevadm trigger\n"
            "Sau đó rút máy ra cắm lại."
        )
    return (
        "Cấp quyền cho user thường (chạy một lần):\n"
        f"  sudo cp {SOURCE_RULES} /etc/udev/rules.d/\n"
        "  sudo udevadm control --reload && sudo udevadm trigger\n"
        "Sau đó rút máy ra cắm lại."
    )


def report() -> str:
    lines = []
    devices = list_hidraw()
    if devices:
        for path, vid, pid, name in devices:
            access = "đọc/ghi được" if os.access(path, os.R_OK | os.W_OK) else "THIẾU QUYỀN"
            lines.append(f"Thấy {path}  {vid:04x}:{pid:04x}  {name}  [{access}]")
        if any(not os.access(p, os.R_OK | os.W_OK) for p, *_ in devices):
            lines += ["", udev_help()]
        return "\n".join(lines)

    lines.append("Chưa thấy thiết bị Elitech (USB VID 04d8, 0416 hoặc 246c).")
    others = list_hidraw(vendor_ids=None)
    if others:
        lines.append("Các thiết bị HID khác đang có:")
        lines += [f"  {p}  {v:04x}:{d:04x}  {n}" for p, v, d, n in others]
    if is_wsl():
        lines += [
            "",
            "Bạn đang chạy WSL2 nên cần chuyển USB từ Windows sang:",
            "  1. PowerShell (Admin), cài một lần:   winget install usbipd",
            "  2. Cắm máy, đợi màn hình máy hiện biểu tượng USB, rồi:   usbipd list",
            "  3. PowerShell (Admin), một lần cho mỗi cổng:   usbipd bind --busid <BUSID>",
            "  4. PowerShell, mỗi lần cắm lại:   usbipd attach --wsl --busid <BUSID>",
            "  5. Trong WSL:   sudo modprobe vhci-hcd usbhid hid-generic",
        ]
    else:
        lines += ["", "Kiểm tra cáp (phải là cáp truyền dữ liệu) và xem lsusb."]
    return "\n".join(lines)
