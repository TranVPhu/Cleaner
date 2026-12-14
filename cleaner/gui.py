"""Giao diện Tkinter."""

import ctypes
import os
import queue
import shutil
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import __version__, engine, memory, optimizer, power, system, wsl_clean
from .categories import CATEGORIES
from .disk_gui import DiskPanel
from .progress import Tracker

ACCENT = "#1f6feb"
# màu trạng thái: đã tối ưu / chưa tối ưu / không áp dụng
STATUS_COLORS = {"Good": "#1a7f37", "Warn": "#c2410c", "Na": "#888888"}


def _two_columns(parent):
    """Hai cột rộng bằng nhau."""
    frame = ttk.Frame(parent)
    frame.columnconfigure((0, 1), weight=1, uniform="col")
    left, right = ttk.Frame(frame), ttk.Frame(frame)
    left.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
    right.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
    return frame, left, right


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"Phu_Don_Rac {__version__} - Dọn dẹp ổ đĩa")
        self.geometry("1040x700")
        self.minsize(860, 560)
        base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        try:
            self.iconbitmap(os.path.join(base, "icon.ico"))
        except tk.TclError:
            pass

        self.admin = engine.is_admin()
        self.vars = {}            # id -> BooleanVar
        self.results = {}         # id -> ScanResult (lần quét gần nhất)
        self.queue = queue.Queue()
        self.busy = False

        self._style()
        self._build()
        self._fit_window()
        self.after(100, self._poll)

    def _fit_window(self):
        """Kích thước vừa phải, luôn nằm gọn trong màn hình (các trang dài thì cuộn)."""
        self.update_idletasks()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        width = min(max(1040, self.winfo_reqwidth()), sw - 40)
        height = min(max(700, self.winfo_reqheight()), sh - 120)   # chừa thanh tiêu đề + taskbar
        self.geometry(f"{width}x{height}+{max((sw - width) // 2, 0)}+{max((sh - 120 - height) // 2, 0)}")

    def report_callback_exception(self, exc, val, tb):
        """Lỗi trong callback Tk: ghi log và báo, thay vì in ra console vô hình."""
        import traceback
        text = "".join(traceback.format_exception(exc, val, tb))
        try:
            with open(ERROR_LOG, "a", encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError:
            pass
        messagebox.showerror("Phu_Don_Rac - lỗi", text[-1500:])

    # ------------------------------------------------------------ giao diện
    def _style(self):
        style = ttk.Style(self)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Title.TLabel", font=("Segoe UI Semibold", 15), foreground=ACCENT)
        style.configure("Big.TLabel", font=("Segoe UI Semibold", 22), foreground=ACCENT)
        style.configure("Muted.TLabel", foreground="#666")
        style.configure("Value.TLabel", font=("Segoe UI Semibold", 11))
        style.configure("Treeview", rowheight=26)
        style.configure("TLabelframe.Label", font=("Segoe UI Semibold", 10), foreground=ACCENT)
        for name, color in STATUS_COLORS.items():
            style.configure(f"{name}.Opt.TCheckbutton", foreground=color)
            style.map(f"{name}.Opt.TCheckbutton", foreground=[("disabled", color)])
        style.configure("Accent.TButton", font=("Segoe UI Semibold", 10), padding=(16, 6))

    def _build(self):
        # Thanh trên cùng
        top = ttk.Frame(self, padding=(14, 10))
        top.pack(fill="x")
        ttk.Label(top, text="Phu_Don_Rac", style="Title.TLabel").pack(side="left")
        ttk.Label(top, text="  Dọn file tạm, cache và thùng rác",
                  style="Muted.TLabel").pack(side="left")
        ttk.Button(top, text="ⓘ Thông tin", command=self._about).pack(side="right", padx=(8, 0))
        if self.admin:
            ttk.Label(top, text="✔ Đang chạy với quyền Administrator",
                      foreground="#1a7f37").pack(side="right")
        else:
            ttk.Button(top, text="Chạy với quyền Admin",
                       command=self._relaunch_as_admin).pack(side="right")
            ttk.Label(top, text="Không có quyền Admin - một số mục bị bỏ qua  ",
                      style="Muted.TLabel").pack(side="right")

        ttk.Separator(self).pack(fill="x")

        # Thanh trạng thái (pack trước để luôn có chỗ ở đáy cửa sổ)
        bottom = ttk.Frame(self, padding=(10, 4, 10, 8))
        bottom.pack(side="bottom", fill="x")
        self.progress = ttk.Progressbar(bottom, mode="determinate", maximum=1.0)
        self.progress.pack(fill="x")
        self.status = ttk.Label(bottom, text="Sẵn sàng.", style="Muted.TLabel")
        self.status.pack(anchor="w", pady=(4, 0))
        self.tracker = Tracker(self, self.progress, self.status)     # thanh % của mọi tác vụ

        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True, padx=8, pady=(8, 0))
        body = ttk.Frame(notebook, padding=10)
        notebook.add(body, text="  Dọn dẹp  ")
        system_tab = ttk.Frame(notebook, padding=10)
        notebook.add(system_tab, text="  Tối ưu hệ thống  ")
        self.system_panel = SystemPanel(system_tab, self)
        self.system_panel.pack(fill="both", expand=True)
        memory_tab = ttk.Frame(notebook, padding=10)
        notebook.add(memory_tab, text="  RAM & Khởi động  ")
        self.memory_panel = MemoryPanel(memory_tab, self)
        self.memory_panel.pack(fill="both", expand=True)
        self.optimizer_panel = OptimizerPanel(self.system_panel.scroll.inner, self,
                                              head=self.system_panel.head)
        self.optimizer_panel.pack(fill="x", padx=(0, 10))
        wsl_tab = ttk.Frame(notebook, padding=10)
        notebook.add(wsl_tab, text="  WSL & Docker  ")
        self.wsl_panel = WslPanel(wsl_tab, self)
        self.wsl_panel.pack(fill="both", expand=True)
        disk_tab = ttk.Frame(notebook, padding=10)
        notebook.add(disk_tab, text="  Phân tích ổ đĩa  ")
        self.disk_panel = DiskPanel(disk_tab, self)
        self.disk_panel.pack(fill="both", expand=True)
        notebook.bind("<<NotebookTabChanged>>", lambda e: (
            (self.system_panel.refresh(), self.optimizer_panel.refresh(show=True))
            if notebook.index("current") == 1 else
            self.memory_panel.refresh() if notebook.index("current") == 2 else None))

        # Cột trái: danh sách hạng mục (cuộn được)
        left_outer = ttk.Frame(body)
        left_outer.pack(side="left", fill="y", padx=(0, 10))
        scroll = _Scrollable(left_outer)
        scroll.pack(fill="both", expand=True)
        left = scroll.inner
        groups = {}
        for cat in CATEGORIES:
            if cat.group not in groups:
                groups[cat.group] = ttk.LabelFrame(left, text=cat.group, padding=(8, 4))
                groups[cat.group].pack(fill="x", pady=(0, 6), padx=(0, 4))
            var = tk.BooleanVar(value=cat.default and (self.admin or not cat.admin))
            label = cat.name + ("  (Admin)" if cat.admin and not self.admin else "")
            cb = ttk.Checkbutton(groups[cat.group], text=label, variable=var)
            cb.pack(anchor="w")
            self.vars[cat.id] = var

        sel = ttk.Frame(left_outer)
        sel.pack(fill="x", pady=(6, 0))
        ttk.Button(sel, text="Chọn tất cả", command=lambda: self._select(True)).pack(side="left")
        ttk.Button(sel, text="Bỏ chọn", command=lambda: self._select(False)).pack(side="left", padx=4)
        ttk.Button(sel, text="Mặc định", command=self._select_default).pack(side="left")

        # Cột phải: kết quả
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)

        summary = ttk.Frame(right)
        summary.pack(fill="x", pady=(0, 8))
        self.total_label = ttk.Label(summary, text="—", style="Big.TLabel")
        self.total_label.pack(side="left")
        self.summary_label = ttk.Label(summary, text="Bấm \"Phân tích\" để quét rác.",
                                       style="Muted.TLabel")
        self.summary_label.pack(side="left", padx=12, pady=(8, 0))

        cols = ("name", "files", "size", "status")
        tree_frame = ttk.Frame(right)
        tree_frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tree_frame, columns=cols, show="headings")
        for col, text, width, anchor in (
            ("name", "Hạng mục", 260, "w"), ("files", "Số file", 90, "e"),
            ("size", "Dung lượng", 110, "e"), ("status", "Trạng thái", 220, "w"),
        ):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor=anchor, stretch=(col in ("name", "status")))
        sb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", self._open_folder)

        buttons = ttk.Frame(right)
        buttons.pack(fill="x", pady=(10, 0))
        self.clean_btn = ttk.Button(buttons, text="Dọn dẹp", style="Accent.TButton",
                                    command=self._start_clean)
        self.clean_btn.pack(side="right")
        self.scan_btn = ttk.Button(buttons, text="Phân tích", style="Accent.TButton",
                                   command=self._start_scan)
        self.scan_btn.pack(side="right", padx=8)
        ttk.Label(buttons, text="Nhấp đúp một dòng để mở thư mục",
                  style="Muted.TLabel").pack(side="left")

    def _about(self):
        messagebox.showinfo("Thông tin", f"Phu_Don_Rac {__version__}\n\n"
                                         "Author: Tran Van Phu\n"
                                         "Release date: 05/10/2026")

    def _select(self, value):
        for var in self.vars.values():
            var.set(value)

    def _select_default(self):
        for cat in CATEGORIES:
            self.vars[cat.id].set(cat.default and (self.admin or not cat.admin))

    def _selected(self):
        return [c for c in CATEGORIES if self.vars[c.id].get()]

    def _set_busy(self, busy):
        self.busy = busy
        state = "disabled" if busy else "normal"
        self.scan_btn.configure(state=state)
        self.clean_btn.configure(state=state)
        self.system_panel.set_busy(busy)
        self.memory_panel.set_busy(busy)
        self.optimizer_panel.set_busy(busy)
        self.wsl_panel.set_busy(busy)
        self.disk_panel.set_busy(busy)

    def run_task(self, label, func, *args, steps=False):
        """Chạy `func(*args)` ở luồng phụ; kết quả (chuỗi) hiện bằng hộp thoại.
        steps=True: `func` nhận thêm `progress(đã_xong, tổng, mô_tả)` và báo % thật.
        steps=False: chỉ dùng khi Windows không báo tiến độ - % được ước lượng theo thời gian."""
        if self.busy:
            return
        self._set_busy(True)
        token = self.tracker.start(label, estimated=not steps)
        drive = system.SYSTEM_DRIVE + "\\"
        free_before = shutil.disk_usage(drive).free

        def report(done, total, text=""):
            self.queue.put(("progress", done / total if total else 1.0, text))

        def work():
            try:
                ok, msg = True, func(*args, progress=report) if steps else func(*args)
            except Exception as e:      # báo mọi lỗi lên giao diện
                ok, msg = False, str(e)
            freed = shutil.disk_usage(drive).free - free_before
            self.queue.put(("task_done", token, ok, label, msg, freed))

        threading.Thread(target=work, daemon=True).start()

    def _on_task_done(self, token, ok, label, msg, freed):
        self.tracker.finish(token, ok)          # 100% khi xong
        self._set_busy(False)
        self.system_panel.refresh()
        self.memory_panel.refresh()
        self.optimizer_panel.refresh()
        self.wsl_panel.refresh()
        self.disk_panel.refresh()
        if ok:
            if freed > 50 * 2**20:
                msg += f"\n\nỔ {system.SYSTEM_DRIVE} vừa trống thêm {engine.format_size(freed)}."
            messagebox.showinfo(label, msg)
        else:
            messagebox.showerror(label, msg[-2000:])

    def _open_folder(self, _event):
        item = self.tree.focus()
        res = self.results.get(item)
        if res and res.roots:
            os.startfile(res.roots[0])

    def _upsert_row(self, cat_id, name, files, size, status):
        values = (name, files, size, status)
        if self.tree.exists(cat_id):
            self.tree.item(cat_id, values=values)
        else:
            self.tree.insert("", "end", iid=cat_id, values=values)

    # ------------------------------------------------------------ hành động
    def _start_scan(self):
        cats = self._selected()
        if not cats:
            messagebox.showinfo("Phu_Don_Rac", "Hãy chọn ít nhất một hạng mục.")
            return
        self.tree.delete(*self.tree.get_children())
        self.results.clear()
        self.total_label.configure(text="…")
        self._set_busy(True)
        self.clean_token = self.tracker.start("Phân tích")
        threading.Thread(target=self._scan_worker, args=(cats,), daemon=True).start()

    def _scan_worker(self, cats):
        for i, cat in enumerate(cats):
            self.queue.put(("progress", i / len(cats), cat.name))
            self.queue.put(("scanned", engine.scan(cat)))
        self.queue.put(("scan_done", None))

    def _start_clean(self):
        cats = self._selected()
        if not cats:
            messagebox.showinfo("Phu_Don_Rac", "Hãy chọn ít nhất một hạng mục.")
            return

        running = engine.running_processes()
        open_apps = sorted({p for c in cats for p in c.processes if p.lower() in running})
        msg = "Xoá vĩnh viễn các file rác trong những hạng mục đã chọn?"
        known = [self.results[c.id] for c in cats if c.id in self.results]
        if known:
            msg += f"\n\nƯớc tính giải phóng: {engine.format_size(sum(r.size for r in known))}"
        if open_apps:
            msg += ("\n\nCác ứng dụng sau đang chạy, nên đóng lại để dọn được nhiều hơn:\n  "
                    + ", ".join(open_apps))
        if not messagebox.askyesno("Xác nhận dọn dẹp", msg, icon="warning"):
            return

        self._set_busy(True)
        self.clean_token = self.tracker.start("Dọn dẹp")
        threading.Thread(target=self._clean_worker, args=(cats,), daemon=True).start()

    def _clean_worker(self, cats):
        total = engine.CleanResult()
        n = len(cats)
        for i, cat in enumerate(cats):
            self.queue.put(("progress", i / n, cat.name))
            res = engine.scan(cat)      # quét lại để có danh sách mới nhất
            out = engine.clean(
                res, lambda p, i=i: self.queue.put(("progress", (i + p) / n, None)))
            total.freed += out.freed
            total.deleted += out.deleted
            total.failed += out.failed
            self.queue.put(("cleaned", (res, out)))
        self.queue.put(("clean_done", total))

    # ------------------------------------------------------------ nhận kết quả từ luồng phụ
    def _poll(self):
        try:
            while True:
                kind, *data = self.queue.get_nowait()
                getattr(self, "_on_" + kind)(*data)
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _on_progress(self, value, text):
        self.tracker.update(value, text)

    def _on_disk(self, kind, payload, done):
        self.disk_panel.on_message(kind, payload, done)

    def _on_wsl_scan(self, result):
        self.wsl_panel.show_scan(result)

    def _on_optimizer_status(self, info, token):
        self.optimizer_panel.show_status(info)
        if token:
            self.tracker.finish(token, info is not None, "Sẵn sàng.")

    def _on_scanned(self, res):
        self.results[res.category.id] = res
        cat = res.category
        if cat.admin and not self.admin:
            status = "Cần quyền Admin" if not res.count else "Một phần (cần Admin)"
        elif cat.kind == "files" and not res.roots:
            status = "Không tìm thấy"
        else:
            status = "Đã phân tích"
        self._upsert_row(cat.id, cat.name, f"{res.count:,}", engine.format_size(res.size), status)
        total = sum(r.size for r in self.results.values())
        self.total_label.configure(text=engine.format_size(total))

    def _on_scan_done(self, _):
        total = sum(r.size for r in self.results.values())
        count = sum(r.count for r in self.results.values())
        self.total_label.configure(text=engine.format_size(total))
        self.summary_label.configure(text=f"có thể giải phóng ({count:,} file)")
        self.tracker.finish(self.clean_token, True, "Phân tích hoàn tất.")
        self._set_busy(False)

    def _on_cleaned(self, payload):
        res, out = payload
        cat = res.category
        status = "Đã dọn" + (f" - bỏ qua {out.failed:,} file đang dùng" if out.failed else "")
        self._upsert_row(cat.id, cat.name, f"{out.deleted:,}", engine.format_size(out.freed), status)
        self.results.pop(cat.id, None)

    def _on_clean_done(self, total):
        self.total_label.configure(text=engine.format_size(total.freed))
        self.summary_label.configure(text=f"đã giải phóng ({total.deleted:,} file)")
        self.tracker.finish(self.clean_token, True, "Dọn dẹp hoàn tất."
                            + (f" {total.failed:,} file đang được sử dụng nên bị bỏ qua."
                               if total.failed else ""))
        self._set_busy(False)

    # ------------------------------------------------------------ quyền admin
    def _relaunch_as_admin(self):
        if getattr(sys, "frozen", False):        # bản .exe (PyInstaller)
            exe, params, workdir = sys.executable, "", os.path.dirname(sys.executable)
        else:
            exe = sys.executable
            pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
            if os.path.exists(pythonw):
                exe = pythonw
            script = os.path.abspath(sys.argv[0])
            params, workdir = f'"{script}"', os.path.dirname(script)

        try:
            os.remove(ERROR_LOG)
        except OSError:
            pass
        ok, err, proc = _shell_execute_runas(exe, params, workdir)
        if not ok:
            if err != 1223:                      # 1223 = người dùng bấm "No" ở UAC
                messagebox.showerror("Phu_Don_Rac", f"Không thể chạy với quyền Admin (mã lỗi {err}).")
            return

        # Chờ một chút: nếu bản Admin thoát ngay thì nó đã lỗi -> giữ cửa sổ này lại.
        self.status.configure(text="Đang khởi động lại với quyền Admin…")
        self.update()
        kernel32 = ctypes.windll.kernel32
        exited = kernel32.WaitForSingleObject(proc, 3000) == 0
        if not exited:
            # Không thoát ngay: nếu tiến trình này nằm trong job "kill on close"
            # (vd. chạy bằng debugger của VS Code) thì bản Admin sẽ bị tắt theo.
            # Vì vậy chỉ ẩn cửa sổ và chờ bản Admin đóng rồi mới thoát.
            self.withdraw()
            self._wait_for_child(proc)
            return
        kernel32.CloseHandle(proc)
        detail = ""
        try:
            with open(ERROR_LOG, encoding="utf-8") as f:
                detail = "\n\n" + f.read()[-1500:]
        except OSError:
            pass
        self.status.configure(text="Sẵn sàng.")
        messagebox.showerror("Phu_Don_Rac", "Bản chạy với quyền Admin bị lỗi khi khởi động."
                             + detail + f"\n\nLog: {ERROR_LOG}")

    def _wait_for_child(self, proc):
        kernel32 = ctypes.windll.kernel32
        if kernel32.WaitForSingleObject(proc, 0) == 0:
            kernel32.CloseHandle(proc)
            self.destroy()
        else:
            self.after(500, self._wait_for_child, proc)


