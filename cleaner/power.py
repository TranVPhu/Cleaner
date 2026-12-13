"""Gập máy & chế độ ngủ: đọc / đổi thiết lập bằng powercfg.

Các hàm `set_*` / `sleep_study` cần quyền Admin và ném RuntimeError khi thất bại.
"""

import os
import re

from .system import _run

# Networking connectivity in Standby: 0 = tắt, 1 = bật, 2 = Windows tự quản lý
_NET_GUID = "f15576e8-98b7-4186-b944-eafa664402d9"
LID_ACTIONS = {0: "Không làm gì", 1: "Ngủ (Sleep)", 2: "Ngủ đông (Hibernate)", 3: "Tắt máy"}


def _query(sub, setting):
    """(giá trị khi cắm sạc, khi dùng pin) của một thiết lập trong power plan hiện tại."""
    out = _run(["powercfg.exe", "/qh", "SCHEME_CURRENT", sub, setting])
    values = [int(v, 16) for v in re.findall(r":\s*0x([0-9a-fA-F]{8})", out)]
    if len(values) < 2:
        raise RuntimeError("Không đọc được thiết lập nguồn.")
    return values[-2], values[-1]


def _set(sub, setting, ac, dc):
    _run(["powercfg.exe", "/setacvalueindex", "SCHEME_CURRENT", sub, setting, str(ac)])
    _run(["powercfg.exe", "/setdcvalueindex", "SCHEME_CURRENT", sub, setting, str(dc)])
    _run(["powercfg.exe", "/setactive", "SCHEME_CURRENT"])


def _mice(query):
    out = _run(["powercfg.exe", "/devicequery", query])
    return [line.strip() for line in out.splitlines() if "mouse" in line.lower()]


def info() -> dict:
    """Mục nào không đọc được thì là None."""
    result = {"lid": None, "network": None, "mouse_wake": None}
    for key, read in (("lid", lambda: _query("SUB_BUTTONS", "LIDACTION")),
                      ("network", lambda: _query("SUB_NONE", _NET_GUID)),
                      ("mouse_wake", lambda: _mice("wake_armed"))):
        try:
            result[key] = read()
        except RuntimeError:
            pass
    return result


def set_lid_action(action: int) -> str:
    _set("SUB_BUTTONS", "LIDACTION", action, action)
    return f"Gập máy (cả khi cắm sạc và dùng pin): {LID_ACTIONS[action]}."


def set_standby_network(enabled: bool) -> str:
    _set("SUB_NONE", _NET_GUID, *((1, 2) if enabled else (0, 0)))
    if enabled:
        return "Đã khôi phục kết nối mạng khi ngủ về mặc định."
    return "Đã ngắt mạng khi ngủ. Máy sẽ ít bị đánh thức hơn khi gập."


def set_mouse_wake(enabled: bool) -> str:
    devices = _mice("wake_programmable" if enabled else "wake_armed")
    if not devices:
        return "Không có chuột nào cần đổi."
    for name in devices:
        _run(["powercfg.exe", "/deviceenablewake" if enabled else "/devicedisablewake", name])
    what = "được phép" if enabled else "không còn được phép"
    return f"Chuột {what} đánh thức máy:\n  " + "\n  ".join(devices)


def sleep_study() -> str:
    """Báo cáo của Windows: máy đã ngủ lúc nào, tốn pin bao nhiêu, thứ gì giữ máy thức."""
    folder = os.path.join(os.environ.get("LOCALAPPDATA", "."), "Phu_Don_Rac")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "sleepstudy.html")
    _run(["powercfg.exe", "/sleepstudy", "/output", path], timeout=300)
    os.startfile(path)
    return f"Đã tạo và mở báo cáo:\n{path}"
