"""Thanh % dùng chung: MỌI tác vụ lâu đều chạy qua `Tracker`.

- Tác vụ tự đo được: gọi `update(phần_đã_xong 0..1, mô_tả)`. Lúc đứng lâu ở một bước, thanh
  nhích thêm tối đa `_CREEP` để thấy vẫn đang chạy.
- Windows không báo tiến độ (`estimated=True`): % ước lượng theo thời gian của lần chạy trước,
  chữ hiện "khoảng N%", chỉ lên 100% khi xong thật.
"""

import json
import math
import os
import time

_CACHE = os.path.join(os.environ.get("LOCALAPPDATA") or ".", "Phu_Don_Rac", "task_seconds.json")
_CREEP = 0.10
# số giây dự kiến cho lần chạy đầu
_DEFAULT_SECONDS = {
    "Ngủ đông": 5, "Bộ nhớ ảo": 5, "Tắt WSL": 15, "Gập máy": 3, "Mạng khi ngủ": 3,
    "Chuột đánh thức": 8, "Báo cáo giấc ngủ": 20, "Xoá bộ nhớ chờ": 3, "Đóng ứng dụng": 3,
    "Tạo điểm khôi phục": 60, "Khởi động lại Explorer": 4, "Phân tích WSL": 30,
    "Đọc trạng thái Windows 11": 8,
}


def _estimate(elapsed, expected):
    """Lên đều tới 90% trong `expected` giây, sau đó chậm dần, không quá 99%."""
    x = elapsed / max(expected, 1)
    return 0.9 * x if x < 1 else 0.9 + 0.09 * (1 - math.exp(1 - x))


def _load():
    try:
        with open(_CACHE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(label, seconds):
    data = _load()
    data[label] = round(seconds, 1)
    try:
        os.makedirs(os.path.dirname(_CACHE), exist_ok=True)
        with open(_CACHE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except OSError:
        pass


class Tracker:
    """Chỉ gọi từ luồng giao diện."""

    def __init__(self, root, bar, status):
        self.root, self.bar, self.status = root, bar, status
        self.token = 0
        self.active = False

    def start(self, label, estimated=False) -> int:
        """Trả về mã của tác vụ để đưa lại cho `finish`."""
        self.token += 1
        self.active = True
        self.label, self.text = label, ""
        self.expected = _load().get(label, _DEFAULT_SECONDS.get(label, 10)) if estimated else None
        self.started = self.changed = time.time()
        self.real = self.shown = 0.0
        self._render()
        self.root.after(500, self._tick, self.token)
        return self.token

    def update(self, fraction, text=None):
        if not self.active:
            return
        fraction = max(0.0, min(fraction, 1.0))
        if fraction > self.real:
            self.real, self.changed = fraction, time.time()
        if text:
            self.text = text
        self.shown = max(self.shown, self.real)
        self._render()

    def finish(self, token, ok=True, message=None):
        if token != self.token or not self.active:      # đã có tác vụ khác chiếm thanh
            return
        self.active = False
        if ok and self.expected is not None:
            _save(self.label, time.time() - self.started)
        self.bar.configure(value=1.0 if ok else 0)
        self.status.configure(text=message or f"{self.label}: {'xong' if ok else 'lỗi'}.")

    def _tick(self, token):
        if token != self.token or not self.active:
            return
        now = time.time()
        if self.expected is not None:
            self.shown = max(self.shown, _estimate(now - self.started, self.expected))
        elif now - self.changed > 2:
            creep = self.real + _CREEP * (1 - math.exp(-(now - self.changed - 2) / 60))
            self.shown = max(self.shown, min(creep, 0.99))
        self._render()
        self.root.after(500, self._tick, token)

    def _render(self):
        self.bar.configure(value=self.shown)
        seconds = int(time.time() - self.started)
        head = f"{self.label}: {self.text}" if self.text else f"{self.label}…"
        approx = "khoảng " if self.expected is not None else ""
        tail = f"  ·  {seconds} giây" if seconds else ""
        self.status.configure(text=f"{head} ({approx}{int(self.shown * 100)}%){tail}")