ERROR_LOG = os.path.join(os.environ.get("TEMP", "."), "Phu_Don_Rac-error.log")


class _SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("fMask", ctypes.c_ulong),
                ("hwnd", ctypes.c_void_p), ("lpVerb", ctypes.c_wchar_p),
                ("lpFile", ctypes.c_wchar_p), ("lpParameters", ctypes.c_wchar_p),
                ("lpDirectory", ctypes.c_wchar_p), ("nShow", ctypes.c_int),
                ("hInstApp", ctypes.c_void_p), ("lpIDList", ctypes.c_void_p),
                ("lpClass", ctypes.c_wchar_p), ("hkeyClass", ctypes.c_void_p),
                ("dwHotKey", ctypes.c_uint32), ("hIcon", ctypes.c_void_p),
                ("hProcess", ctypes.c_void_p)]


def _shell_execute_runas(exe, params, workdir):
    """Chạy `exe` với quyền Admin. Trả về (thành công, mã lỗi, handle tiến trình)."""
    SEE_MASK_NOCLOSEPROCESS = 0x40
    info = _SHELLEXECUTEINFOW(cbSize=ctypes.sizeof(_SHELLEXECUTEINFOW),
                              fMask=SEE_MASK_NOCLOSEPROCESS, lpVerb="runas",
                              lpFile=exe, lpParameters=params, lpDirectory=workdir, nShow=1)
    fn = ctypes.windll.shell32.ShellExecuteExW
    fn.argtypes = [ctypes.POINTER(_SHELLEXECUTEINFOW)]
    if not fn(ctypes.byref(info)):
        return False, ctypes.GetLastError(), None
    return True, 0, ctypes.c_void_p(info.hProcess)


class _Scrollable(ttk.Frame):
    """Khung cuộn dọc; đặt widget con vào `self.inner`.
    fill_width=True: nội dung giãn theo bề ngang khung (thay vì khung co theo nội dung)."""

    def __init__(self, parent, fill_width=False):
        super().__init__(parent)
        self.fill_width = fill_width
        bg = ttk.Style(self).lookup("TFrame", "background") or "SystemButtonFace"
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0, background=bg)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)
        self.window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=sb.set)
        self.inner.bind("<Configure>", self._on_inner_configure)
        if fill_width:
            self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(
                self.window, width=e.width))
        self.canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.bind_all("<MouseWheel>", self._on_wheel, add="+")

    def _on_inner_configure(self, _event):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        if not self.fill_width:
            self.canvas.configure(width=self.inner.winfo_reqwidth())

    def _on_wheel(self, event):
        widget = self.winfo_containing(event.x_root, event.y_root)
        if (widget is not None and str(widget).startswith(str(self))
                and self.inner.winfo_height() > self.canvas.winfo_height()):
            self.canvas.yview_scroll(int(-event.delta / 120), "units")


class SystemPanel(ttk.Frame):
    """Tab "Tối ưu hệ thống": hiberfil, pagefile, WSL, WinSxS."""

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.buttons = []          # [(button, cần_admin)]
        self.distros = []

        head = ttk.Frame(self)
        head.pack(fill="x", pady=(0, 8))
        self.wraps = []            # nhãn mô tả: xuống dòng theo bề ngang một cột
        self.wrap_width = 0
        if not app.admin:
            ttk.Label(head, text="Phần lớn thao tác ở đây cần quyền Admin - "
                                 "bấm \"Chạy với quyền Admin\" ở góc trên.",
                      foreground="#b35900").pack(side="left")
        self.head = head
        ttk.Button(head, text="Làm mới",
                   command=lambda: (self.refresh(), app.optimizer_panel.refresh(show=True))
                   ).pack(side="right", padx=(6, 0))

        # Cuộn được: màn hình nhỏ / tỉ lệ phóng to cao vẫn thấy đủ các mục
        self.scroll = _Scrollable(self, fill_width=True)
        self.scroll.pack(fill="both", expand=True)
        cols, left, right = _two_columns(self.scroll.inner)
        cols.pack(fill="x", padx=(0, 10))
        self.scroll.canvas.bind("<Configure>", self._rewrap, add="+")

        # --- Hibernation
        card = self._card(left, "Ngủ đông - hiberfil.sys")
        self.hib_label = ttk.Label(card, style="Value.TLabel")
        self.hib_label.pack(anchor="w")
        self._desc(card, "Rút gọn: giữ Fast Startup, bỏ chế độ Hibernate - file nhỏ khoảng một nửa.\n"
                         "Tắt hẳn: xoá hiberfil.sys, mất cả Hibernate và Fast Startup.")
        row = ttk.Frame(card)
        row.pack(anchor="w")
        self._button(row, "Rút gọn", lambda: self._hibernate("reduced"), admin=True)
        self._button(row, "Tắt hẳn", lambda: self._hibernate("off"), admin=True)
        self._button(row, "Bật đầy đủ", lambda: self._hibernate("full"), admin=True)

        # --- Pagefile
        card = self._card(left, "Bộ nhớ ảo - pagefile.sys")
        self.pf_label = ttk.Label(card, style="Value.TLabel")
        self.pf_label.pack(anchor="w")
        self._desc(card, "Khi để Windows tự quản lý, file này có thể phình rất to. "
                         "Với máy 16 GB RAM, đặt cố định 4-8 GB là đủ cho đa số nhu cầu. "
                         "Cần khởi động lại máy để có hiệu lực.")
        row = ttk.Frame(card)
        row.pack(anchor="w")
        self.pf_gb = tk.StringVar(value="8")
        ttk.Spinbox(row, from_=2, to=64, width=4, textvariable=self.pf_gb).pack(side="left")
        ttk.Label(row, text=" GB  ").pack(side="left")
        self._button(row, "Đặt cố định", lambda: self._pagefile(auto=False), admin=True)
        self._button(row, "Windows tự quản lý", lambda: self._pagefile(auto=True), admin=True)

        # --- Giới hạn RAM WSL
        card = self._card(left, "Giới hạn RAM cho WSL - Ubuntu + Docker")
        self.wslmem_label = ttk.Label(card, style="Value.TLabel")
        self.wslmem_label.pack(anchor="w")
        self._desc(card, "Ubuntu và Docker Desktop dùng chung một máy ảo WSL (vmmemWSL), "
                         "mặc định được dùng tới 50% RAM. Có hiệu lực sau khi tắt WSL.")
        row = ttk.Frame(card)
        row.pack(anchor="w")
        self.wslmem_gb = tk.StringVar(value="4")
        ttk.Spinbox(row, from_=1, to=64, width=4, textvariable=self.wslmem_gb).pack(side="left")
        ttk.Label(row, text=" GB  ").pack(side="left")
        self._button(row, "Đặt giới hạn", lambda: self._wsl_memory(limit=True), admin=False)
        self._button(row, "Bỏ giới hạn", lambda: self._wsl_memory(limit=False), admin=False)

        # --- WSL
        card = self._card(right, "Ổ ảo WSL - ext4.vhdx")
        tree_frame = ttk.Frame(card)
        tree_frame.pack(fill="x")
        self.wsl_tree = ttk.Treeview(tree_frame, columns=("name", "size", "path"),
                                     show="headings", height=3, selectmode="browse")
        for col, text, width, anchor in (("name", "Distro", 170, "w"),
                                         ("size", "Dung lượng", 90, "e"),
                                         ("path", "Vị trí", 180, "w")):
            self.wsl_tree.heading(col, text=text)
            self.wsl_tree.column(col, width=width, anchor=anchor, stretch=(col == "path"))
        self.wsl_tree.tag_configure("docker", foreground="#888")
        self.wsl_tree.pack(fill="both", expand=True)
        self._desc(card, "File .vhdx không tự co lại khi xoá file trong Linux. "
                         "Thu gọn: dọn apt cache, TRIM rồi nén file (WSL sẽ bị tắt). "
                         "Chuyển: dời cả distro sang ổ khác, giải phóng toàn bộ trên C:.")
        row = ttk.Frame(card)
        row.pack(anchor="w")
        self._button(row, "Dọn & thu gọn", self._wsl_compact, admin=True)
        self._button(row, "Chuyển sang ổ khác…", self._wsl_move, admin=False)

        # --- WinSxS
        card = self._card(right, "Windows Component Store - WinSxS")
        self.sxs_label = ttk.Label(card, style="Value.TLabel")
        self.sxs_label.pack(anchor="w")
        self.sxs_detail = ttk.Label(card, style="Muted.TLabel", justify="left")
        self.sxs_detail.pack(anchor="w")
        self.wraps.append(self.sxs_detail)
        self._desc(card, "Xoá bản cũ của các thành phần Windows còn sót sau khi cập nhật "
                         "(DISM /StartComponentCleanup). An toàn, có thể mất 5-15 phút.")
        row = ttk.Frame(card)
        row.pack(anchor="w")
        self._button(row, "Phân tích", self._winsxs_analyze, admin=True)
        self._button(row, "Dọn WinSxS", self._winsxs, admin=True)

        # --- Gập máy & ngủ
        card = self._card(right, "Gập máy & chế độ ngủ")
        self._desc(card, "Nút nền xanh là chế độ đang bật. Máy dùng Modern Standby: gập lại chỉ "
                         "tắt màn hình, mạng và một số tiến trình (WSL, Docker) vẫn chạy. "
                         "Ngủ đông là chắc chắn nhất (cần bấm \"Bật đầy đủ\" ở mục Ngủ đông).")
        row = self._row(card, "Khi gập máy")
        self.lid_buttons = {
            action: self._choice(row, name, lambda a=action: self._lid(a))
            for action, name in power.LID_ACTIONS.items()}
        row = self._row(card, "Mạng khi ngủ")
        self.net_buttons = {
            enabled: self._choice(row, text, lambda v=enabled: self.app.run_task(
                "Mạng khi ngủ", power.set_standby_network, v))
            for enabled, text in ((False, "Ngắt mạng"), (True, "Giữ mạng (mặc định)"))}
        row = self._row(card, "Chuột đánh thức máy")
        self.mouse_buttons = {
            enabled: self._choice(row, text, lambda v=enabled: self.app.run_task(
                "Chuột đánh thức", power.set_mouse_wake, v))
            for enabled, text in ((False, "Chặn"), (True, "Cho phép"))}
        row = ttk.Frame(card)
        row.pack(anchor="w", pady=(10, 0))
        self._button(row, "Báo cáo giấc ngủ", lambda: self.app.run_task(
            "Báo cáo giấc ngủ", power.sleep_study), admin=True)

        self.set_busy(False)
        self.refresh()

    # ------------------------------------------------------------ dựng giao diện
    def _card(self, parent, title, expand=False):
        frame = ttk.LabelFrame(parent, text=title, padding=10)
        frame.pack(fill="both" if expand else "x", expand=expand, pady=(0, 10))
        return frame

    def _desc(self, parent, text):
        label = ttk.Label(parent, text=text, style="Muted.TLabel", wraplength=440, justify="left")
        label.pack(anchor="w", pady=(4, 8))
        self.wraps.append(label)

    def _button(self, parent, text, command, admin):
        button = ttk.Button(parent, text=text, command=command)
        button.pack(side="left", padx=(0, 6))
        self.buttons.append((button, admin))
        return button

    def _rewrap(self, event):
        """Tính theo bề ngang khung cuộn (không phụ thuộc nội dung nên không bị lặp dàn trang)."""
        width = max((event.width - 10) // 2 - 36, 300)      # một cột, trừ viền và lề của khung
        if width == self.wrap_width:
            return
        self.wrap_width = width
        for label in self.wraps:
            label.configure(wraplength=width)
        # chữ của ô tick chỉ chỉnh được qua style; chừa chỗ cho ô vuông
        ttk.Style(self).configure("Opt.TCheckbutton", wraplength=width - 24)

    def _row(self, parent, title):
        ttk.Label(parent, text=title).pack(anchor="w", pady=(4, 2))
        row = ttk.Frame(parent)
        row.pack(anchor="w")
        return row

    def _choice(self, parent, text, command):
        """Nút chọn chế độ (tk.Button vì ttk không đổi được màu nền trên theme vista)."""
        button = tk.Button(parent, text=text, command=command, relief="solid", borderwidth=1,
                           padx=10, pady=2)
        button.pack(side="left", padx=(0, 6))
        self._highlight(button, False)
        self.buttons.append((button, True))
        return button

    def _highlight(self, button, on):
        bg, fg = (STATUS_COLORS["Good"], "white") if on else ("#f3f3f3", "#222222")
        button.configure(background=bg, foreground=fg, activebackground=bg, activeforeground=fg,
                         disabledforeground=fg if on else "#999999")

    def set_busy(self, busy):
        for button, needs_admin in self.buttons:
            disabled = busy or (needs_admin and not self.app.admin)
            button.configure(state="disabled" if disabled else "normal")

    def refresh(self):
        fmt = engine.format_size
        h = system.hibernation_info()
        mode = {"off": "Đang tắt", "reduced": "Rút gọn (chỉ Fast Startup)",
                "full": "Bật đầy đủ"}[h["mode"]]
        self.hib_label.configure(text=f"{fmt(h['size'])}  ·  {mode}" if h["size"] else mode)

        p = system.pagefile_info()
        if p["auto"]:
            setting = "Windows tự quản lý"
        elif p["custom_mb"]:
            setting = f"Cố định {fmt(p['custom_mb'] * 2**20)}"
        else:
            setting = "Hệ thống quản lý"
        self.pf_label.configure(text=f"{fmt(p['size'])}  ·  {setting}  ·  RAM {fmt(p['ram'])}")

        limit = system.wsl_memory_limit()
        self.wslmem_label.configure(
            text=f"Đang giới hạn {fmt(limit)}" if limit
            else f"Không giới hạn (mặc định tối đa {fmt(p['ram'] / 2)})")
        if limit:
            self.wslmem_gb.set(str(max(1, round(limit / 2**30))))

        sxs = system.winsxs_info()
        if sxs:
            self.sxs_label.configure(text=f"{fmt(sxs['actual'])}  ·  có thể dọn "
                                          f"{fmt((sxs.get('backups') or 0) + (sxs.get('cache') or 0))}")
            checked = time.strftime("%d/%m/%Y %H:%M", time.localtime(sxs["checked"]))
            self.sxs_detail.configure(
                text=f"Lần dọn gần nhất: {system.format_date(sxs.get('last_cleanup'))}  ·  "
                     f"Nên dọn: {'Có' if sxs.get('recommended') else 'Không'}  ·  "
                     f"phân tích lúc {checked}")
        else:
            self.sxs_label.configure(text="Chưa phân tích")
            self.sxs_detail.configure(text="Bấm \"Phân tích\" (cần Admin, mất 1-5 phút) để xem "
                                           "dung lượng thực và lần dọn gần nhất.")

        self._refresh_power()

        self.distros = system.wsl_distros()
        self.wsl_tree.delete(*self.wsl_tree.get_children())
        for i, d in enumerate(self.distros):
            name = d["name"] + ("  (Docker)" if d["docker"] else "")
            self.wsl_tree.insert("", "end", iid=str(i), values=(name, fmt(d["size"]), d["vhd"]),
                                 tags=("docker",) if d["docker"] else ())
        first = next((str(i) for i, d in enumerate(self.distros) if not d["docker"]), None)
        if first:
            self.wsl_tree.selection_set(first)

    def _refresh_power(self):
        info = power.info()
        lid = info["lid"] or ()
        for action, button in self.lid_buttons.items():
            name = power.LID_ACTIONS[action]
            if len(set(lid)) > 1 and action in lid:      # cắm sạc và dùng pin đang khác nhau
                name += " (sạc)" if action == lid[0] else " (pin)"
            button.configure(text=name)
            self._highlight(button, action in lid)
        net = info["network"]
        for enabled, button in self.net_buttons.items():
            self._highlight(button, net is not None and enabled == (net != (0, 0)))
        mice = info["mouse_wake"]
        for enabled, button in self.mouse_buttons.items():
            self._highlight(button, mice is not None and enabled == bool(mice))

    # ------------------------------------------------------------ hành động
    def _lid(self, action):
        if action == 2 and system.hibernation_info()["mode"] != "full":
            messagebox.showinfo("Gập máy", "Ngủ đông đang chưa bật đầy đủ.\n"
                                "Bấm \"Bật đầy đủ\" ở mục Ngủ đông trước (tốn thêm dung lượng ổ C:).")
            return
        self.app.run_task("Gập máy", power.set_lid_action, action)

    def _hibernate(self, mode):
        question = {
            "reduced": "Rút gọn hiberfil.sys?\n\nVẫn giữ Fast Startup nhưng không còn chế độ Hibernate.",
            "off": "Tắt hẳn Hibernate?\n\nhiberfil.sys sẽ bị xoá, mất cả Hibernate và Fast Startup "
                   "(máy khởi động chậm hơn một chút).",
            "full": "Bật lại Hibernate đầy đủ?\n\nhiberfil.sys sẽ lớn khoảng 40% dung lượng RAM.",
        }[mode]
        if messagebox.askyesno("Ngủ đông", question):
            self.app.run_task("Ngủ đông", system.set_hibernation, mode)

    def _pagefile(self, auto):
        size_mb = None
        if not auto:
            try:
                gb = int(self.pf_gb.get())
            except ValueError:
                gb = 0
            if not 2 <= gb <= 64:
                messagebox.showerror("Bộ nhớ ảo", "Nhập dung lượng từ 2 đến 64 GB.")
                return
            size_mb = gb * 1024
        what = "để Windows tự quản lý" if auto else f"đặt cố định {self.pf_gb.get()} GB"
        if messagebox.askyesno("Bộ nhớ ảo", f"Bộ nhớ ảo sẽ được {what}.\n\n"
                               "Thay đổi có hiệu lực sau khi khởi động lại máy. Tiếp tục?"):
            self.app.run_task("Bộ nhớ ảo", system.set_pagefile, size_mb)

    def _wsl_memory(self, limit):
        gb = None
        if limit:
            try:
                gb = int(self.wslmem_gb.get())
            except ValueError:
                gb = 0
            if not 1 <= gb <= 64:
                messagebox.showerror("Giới hạn RAM WSL", "Nhập giới hạn từ 1 đến 64 GB.")
                return
        try:
            msg = system.set_wsl_memory_limit(gb)
        except RuntimeError as e:
            messagebox.showerror("Giới hạn RAM WSL", str(e))
            return
        self.refresh()
        if messagebox.askyesno("Giới hạn RAM WSL",
                               msg + "\n\nTắt WSL ngay để áp dụng?\n"
                               "Ubuntu và Docker Desktop (cùng các container) sẽ dừng."):
            self.app.run_task("Tắt WSL", system.wsl_shutdown)

    def _winsxs_analyze(self):
        self.app.run_task("Phân tích WinSxS", system.winsxs_analyze, steps=True)

    def _winsxs(self):
        if messagebox.askyesno("WinSxS", "Chạy DISM để dọn WinSxS?\n\n"
                               "Có thể mất 5-15 phút, đừng tắt máy trong lúc chạy."):
            self.app.run_task("Dọn WinSxS", system.winsxs_cleanup, steps=True)

    def _selected_distro(self):
        sel = self.wsl_tree.selection()
        if not sel:
            messagebox.showinfo("WSL", "Hãy chọn một distro trong danh sách.")
            return None
        distro = self.distros[int(sel[0])]
        if distro["docker"]:
            messagebox.showinfo("WSL", "Ổ ảo của Docker Desktop do Docker Desktop quản lý.\n"
                                       "Hãy dùng Docker Desktop → Settings → Resources.")
            return None
        return distro

    def _wsl_compact(self):
        d = self._selected_distro()
        if d and messagebox.askyesno(
                "Thu gọn WSL", f"Thu gọn ổ ảo của {d['name']} ({engine.format_size(d['size'])})?\n\n"
                "WSL sẽ bị tắt: mọi cửa sổ Linux và Docker Desktop sẽ dừng. "
                "Có thể mất vài phút."):
            self.app.run_task("Thu gọn WSL", system.wsl_compact, d, steps=True)

    def _wsl_move(self):
        d = self._selected_distro()
        if not d:
            return
        dest = filedialog.askdirectory(title=f"Chọn thư mục để chuyển {d['name']} tới",
                                       mustexist=True)
        if not dest:
            return
        dest = os.path.normpath(dest)
        target = os.path.join(dest, d["name"])
        if os.path.normcase(target) == os.path.normcase(os.path.dirname(d["vhd"])):
            messagebox.showinfo("Chuyển WSL", "Distro đã nằm ở thư mục này.")
            return
        if os.path.isdir(target) and os.listdir(target):
            messagebox.showerror("Chuyển WSL", f"Thư mục {target} đã tồn tại và không rỗng.")
            return
        if shutil.disk_usage(dest).free < d["size"] * 1.1:
            messagebox.showerror("Chuyển WSL", "Ổ đích không đủ dung lượng trống.")
            return
        if messagebox.askyesno(
                "Chuyển WSL", f"Chuyển {d['name']} ({engine.format_size(d['size'])}) tới:\n{target}\n\n"
                "Distro sẽ bị tắt trong lúc chuyển. Dữ liệu bên trong được giữ nguyên. "
                "Có thể mất 5-20 phút."):
            self.app.run_task("Chuyển WSL", system.wsl_move, d, dest, steps=True)


class MemoryPanel(ttk.Frame):
    """Tab "RAM & Khởi động": tiến trình ngốn RAM, thu gọn bộ nhớ, ứng dụng khởi động."""

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.buttons = []          # [(button, cần_admin)]
        self.procs = {}            # iid -> nhóm tiến trình
        self.startup = []
        self.sorting = {}          # tree -> [cột, đảo ngược, {cột: tiêu đề}, hàm lấy khoá]

        # --- Tổng quan RAM
        head = ttk.Frame(self)
        head.pack(fill="x", pady=(0, 10))
        self.ram_label = ttk.Label(head, style="Big.TLabel")
        self.ram_label.pack(side="left")
        self.ram_detail = ttk.Label(head, style="Muted.TLabel")
        self.ram_detail.pack(side="left", padx=12, pady=(8, 0))
        ttk.Button(head, text="Làm mới", command=self.refresh).pack(side="right")
        self._button(head, "Xoá bộ nhớ chờ" + ("" if app.admin else " (Admin)"),
                     self._purge, admin=True, side="right")
        self._button(head, "Giải phóng RAM", self._trim, admin=False, side="right")
        self.ram_bar = ttk.Progressbar(self, maximum=100)
        self.ram_bar.pack(fill="x", pady=(0, 10))

        cols = ttk.Frame(self)
        cols.pack(fill="both", expand=True)
        left = ttk.Frame(cols)
        left.pack(side="left", fill="both", expand=True, padx=(0, 6))
        right = ttk.Frame(cols)
        right.pack(side="left", fill="both", expand=True, padx=(6, 0))

        # --- Tiến trình
        card = ttk.LabelFrame(left, text="Ứng dụng đang chạy (gộp theo tên)", padding=10)
        card.pack(fill="both", expand=True)
        self.proc_tree = self._tree(card, (("name", "Tiến trình", 220, "w"), ("count", "Số", 40, "e"),
                                           ("ram", "RAM", 90, "e"), ("kind", "Loại", 90, "w")),
                                    self._proc_key)
        self.proc_tree.tag_configure("system", foreground="#888")
        row = ttk.Frame(card)
        row.pack(fill="x", pady=(8, 0))
        self._button(row, "Đóng ứng dụng đã chọn", self._kill, admin=False)

        # --- Khởi động cùng Windows
        card = ttk.LabelFrame(right, text="Khởi động cùng Windows", padding=10)
        card.pack(fill="both", expand=True)
        self.start_tree = self._tree(card, (("name", "Ứng dụng", 200, "w"),
                                            ("state", "Trạng thái", 80, "w"),
                                            ("where", "Phạm vi", 150, "w")),
                                    self._startup_key)
        self.start_tree.tag_configure("off", foreground="#888")
        row = ttk.Frame(card)
        row.pack(fill="x", pady=(8, 0))
        self._button(row, "Tắt khởi động", lambda: self._set_startup(False), admin=False)
        self._button(row, "Bật lại", lambda: self._set_startup(True), admin=False)

        self.set_busy(False)
        self._tick()

    # ------------------------------------------------------------ dựng giao diện
    def _tree(self, parent, columns, key):
        """Bảng có thể sắp xếp: nhấn tiêu đề cột để sắp, nhấn lần nữa để đảo chiều.
        `key(iid, cột)` trả về giá trị dùng để so sánh."""
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings")
        self.sorting[tree] = [None, False, {c[0]: c[1] for c in columns}, key]
        for col, text, width, anchor in columns:
            tree.heading(col, text=text, command=lambda t=tree, c=col: self._sort_by(t, c))
            tree.column(col, width=width, anchor=anchor, stretch=(col == "name"))
        sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        return tree

    def _button(self, parent, text, command, admin, side="left"):
        button = ttk.Button(parent, text=text, command=command)
        button.pack(side=side, padx=(0, 6) if side == "left" else (6, 0))
        self.buttons.append((button, admin))
        return button

    def set_busy(self, busy):
        for button, needs_admin in self.buttons:
            disabled = busy or (needs_admin and not self.app.admin)
            button.configure(state="disabled" if disabled else "normal")

    def _sort_by(self, tree, col):
        state = self.sorting[tree]
        if state[0] == col:
            state[1] = not state[1]
        else:
            # Cột số: lớn trước; cột chữ: A -> Z
            state[0], state[1] = col, isinstance(state[3](tree.get_children()[0], col), (int, float))                 if tree.get_children() else False
        self._apply_sort(tree)

    def _apply_sort(self, tree):
        col, reverse, titles, key = self.sorting[tree]
        for c, text in titles.items():
            tree.heading(c, text=text + ((" ▼" if reverse else " ▲") if c == col else ""))
        if col is None:
            return
        items = sorted(tree.get_children(), key=lambda iid: key(iid, col), reverse=reverse)
        for index, iid in enumerate(items):
            tree.move(iid, "", index)

    def _proc_key(self, iid, col):
        g = self.procs[iid]
        return {"name": g["name"].lower(), "count": g["count"], "ram": g["ram"],
                "kind": (g["system"], g["name"].lower())}[col]

    def _startup_key(self, iid, col):
        it = self.startup[int(iid)]
        return {"name": it["name"].lower(), "state": (not it["enabled"], it["name"].lower()),
                "where": (it["where"], it["name"].lower())}[col]

    # ------------------------------------------------------------ dữ liệu
    def _tick(self):
        """Cập nhật thanh RAM mỗi 2 giây khi tab đang hiển thị."""
        if self.winfo_ismapped():
            self._refresh_ram()
        self.after(2000, self._tick)

    def _refresh_ram(self):
        fmt = engine.format_size
        m = memory.memory_info()
        self.ram_label.configure(text=f"{m['load']}%")
        self.ram_detail.configure(text=f"RAM đang dùng {fmt(m['used'])} / {fmt(m['total'])}  ·  "
                                       f"còn trống {fmt(m['avail'])}")
        self.ram_bar["value"] = m["load"]

    def refresh(self):
        self._refresh_ram()
        fmt = engine.format_size

        selected = set(self.proc_tree.selection())
        self.proc_tree.delete(*self.proc_tree.get_children())
        self.procs = {}
        for g in memory.processes():
            if g["ram"] < 5 * 2**20:
                continue
            iid = g["name"].lower()
            self.procs[iid] = g
            self.proc_tree.insert("", "end", iid=iid, tags=("system",) if g["system"] else (),
                                  values=(g["name"], g["count"], fmt(g["ram"]),
                                          "Hệ thống" if g["system"] else "Ứng dụng"))
        self._apply_sort(self.proc_tree)
        self.proc_tree.selection_set([i for i in selected if i in self.procs])

        selected = set(self.start_tree.selection())
        self.start_tree.delete(*self.start_tree.get_children())
        self.startup = memory.startup_items()
        for i, it in enumerate(self.startup):
            self.start_tree.insert("", "end", iid=str(i), tags=() if it["enabled"] else ("off",),
                                   values=(it["name"], "Bật" if it["enabled"] else "Đã tắt",
                                           it["where"]))
        self._apply_sort(self.start_tree)
        self.start_tree.selection_set([i for i in selected if self.start_tree.exists(i)])

    # ------------------------------------------------------------ hành động
    def _trim(self):
        self.app.run_task("Giải phóng RAM", memory.trim_working_sets, steps=True)

    def _purge(self):
        self.app.run_task("Xoá bộ nhớ chờ", memory.purge_standby)

    def _kill(self):
        groups = [self.procs[i] for i in self.proc_tree.selection() if i in self.procs]
        if not groups:
            messagebox.showinfo("Đóng ứng dụng", "Hãy chọn ứng dụng trong danh sách "
                                                 "(giữ Ctrl để chọn nhiều).")
            return
        blocked = [g["name"] for g in groups if g["system"]]
        if blocked:
            messagebox.showwarning("Đóng ứng dụng", "Không thể đóng tiến trình của Windows "
                                                    "hoặc bị bảo vệ:\n  " + ", ".join(blocked))
            return
        lines = "\n".join(f"  • {g['name']}  ({engine.format_size(g['ram'])})" for g in groups)
        if messagebox.askyesno("Đóng ứng dụng",
                               f"Buộc đóng các ứng dụng sau?\n\n{lines}\n\n"
                               "Dữ liệu CHƯA LƯU trong các ứng dụng này sẽ bị mất.",
                               icon="warning"):
            self.app.run_task("Đóng ứng dụng", memory.kill, groups)

    def _set_startup(self, enabled):
        items = [self.startup[int(i)] for i in self.start_tree.selection()]
        if not items:
            messagebox.showinfo("Khởi động", "Hãy chọn ứng dụng trong danh sách.")
            return
        errors = []
        for it in items:
            try:
                memory.set_startup(it, enabled)
            except RuntimeError as e:
                errors.append(str(e))
        self.refresh()
        if errors:
            messagebox.showerror("Khởi động", "\n".join(errors))
        else:
            self.app.status.configure(
                text=("Đã bật lại: " if enabled else "Đã tắt khởi động: ")
                + ", ".join(it["name"] for it in items))


class OptimizerPanel(ttk.Frame):
    """Phần Windows 11 của tab "Tối ưu hệ thống": tinh chỉnh registry, dịch vụ, ứng dụng cài sẵn.
    Nút chung (điểm khôi phục, Explorer) đặt vào thanh `head` của tab."""

    def __init__(self, parent, app, head):
        super().__init__(parent)
        self.app = app
        self.tweak_vars, self.app_vars, self.service_vars = {}, {}, {}
        self.widgets = {}          # (nhóm, khoá) -> (checkbutton, nhãn gốc, mặc định)
        self.buttons = []          # [(button, cần_admin)]
        self.loading = False

        ttk.Separator(self).pack(fill="x", pady=(4, 8))
        title = ttk.Frame(self)
        title.pack(fill="x", pady=(0, 8))
        ttk.Label(title, text="Windows 11", style="Title.TLabel").pack(side="left")
        for style, text in (("Good", "● đã tối ưu / đã tắt / đã gỡ"), ("Warn", "● chưa tối ưu"),
                            ("Na", "● dịch vụ không có trên máy")):
            ttk.Label(title, text=text, foreground=STATUS_COLORS[style]).pack(side="left", padx=(14, 0))
        self._button(head, "Khởi động lại Explorer", self._restart_explorer, admin=False, side="right")
        self._button(head, "Tạo điểm khôi phục", self._restore_point, admin=True, side="right")

        cols, left, right = _two_columns(self)
        cols.pack(fill="x", pady=(0, 10))

        card = ttk.LabelFrame(left, text="Tinh chỉnh hệ thống", padding=10)
        card.pack(fill="both", expand=True)
        for t in optimizer.TWEAKS:
            self._check(card, "tweak", self.tweak_vars, t.id, t.label, t.default)

        card = ttk.LabelFrame(right, text="Tắt dịch vụ ít dùng", padding=10)
        card.pack(fill="both", expand=True)
        for s in optimizer.SERVICES:
            self._check(card, "service", self.service_vars, s.name, s.label, s.default)

        row = ttk.Frame(self)
        row.pack(fill="x")
        self._button(row, "Áp dụng mục đã chọn", self._apply, admin=True)
        self._button(row, "Khôi phục mục đã chọn về mặc định", self._revert, admin=True)
        ttk.Label(self, text="Hai nút trên áp dụng cho cả tinh chỉnh và dịch vụ đang được tick.",
                  style="Muted.TLabel").pack(anchor="w", pady=(6, 10))

        card = ttk.LabelFrame(self, text="Gỡ ứng dụng cài sẵn", padding=10)
        card.pack(fill="x")
        row = ttk.Frame(card)
        row.pack(fill="x", pady=(0, 4))
        ttk.Button(row, text="Chọn tất cả",
                   command=lambda: self._toggle("app", True)).pack(side="left")
        ttk.Button(row, text="Bỏ chọn",
                   command=lambda: self._toggle("app", False)).pack(side="left", padx=4)
        grid = ttk.Frame(card)
        grid.pack(fill="x")
        grid.columnconfigure((0, 1), weight=1, uniform="app")
        rows = (len(optimizer.APPS) + 1) // 2
        for i, (pkg, label, default) in enumerate(optimizer.APPS):
            cb = self._check(grid, "app", self.app_vars, pkg, label, default, pack=False)
            cb.grid(row=i % rows, column=i // rows, sticky="w", pady=2)
        row = ttk.Frame(card)
        row.pack(fill="x", pady=(8, 0))
        self._button(row, "Gỡ ứng dụng đã chọn", self._remove_apps, admin=True)

        self.set_busy(False)

    def _button(self, parent, text, command, admin, side="left"):
        button = ttk.Button(parent, text=text, command=command)
        button.pack(side=side, padx=(0, 6) if side == "left" else (6, 0))
        self.buttons.append((button, admin))
        return button

    def _check(self, parent, group, store, key, label, default, pack=True):
        store[key] = tk.BooleanVar(value=default)
        cb = ttk.Checkbutton(parent, text=label, variable=store[key], style="Opt.TCheckbutton")
        if pack:
            cb.pack(anchor="w", pady=2)
        self.widgets[(group, key)] = (cb, label, default)
        return cb

    def _vars(self, group):
        return {"tweak": self.tweak_vars, "service": self.service_vars, "app": self.app_vars}[group]

    def _toggle(self, group, value):
        for key, var in self._vars(group).items():
            if str(self.widgets[(group, key)][0].cget("state")) != "disabled":
                var.set(value)

    def set_busy(self, busy):
        for button, needs_admin in self.buttons:
            disabled = busy or (needs_admin and not self.app.admin)
            button.configure(state="disabled" if disabled else "normal")

    def _selected(self, group):
        return [k for k, v in self._vars(group).items() if v.get()]

    # ------------------------------------------------------------ trạng thái hiện tại
    def refresh(self, show=False):
        """show=True (mở tab / bấm "Làm mới"): hiện thanh %. Đọc lại sau một tác vụ thì làm ngầm,
        để không ghi đè kết quả "xong 100%" của tác vụ đó."""
        if self.loading:
            return
        self.loading = True
        token = None
        if show and not self.app.busy and not self.app.tracker.active:  # không giành thanh của việc khác
            token = self.app.tracker.start("Đọc trạng thái Windows 11", estimated=True)

        def work():
            try:
                info = optimizer.status()
            except Exception:
                info = None
            self.app.queue.put(("optimizer_status", info, token))

        threading.Thread(target=work, daemon=True).start()

    def show_status(self, info):
        self.loading = False
        if not info:
            return
        for tid, applied in info["tweaks"].items():
            self._label("tweak", tid, "✔ đã áp dụng" if applied else "chưa áp dụng",
                        "Good" if applied else "Warn")
        names = {"disabled": "đang tắt", "auto": "đang bật (Tự động)",
                 "delayed-auto": "đang bật (Tự động, trễ)", "demand": "đang bật (Thủ công)"}
        for name, start in info["services"].items():
            if start is None:
                self._absent("service", name, "Na")
            else:
                self._label("service", name, names[start],
                            "Good" if start == "disabled" else "Warn")
        for pkg, present in (info["apps"] or {}).items():
            if present:
                self._label("app", pkg, "đã cài", "Warn")
            else:
                self._absent("app", pkg, "Good")

    def _label(self, group, key, status, color):
        cb, label, default = self.widgets[(group, key)]
        if str(cb.cget("state")) == "disabled":          # trước đó bị làm mờ vì không có trên máy
            cb.configure(state="normal")
            self._vars(group)[key].set(default)
        cb.configure(text=f"{label}  —  {status}", style=f"{color}.Opt.TCheckbutton")

    def _absent(self, group, key, color):
        cb, label, _ = self.widgets[(group, key)]
        cb.configure(text=f"{label}  —  không có trên máy", state="disabled",
                     style=f"{color}.Opt.TCheckbutton")
        self._vars(group)[key].set(False)

    # ------------------------------------------------------------ hành động
    def _apply(self):
        tweaks, services = self._selected("tweak"), self._selected("service")
        if not tweaks and not services:
            messagebox.showinfo("Tối ưu Windows 11", "Hãy chọn ít nhất một mục.")
            return
        if messagebox.askyesno("Tối ưu Windows 11",
                               f"Áp dụng {len(tweaks)} tinh chỉnh và tắt {len(services)} dịch vụ?\n\n"
                               "Nên tạo điểm khôi phục trước."):
            self.app.run_task("Tối ưu Windows 11", optimizer.apply, tweaks, services, steps=True)

    def _revert(self):
        tweaks, services = self._selected("tweak"), self._selected("service")
        if not tweaks and not services:
            messagebox.showinfo("Tối ưu Windows 11", "Hãy tick các mục cần khôi phục.")
            return
        if messagebox.askyesno("Khôi phục mặc định",
                               f"Khôi phục {len(tweaks)} tinh chỉnh và {len(services)} dịch vụ đang "
                               "được tick về mặc định của Windows?\n\n"
                               "(Bỏ tick những mục bạn muốn giữ nguyên.)"):
            self.app.run_task("Khôi phục mặc định", optimizer.revert, tweaks, services, steps=True)

    def _remove_apps(self):
        pkgs = self._selected("app")
        if not pkgs:
            messagebox.showinfo("Gỡ ứng dụng", "Hãy chọn ít nhất một ứng dụng.")
            return
        if messagebox.askyesno("Gỡ ứng dụng", f"Gỡ {len(pkgs)} ứng dụng đã chọn khỏi mọi tài khoản?",
                               icon="warning"):
            self.app.run_task("Gỡ ứng dụng", optimizer.remove_apps, pkgs, steps=True)

    def _restore_point(self):
        self.app.run_task("Tạo điểm khôi phục", optimizer.create_restore_point)

    def _restart_explorer(self):
        if messagebox.askyesno("Explorer", "Khởi động lại Explorer?\n\n"
                               "Thanh tác vụ và cửa sổ thư mục sẽ nhấp nháy vài giây."):
            self.app.run_task("Khởi động lại Explorer", optimizer.restart_explorer)


class WslPanel(ttk.Frame):
    """Tab "WSL & Docker": liệt kê rác trong distro (Docker image không dùng, build cache,
    cache npm/pip/uv, apt, journal) để người dùng tick chọn rồi xoá; sau đó thu gọn ổ ảo."""

    ON, OFF = "☑", "☐"

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.items = {}            # iid -> mục
        self.checked = set()
        self.buttons = []          # [(button, cần_admin)]
        self.scanning = False
        self.rescan = False
        self.distros = []

        head = ttk.Frame(self)
        head.pack(fill="x", pady=(0, 8))
        ttk.Label(head, text="Distro:").pack(side="left")
        self.distro = tk.StringVar()
        self.distro_box = ttk.Combobox(head, textvariable=self.distro, state="readonly", width=18)
        self.distro_box.pack(side="left", padx=(4, 8))
        self._button(head, "Phân tích", self.scan, admin=False)
        self.total_label = ttk.Label(head, text="Bấm \"Phân tích\" để liệt kê rác trong WSL.",
                                     style="Muted.TLabel")
        self.total_label.pack(side="left", padx=8)
        self._button(head, "Thu gọn ổ ảo" + ("" if app.admin else " (Admin)"),
                     self._compact, admin=True, side="right")

        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=("check", "name", "size", "detail"),
                                 show="headings", selectmode="browse")
        for col, text, width, anchor in (("check", "", 34, "center"), ("name", "Mục", 330, "w"),
                                         ("size", "Dung lượng", 100, "e"),
                                         ("detail", "Chi tiết", 380, "w")):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor=anchor, stretch=(col in ("name", "detail")))
        self.tree.tag_configure("locked", foreground="#888")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<Button-1>", self._on_click)
        self.tree.bind("<space>", lambda e: self._toggle(self.tree.focus()))

        row = ttk.Frame(self)
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(row, text="Chọn tất cả", command=lambda: self._check_all(True)).pack(side="left")
        ttk.Button(row, text="Bỏ chọn", command=lambda: self._check_all(False)).pack(side="left", padx=4)
        self.sel_label = ttk.Label(row, style="Muted.TLabel")
        self.sel_label.pack(side="left", padx=8)
        self._button(row, "Xoá mục đã chọn", self._clean, admin=False, side="right")
        ttk.Label(self, text="Mục màu xám là image đang được container dùng - không xoá được. "
                             "Xoá xong, bấm \"Thu gọn ổ ảo\" thì ổ C: mới trống thêm.",
                  style="Muted.TLabel").pack(anchor="w", pady=(6, 0))

        self._load_distros()
        self.set_busy(False)

    def _button(self, parent, text, command, admin, side="left"):
        button = ttk.Button(parent, text=text, command=command)
        button.pack(side=side, padx=(0, 6) if side == "left" else (6, 0))
        self.buttons.append((button, admin))
        return button

    def set_busy(self, busy):
        busy = busy or self.scanning
        for button, needs_admin in self.buttons:
            disabled = busy or (needs_admin and not self.app.admin) or not self.distros
            button.configure(state="disabled" if disabled else "normal")

    def _load_distros(self):
        self.distros = [d for d in system.wsl_distros() if not d["docker"]]
        names = [d["name"] for d in self.distros]
        self.distro_box.configure(values=names)
        if names and self.distro.get() not in names:
            self.distro.set(names[0])
        if not names:
            self.total_label.configure(text="Không tìm thấy distro WSL nào.")

    def _selected_distro(self):
        return next((d for d in self.distros if d["name"] == self.distro.get()), None)

    # ------------------------------------------------------------ chọn mục
    def _on_click(self, event):
        if self.tree.identify_region(event.x, event.y) == "cell":
            self._toggle(self.tree.identify_row(event.y))

    def _toggle(self, iid):
        item = self.items.get(iid)
        if not item or not item["selectable"]:
            return
        self.checked.symmetric_difference_update({iid})
        self.tree.set(iid, "check", self.ON if iid in self.checked else self.OFF)
        self._update_selection()

    def _check_all(self, value):
        for iid, item in self.items.items():
            if item["selectable"]:
                (self.checked.add if value else self.checked.discard)(iid)
                self.tree.set(iid, "check", self.ON if value else self.OFF)
        self._update_selection()

    def _update_selection(self):
        size = sum(self.items[i]["size"] for i in self.checked)
        self.sel_label.configure(text=f"Đã chọn {len(self.checked)} mục · {engine.format_size(size)}"
                                 if self.checked else "Chưa chọn mục nào")

    # ------------------------------------------------------------ quét
    def refresh(self):
        """Gọi sau mỗi tác vụ: chỉ quét lại nếu vừa dọn / thu gọn ở tab này."""
        if self.rescan:
            self.rescan = False
            self.scan()

    def scan(self):
        distro = self.distro.get()
        if self.scanning or self.app.busy or not distro:
            return
        self.scanning = True
        self.app._set_busy(True)
        self.token = self.app.tracker.start("Phân tích WSL", estimated=True)
        self.total_label.configure(text=f"Đang phân tích {distro}… (có thể khởi động WSL)")

        def work():
            try:
                result = wsl_clean.scan(distro)
            except Exception as e:
                result = e
            self.app.queue.put(("wsl_scan", result))

        threading.Thread(target=work, daemon=True).start()

    def show_scan(self, result):
        self.scanning = False
        self.app.tracker.finish(self.token, not isinstance(result, Exception))
        self.app._set_busy(False)
        self.tree.delete(*self.tree.get_children())
        self.items, self.checked = {}, set()
        if isinstance(result, Exception):
            self.total_label.configure(text=f"Lỗi: {str(result).splitlines()[0][:120]}")
            self._update_selection()
            return
        fmt = engine.format_size
        for i, item in enumerate(result):
            iid = str(i)
            self.items[iid] = item
            if item["selectable"]:
                self.checked.add(iid)
            self.tree.insert("", "end", iid=iid, tags=() if item["selectable"] else ("locked",),
                             values=(self.ON if item["selectable"] else "", item["name"],
                                     fmt(item["size"]), item["detail"]))
        total = sum(it["size"] for it in result if it["selectable"])
        d = self._selected_distro()
        vhd = f"  ·  ổ ảo hiện tại {fmt(d['size'])}" if d else ""
        self.total_label.configure(text=f"Có thể dọn {fmt(total)}{vhd}")
        self._update_selection()

    # ------------------------------------------------------------ hành động
    def _clean(self):
        items = [self.items[i] for i in sorted(self.checked, key=int)]
        if not items:
            messagebox.showinfo("WSL & Docker", "Hãy tick chọn ít nhất một mục (nhấp vào dòng).")
            return
        fmt = engine.format_size
        lines = "\n".join(f"  • {it['name']}  ({fmt(it['size'])})" for it in items[:15])
        if len(items) > 15:
            lines += f"\n  … và {len(items) - 15} mục khác"
        if messagebox.askyesno("WSL & Docker",
                               f"Xoá {len(items)} mục trong {self.distro.get()}?\n\n{lines}\n\n"
                               "Cache sẽ được tải / tạo lại khi cần.", icon="warning"):
            self.rescan = True
            self.app.run_task("Dọn WSL & Docker", wsl_clean.clean, self.distro.get(), items,
                              steps=True)

    def _compact(self):
        d = self._selected_distro()
        if not d:
            return
        if messagebox.askyesno(
                "Thu gọn ổ ảo", f"Thu gọn ổ ảo của {d['name']} ({engine.format_size(d['size'])})?\n\n"
                "WSL sẽ bị TẮT: mọi container Docker và cửa sổ Linux đang chạy sẽ dừng "
                "(khởi động lại sau đó). Có thể mất vài phút.", icon="warning"):
            self.rescan = True
            self.app.run_task("Thu gọn ổ ảo WSL", system.wsl_compact, d, steps=True)


def run():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)   # chữ sắc nét trên màn hình HiDPI
    except (AttributeError, OSError):
        pass
    App().mainloop()
