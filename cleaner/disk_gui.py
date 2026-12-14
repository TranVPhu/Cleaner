"""Tab "Phân tích ổ đĩa"."""

import os
import shutil
import subprocess
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import disk, system
from .engine import format_size, running_processes

_ON, _OFF = "☑ ", "☐ "
_AGES = {"Mọi thời điểm": 0, "Cũ hơn 1 tháng": 30, "Cũ hơn 3 tháng": 90,
         "Cũ hơn 6 tháng": 180, "Cũ hơn 1 năm": 365}
_LIMIT = 500                            # số dòng tối đa hiện trong một danh sách


def _date(mtime):
    return time.strftime("%d/%m/%Y", time.localtime(mtime)) if mtime else ""


def _reveal(path):
    """Mở Explorer và bôi chọn file / thư mục."""
    subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')


class Sorter:
    """Bấm tiêu đề cột để sắp tăng / giảm dần, bấm lần nữa để đảo chiều."""

    def __init__(self, tree, titles, on_sort=None):
        self.tree, self.titles = tree, titles          # {cột: tiêu đề}
        self.on_sort = on_sort                         # thay cho việc tự đổi chỗ các dòng
        self.keys = {}                                 # iid -> {cột: giá trị để so sánh}
        self.col, self.reverse = None, False
        for col in titles:
            tree.heading(col, command=lambda c=col: self.click(c))

    def click(self, col):
        if col == self.col:
            self.reverse = not self.reverse
        else:                       # cột số / ngày: lớn (mới) trước; cột chữ: A -> Z
            sample = next((k[col] for k in self.keys.values() if col in k), "")
            self.col, self.reverse = col, isinstance(sample, (int, float))
        for c, title in self.titles.items():
            arrow = (" ▼" if self.reverse else " ▲") if c == self.col else ""
            self.tree.heading(c, text=title + arrow)
        (self.on_sort or self.apply)()

    def apply(self, parent=""):
        """Sắp các dòng con của `parent` (và các cấp dưới)."""
        if self.col is None:
            return
        children = self.tree.get_children(parent)
        keyed = sorted((i for i in children if self.col in self.keys.get(i, ())),
                       key=lambda i: self.keys[i][self.col], reverse=self.reverse)
        others = [i for i in children if self.col not in self.keys.get(i, ())]
        for index, iid in enumerate(keyed + others):
            self.tree.move(iid, parent, index)
            self.apply(iid)


def _table(parent, columns, **kw):
    """Treeview có cột co giãn được + thanh cuộn. `columns`: [(cột, tiêu đề, rộng, canh)]."""
    ids = ["#0"] + [c[0] for c in columns[1:]]
    tree = ttk.Treeview(parent, columns=ids[1:], **kw)
    for cid, (_, title, width, anchor) in zip(ids, columns):
        tree.heading(cid, text=title)
        tree.column(cid, width=width, minwidth=60, anchor=anchor, stretch=True)
    ys = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
    xs = ttk.Scrollbar(parent, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
    ys.pack(side="right", fill="y")
    xs.pack(side="bottom", fill="x")
    tree.pack(side="left", fill="both", expand=True)
    return tree, {cid: column[1] for cid, column in zip(ids, columns)}


class CheckTree(ttk.Frame):
    """Treeview có ô tick ở cột đầu. Bấm vào ô (hoặc phím cách) để tick, bấm đúp để mở."""

    def __init__(self, parent, columns, on_change=None, on_open=None, height=8, on_sort=None):
        super().__init__(parent)
        self.on_change, self.on_open = on_change, on_open
        self.checked = set()
        self.tree, titles = _table(self, columns, height=height)
        self.sorter = Sorter(self.tree, titles, on_sort)
        self.texts = {}                 # iid -> chữ (chỉ các dòng tick được)
        self.tree.bind("<Button-1>", self._click)
        self.tree.bind("<space>", lambda e: self.toggle(self.tree.focus()))
        self.tree.bind("<Double-1>", self._double)

    def clear(self):
        self.tree.delete(*self.tree.get_children())
        self.texts.clear()
        self.checked.clear()
        self.sorter.keys.clear()
        self._changed()

    def add(self, iid, text, values=(), parent="", checkable=True, keys=None, **kw):
        self.sorter.keys[iid] = keys or {}
        if checkable:
            self.texts[iid] = text
        self.tree.insert(parent, "end", iid=iid, text=(_OFF if checkable else "") + text,
                         values=values, **kw)

    def remove(self, iid):
        if self.tree.exists(iid):
            self.tree.delete(iid)
        self.texts.pop(iid, None)
        self.checked.discard(iid)
        self.sorter.keys.pop(iid, None)

    def set(self, iid, on):
        if iid not in self.texts:
            return
        (self.checked.add if on else self.checked.discard)(iid)
        self.tree.item(iid, text=(_ON if on else _OFF) + self.texts[iid])

    def set_all(self, on):
        for iid in self.texts:
            self.set(iid, on)
        self._changed()

    def toggle(self, iid):
        if iid in self.texts:
            self.set(iid, iid not in self.checked)
            self._changed()

    def _changed(self):
        if self.on_change:
            self.on_change()

    def _click(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid or self.tree.identify_column(event.x) != "#0":
            return
        box = self.tree.bbox(iid, "#0")
        indent = 20 if self.tree.parent(iid) else 0
        if box and box[0] + indent <= event.x <= box[0] + indent + 44:
            self.toggle(iid)

    def _double(self, event):
        iid = self.tree.identify_row(event.y)
        if iid and self.on_open:
            self.on_open(iid)


class DiskPanel(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.data = None                # ScanData của ổ đang chọn
        self.cancel = threading.Event()
        self.buttons = []               # [(button, cần_admin)]
        self.dirty = False              # vừa xoá / chuyển: cần bỏ các dòng không còn
        self.files, self.dups, self.junk = {}, {}, {}
        self.zfiles, self.zrows, self.zitems = [], {}, {}

        top = ttk.Frame(self)
        top.pack(fill="x", pady=(0, 4))
        ttk.Label(top, text="Ổ đĩa: ").pack(side="left")
        roots = disk.drives()
        self.drive = tk.StringVar(value="D:\\" if "D:\\" in roots else roots[0])
        combo = ttk.Combobox(top, textvariable=self.drive, values=roots, width=5, state="readonly")
        combo.pack(side="left", padx=(0, 6))
        combo.bind("<<ComboboxSelected>>", lambda e: self._drive_changed())
        self.scan_button = self._button(top, "Quét ổ đĩa", self._scan, style="Accent.TButton")
        self.stop_button = ttk.Button(top, text="Dừng", command=self.cancel.set, state="disabled")
        self.stop_button.pack(side="left", padx=(0, 10))
        self.usage = ttk.Label(top, style="Value.TLabel")
        self.usage.pack(side="left")
        self._button(top, "Đổ Thùng rác", self._empty_bin, side="right")
        self.bin_label = ttk.Label(top, style="Muted.TLabel")
        self.bin_label.pack(side="right", padx=(0, 6))

        self.book = ttk.Notebook(self)
        self.book.pack(fill="both", expand=True)
        for title, build in (("Tổng quan", self._build_overview), ("File lớn", self._build_large),
                             ("File trùng", self._build_dups), ("Zalo", self._build_zalo),
                             ("Thư mục dự án", self._build_junk)):
            page = ttk.Frame(self.book, padding=6)
            self.book.add(page, text=f"  {title}  ")
            build(page)
        self._usage()

    # ------------------------------------------------------------ chung
    def _button(self, parent, text, command, side="left", style="TButton", admin=False):
        button = ttk.Button(parent, text=text, command=command, style=style)
        button.pack(side=side, padx=(0, 6) if side == "left" else (6, 0))
        self.buttons.append((button, admin))
        return button

    def _note(self, parent, text):
        label = ttk.Label(parent, text=text, style="Muted.TLabel", justify="left")
        label.pack(fill="x", pady=(0, 4))
        label.bind("<Configure>", lambda e: e.widget.configure(wraplength=max(e.width - 4, 300)))
        return label

    def _bar(self, parent):
        """Thanh nút ở đáy trang: pack trước danh sách để luôn nhìn thấy."""
        row = ttk.Frame(parent)
        row.pack(side="bottom", fill="x", pady=(6, 0))
        info = ttk.Label(row, style="Muted.TLabel")
        info.pack(side="right")
        return row, info

    def set_busy(self, busy):
        for button, needs_admin in self.buttons:
            disabled = busy or (needs_admin and not self.app.admin)
            button.configure(state="disabled" if disabled else "normal")

    def _usage(self):
        try:
            total, _used, free = shutil.disk_usage(self.drive.get())
        except OSError:
            self.usage.configure(text="")
            return
        self.usage.configure(text=f"Trống {format_size(free)} / {format_size(total)}")
        size, count = disk.recycle_bin_info(self.drive.get())
        self.bin_label.configure(text=f"Thùng rác: {format_size(size)} ({count} mục)")

    def _drive_changed(self):
        self.data = None
        for tree in (self.overview, self.large.tree, self.dup.tree, self.project.tree):
            tree.delete(*tree.get_children())
        self.overview_sorter.keys.clear()
        for check in (self.large, self.dup, self.project):
            check.clear()
        self.files, self.dups, self.junk = {}, {}, {}
        self.hints.configure(text="")
        self._usage()

    def _background(self, label, work, done):
        """Chạy `work(progress, cancel)` ở luồng phụ, gọi `done(kết quả)` trên luồng giao diện."""
        if self.app.busy:
            return
        self.cancel.clear()
        self.app._set_busy(True)
        self.stop_button.configure(state="normal")
        self.token = self.app.tracker.start(label)

        def progress(fraction, text):
            self.app.queue.put(("disk", "progress", (fraction, text), None))

        def run():
            try:
                self.app.queue.put(("disk", "done", work(progress, self.cancel), done))
            except disk.Cancelled:
                self.app.queue.put(("disk", "stopped", f"{label}: đã dừng.", None))
            except Exception as e:              # báo mọi lỗi lên giao diện
                self.app.queue.put(("disk", "error", f"{label}: {e}", None))

        threading.Thread(target=run, daemon=True).start()

    def on_message(self, kind, payload, done):
        if kind == "progress":
            self.app.tracker.update(*payload)
            return
        self.stop_button.configure(state="disabled")
        self.app._set_busy(False)
        if kind == "done":
            self.app.tracker.finish(self.token)
            done(payload)
        else:
            self.app.tracker.finish(self.token, False, payload)
            if kind == "error":
                messagebox.showerror("Phân tích ổ đĩa", payload)

    def refresh(self):
        """Gọi sau mỗi tác vụ: bỏ các dòng ứng với file đã xoá / chuyển."""
        self._usage()
        if not self.dirty:
            return
        self.dirty = False
        for tree, store in ((self.large, self.files), (self.dup, self.dups),
                            (self.project, self.junk)):
            for iid, item in list(store.items()):
                if not os.path.exists(item[0]):
                    tree.remove(iid)
                    del store[iid]
            tree._changed()
        for group in self.dup.tree.get_children():
            if len(self.dup.tree.get_children(group)) < 2:
                for iid in self.dup.tree.get_children(group):
                    self.dups.pop(iid, None)
                    self.dup.remove(iid)
                self.dup.tree.delete(group)
        if self.zfiles:
            self.zfiles = [z for z in self.zfiles if os.path.exists(z.path)]
            self._fill_zalo()

    def _need_scan(self):
        if self.data is None:
            messagebox.showinfo("Phân tích ổ đĩa", "Hãy bấm \"Quét ổ đĩa\" trước.")
            return True
        return False

    def _delete(self, items, permanent, note="", title="Xoá file"):
        """items: [(đường dẫn, cỡ)]."""
        if not items:
            messagebox.showinfo(title, "Hãy tick ít nhất một mục.")
            return
        what = (f"XOÁ VĨNH VIỄN {len(items)} mục" if permanent
                else f"Đưa {len(items)} mục vào Thùng rác")
        text = f"{what}, tổng {format_size(sum(s for _, s in items))}?"
        text += "\n\n" + "\n".join(p for p, _ in items[:5])
        if len(items) > 5:
            text += f"\n… và {len(items) - 5} mục khác"
        if permanent:
            text += "\n\nKhông khôi phục lại được."
        if note:
            text += "\n\n" + note
        if messagebox.askyesno(title, text, icon="warning" if permanent else "question"):
            self.dirty = True
            self.app.run_task(title, disk.remove, items, permanent, steps=True)

    def _delete_buttons(self, row, get_items, note=""):
        self._button(row, "Đưa vào Thùng rác", lambda: self._delete(get_items(), False, note))
        self._button(row, "Xoá vĩnh viễn", lambda: self._delete(get_items(), True, note))

    def _empty_bin(self):
        root = self.drive.get()
        size, count = disk.recycle_bin_info(root)
        if not count:
            messagebox.showinfo("Thùng rác", "Thùng rác của ổ này đang trống.")
        elif messagebox.askyesno("Thùng rác", f"Đổ Thùng rác ổ {root}: {count} mục, "
                                 f"{format_size(size)}?\n\nKhông khôi phục lại được.",
                                 icon="warning"):
            self.app.run_task("Đổ Thùng rác", disk.empty_recycle_bin, root, steps=True)

    # ------------------------------------------------------------ tổng quan
    def _build_overview(self, page):
        bottom = ttk.Frame(page)
        bottom.pack(side="bottom", fill="x", pady=(6, 0))
        self.hints = self._note(bottom, "")
        row = ttk.Frame(bottom)
        row.pack(fill="x")
        self._button(row, "Mở trong Explorer", self._open_folder)
        self._button(row, "Nén ổ ảo Docker", self._docker_compact, admin=True)
        ttk.Label(row, text="Bấm mũi tên để mở thư mục con.", style="Muted.TLabel").pack(side="right")

        self.overview, titles = _table(
            page, (("name", "Thư mục", 520, "w"), ("size", "Dung lượng", 110, "e"),
                   ("share", "Tỉ lệ", 190, "w"), ("files", "Số file", 90, "e")), height=8)
        self.overview_sorter = Sorter(self.overview, titles)
        self.overview.bind("<<TreeviewOpen>>", lambda e: self._expand(self.overview.focus()))

    def _scan(self):
        self._drive_changed()
        root = self.drive.get()
        self._background("Quét ổ đĩa", lambda p, c: disk.scan(root, p, c), self._scanned)

    def _scanned(self, data):
        self.data = data
        self._add_folders("", data.root)
        self.overview_sorter.apply()
        self._fill_large()
        self._find_junk()
        self._usage()

        iso = [f for f in disk.large_files(data, 500 * disk.MB, "Bộ cài / ảnh đĩa")
               if f[0].lower().endswith(".iso")]
        vhd = disk.large_files(data, disk.MB * 1024, "Ổ ảo")
        hints = []
        if self.junk:
            hints.append(f"• Thư mục dự án tạo lại được: {format_size(sum(j[1] for j in self.junk.values()))}"
                         " (mục \"Thư mục dự án\").")
        if iso:
            hints.append(f"• {len(iso)} file .iso (ảnh cài đặt) lớn: {format_size(sum(f[1] for f in iso))}"
                         " - cài xong thì thường xoá được (mục \"File lớn\").")
        for path, size, _ in vhd:
            if os.path.basename(path).lower() == "docker_data.vhdx":
                hints.append(f"• Ổ ảo Docker: {format_size(size)} - đừng xoá, hãy dọn ở tab "
                             "\"WSL & Docker\" rồi bấm \"Nén ổ ảo Docker\".")
        hints.append("• Xem thêm mục \"Zalo\" và \"File trùng\".")
        if data.errors:
            hints.append(f"• {data.errors} thư mục/file không đọc được (không có quyền).")
        self.hints.configure(text="\n".join(hints))

    def _add_folders(self, parent, folder):
        subdirs, files = self.data.dirs[folder]
        total = self.data.sizes[self.data.root][0] or 1
        rows = [(d, *self.data.sizes[d], True) for d in subdirs]
        rows += [(os.path.join(folder, n), s, 1, False) for n, s, _ in files if s >= 50 * disk.MB]
        for path, size, count, is_dir in sorted(rows, key=lambda r: -r[1])[:100]:
            if size < disk.MB:
                continue
            share = size / total
            self.overview.insert(parent, "end", iid=path, text=os.path.basename(path),
                                 values=(format_size(size),
                                         f"{'█' * round(share * 20)} {share:.0%}",
                                         f"{count:,}" if is_dir else ""))
            self.overview_sorter.keys[path] = {"#0": os.path.basename(path).lower(), "size": size,
                                               "share": size, "files": count if is_dir else 0}
            if is_dir and (self.data.dirs[path][0] or self.data.dirs[path][1]):
                self.overview.insert(path, "end", iid=path + "|", text="…")

    def _expand(self, iid):
        if self.data and self.overview.exists(iid + "|"):
            self.overview.delete(iid + "|")
            self._add_folders(iid, iid)
            self.overview_sorter.apply(iid)

    def _open_folder(self):
        iid = self.overview.focus()
        if iid and not iid.endswith("|"):
            _reveal(iid)

    def _docker_compact(self):
        if self._need_scan():
            return
        found = [p for p, _, _ in disk.large_files(self.data, disk.MB, "Ổ ảo")
                 if os.path.basename(p).lower() == "docker_data.vhdx"]
        if not found:
            messagebox.showinfo("Docker", "Không thấy docker_data.vhdx trên ổ này.")
            return
        if "docker desktop.exe" in running_processes():
            messagebox.showinfo("Docker", "Hãy thoát Docker Desktop trước "
                                "(chuột phải biểu tượng ở khay hệ thống → Quit).")
            return
        if messagebox.askyesno("Nén ổ ảo Docker", f"Nén {found[0]}?\n\nWSL sẽ bị tắt (mọi cửa sổ "
                               "Linux đang mở sẽ dừng). Image và dữ liệu giữ nguyên. "
                               "Có thể mất vài phút."):
            self.app.run_task("Nén ổ ảo Docker", system.docker_compact, found[0], steps=True)

    # ------------------------------------------------------------ file lớn
    def _build_large(self, page):
        head = ttk.Frame(page)
        head.pack(fill="x", pady=(0, 4))
        ttk.Label(head, text="Từ ").pack(side="left")
        self.min_large = tk.StringVar(value="100")
        ttk.Spinbox(head, from_=10, to=10000, increment=50, width=6,
                    textvariable=self.min_large).pack(side="left")
        ttk.Label(head, text=" MB   Loại: ").pack(side="left")
        self.kind = tk.StringVar(value=disk.KINDS[0])
        combo = ttk.Combobox(head, textvariable=self.kind, values=disk.KINDS, width=18,
                             state="readonly")
        combo.pack(side="left", padx=(0, 6))
        combo.bind("<<ComboboxSelected>>", lambda e: self._fill_large())
        self._button(head, "Lọc", self._fill_large)

        row, info = self._bar(page)
        self.large = CheckTree(page, (("name", "Tên file", 260, "w"), ("size", "Dung lượng", 90, "e"),
                                      ("date", "Sửa lần cuối", 100, "center"),
                                      ("folder", "Thư mục", 430, "w")),
                               on_change=lambda: self._count(info, self.large, self.files),
                               on_open=lambda iid: _reveal(self.files[iid][0]))
        self.large.pack(fill="both", expand=True)
        self._delete_buttons(row, lambda: self._picked(self.large, self.files))
        self._button(row, "Chuyển sang nơi khác…", self._move)

    def _count(self, label, tree, store):
        size = sum(store[i][1] for i in tree.checked if i in store)
        label.configure(text=f"Đã tick {len(tree.checked)} · {format_size(size)}" if tree.checked else "")

    def _picked(self, tree, store):
        return [(store[i][0], store[i][1]) for i in tree.texts if i in tree.checked]

    def _fill_large(self):
        if self.data is None:
            return
        try:
            minimum = max(int(self.min_large.get()), 1) * disk.MB
        except ValueError:
            minimum = 100 * disk.MB
        self.large.clear()
        self.files = {}
        for i, (path, size, mtime) in enumerate(
                disk.large_files(self.data, minimum, self.kind.get(), _LIMIT)):
            if not os.path.exists(path):
                continue
            iid = f"f{i}"
            self.files[iid] = (path, size)
            name, folder = os.path.basename(path), os.path.dirname(path)
            self.large.add(iid, name, (format_size(size), _date(mtime), folder),
                           keys={"#0": name.lower(), "size": size, "date": mtime,
                                 "folder": folder.lower()})
        self.large.sorter.apply()

    def _move(self):
        items = self._picked(self.large, self.files)
        if not items:
            messagebox.showinfo("Chuyển file", "Hãy tick ít nhất một file.")
            return
        dest = filedialog.askdirectory(title="Chuyển các file đã tick tới", mustexist=True)
        if not dest:
            return
        if messagebox.askyesno("Chuyển file", f"Chuyển {len(items)} file "
                               f"({format_size(sum(s for _, s in items))}) sang:\n{dest}?"):
            self.dirty = True
            self.app.run_task("Chuyển file", disk.move, items, os.path.normpath(dest), steps=True)

    # ------------------------------------------------------------ file trùng
    def _build_dups(self, page):
        head = ttk.Frame(page)
        head.pack(fill="x", pady=(0, 4))
        ttk.Label(head, text="Từ ").pack(side="left")
        self.min_dup = tk.StringVar(value="5")
        ttk.Spinbox(head, from_=1, to=1000, width=5, textvariable=self.min_dup).pack(side="left")
        ttk.Label(head, text=" MB   ").pack(side="left")
        self.include_code = tk.BooleanVar()
        ttk.Checkbutton(head, text="Cả thư mục lập trình (dễ làm hỏng dự án)",
                        variable=self.include_code).pack(side="left", padx=(0, 8))
        self._button(head, "Tìm file trùng", self._find_dups, style="Accent.TButton")
        self._note(page, "So sánh nội dung, không chỉ tên. Bỏ qua thư mục hệ thống và dữ liệu Zalo. "
                         "Mỗi nhóm luôn phải giữ lại ít nhất một bản. \"Tự tick\" chỉ chọn video, ảnh, tài "
                         "liệu, nhạc, file nén và .iso; file khác hãy tự xem rồi tick.")
        row, info = self._bar(page)
        self.dup = CheckTree(page, (("name", "File", 620, "w"), ("size", "Dung lượng", 100, "e"),
                                    ("date", "Sửa lần cuối", 100, "center")),
                             on_change=lambda: self._count(info, self.dup, self.dups),
                             on_open=lambda iid: iid in self.dups and _reveal(self.dups[iid][0]))
        self.dup.pack(fill="both", expand=True)
        self._button(row, "Tự tick bản thừa", self._pick_extra)
        self._button(row, "Bỏ tick", lambda: self.dup.set_all(False))
        self._delete_buttons(row, self._picked_dups)

    def _find_dups(self):
        if self._need_scan():
            return
        try:
            minimum = max(int(self.min_dup.get()), 1) * disk.MB
        except ValueError:
            minimum = 5 * disk.MB
        data, code = self.data, self.include_code.get()
        self._background("Tìm file trùng",
                         lambda p, c: disk.find_duplicates(data, minimum, code, p, c),
                         self._show_dups)

    def _show_dups(self, groups):
        self.dup.clear()
        self.dups = {}
        wasted = sum(s * (len(v) - 1) for s, v in groups)
        for g, (size, items) in enumerate(groups[:_LIMIT]):
            gid = f"g{g}"
            self.dup.add(gid, f"{os.path.basename(items[0][0])}  —  {len(items)} bản",
                         (f"thừa {format_size(size * (len(items) - 1))}", ""),
                         checkable=False, open=True,
                         keys={"#0": os.path.basename(items[0][0]).lower(),
                               "size": size * (len(items) - 1), "date": max(m for _, m in items)})
            for i, (path, mtime) in enumerate(items):
                iid = f"{gid}_{i}"
                self.dups[iid] = (path, size)
                self.dup.add(iid, path, (format_size(size), _date(mtime)), parent=gid,
                             keys={"#0": path.lower(), "size": size, "date": mtime})
        self.dup.sorter.apply()
        self.app.status.configure(text=f"Tìm thấy {len(groups)} nhóm trùng, "
                                       f"có thể giải phóng {format_size(wasted)}.")

    def _pick_extra(self):
        for group in self.dup.tree.get_children():
            children = self.dup.tree.get_children(group)
            # giữ bản đầu tiên lúc tìm thấy, không phụ thuộc cách đang sắp xếp
            keep = min(children, key=lambda i: int(i.split("_")[1]))
            for iid in children:
                self.dup.set(iid, iid != keep and disk.safe_to_pick(self.dups[iid][0]))
        self.dup._changed()

    def _picked_dups(self):
        for group in self.dup.tree.get_children():
            children = self.dup.tree.get_children(group)
            kept = [i for i in children if i not in self.dup.checked and os.path.exists(self.dups[i][0])]
            if not kept and any(i in self.dup.checked for i in children):
                self.dup.tree.see(group)
                self.dup.tree.selection_set(group)
                messagebox.showwarning("File trùng", "Có nhóm bị tick hết mọi bản.\n"
                                       "Hãy bỏ tick một bản muốn giữ.")
                return []
        return self._picked(self.dup, self.dups)

    # ------------------------------------------------------------ Zalo
    def _build_zalo(self, page):
        head = ttk.Frame(page)
        head.pack(fill="x", pady=(0, 4))
        ttk.Label(head, text="Thư mục: ").pack(side="left")
        self.zalo_dir = tk.StringVar(value=disk.find_zalo())
        ttk.Entry(head, textvariable=self.zalo_dir, width=34).pack(side="left", padx=(0, 4))
        self._button(head, "Chọn…", self._pick_zalo)
        self.age = tk.StringVar(value="Cũ hơn 6 tháng")
        combo = ttk.Combobox(head, textvariable=self.age, values=list(_AGES), width=17,
                             state="readonly")
        combo.pack(side="left", padx=(0, 6))
        combo.bind("<<ComboboxSelected>>", lambda e: self._fill_zalo())
        self._button(head, "Phân tích Zalo", self._scan_zalo, style="Accent.TButton")
        self._note(page, "Lịch sử chat (thư mục message) không bị đụng tới. \"Bộ nhớ đệm\" xoá an toàn. "
                         "Các mục còn lại là ảnh, video, file thật trong tin nhắn: xoá rồi thì Zalo "
                         "không mở được nữa, file cũ thường không tải lại được. Thoát Zalo trước khi xoá.")

        row, info = self._bar(page)
        panes = ttk.PanedWindow(page, orient="vertical")
        panes.pack(fill="both", expand=True)

        self.zgroups = CheckTree(panes, (("name", "Nhóm / loại", 560, "w"),
                                         ("count", "Số file", 90, "e"), ("size", "Dung lượng", 110, "e"),
                                         ("all", "Tổng (mọi thời điểm)", 150, "e")),
                                 on_change=lambda: self._count_zalo(info), height=7)
        self.zgroups.tree.bind("<<TreeviewSelect>>", lambda e: self._fill_zalo_files())
        panes.add(self.zgroups, weight=3)

        lower = ttk.Frame(panes)
        bar = ttk.Frame(lower)
        bar.pack(side="bottom", fill="x", pady=(4, 0))
        self.zdetail = CheckTree(lower, (("name", "File trong dòng đang chọn", 560, "w"),
                                         ("size", "Dung lượng", 100, "e"), ("date", "Ngày", 100, "center")),
                                 on_open=lambda iid: self._preview(iid), height=4,
                                 on_sort=self._fill_zalo_files)
        self.zdetail.pack(fill="both", expand=True)
        self._button(bar, "Xem thử", lambda: self._preview(self.zdetail.tree.focus()))
        self._button(bar, "Xoá file đã tick (Thùng rác)", self._delete_zfiles)
        panes.add(lower, weight=2)

        self._button(row, "Đưa nhóm đã tick vào Thùng rác", lambda: self._delete_zalo(False))
        self._button(row, "Xoá vĩnh viễn nhóm đã tick", lambda: self._delete_zalo(True))

    def _pick_zalo(self):
        folder = filedialog.askdirectory(title="Thư mục dữ liệu Zalo (có thư mục con 'media')",
                                         mustexist=True)
        if folder:
            self.zalo_dir.set(os.path.normpath(folder))

    def _scan_zalo(self):
        folder = self.zalo_dir.get()
        self._background("Phân tích Zalo", lambda p, c: disk.zalo_scan(folder, p, c),
                         self._zalo_done)

    def _zalo_done(self, files):
        self.zfiles = files
        self._fill_zalo()

    def _old_enough(self):
        days = _AGES[self.age.get()]
        limit = time.time() - days * 86400
        return (lambda z: z.mtime < limit) if days else (lambda z: True)

    def _fill_zalo(self):
        old = self._old_enough()
        checked = {self.zrows[i][0] for i in self.zgroups.checked if i in self.zrows}
        rows = {}                       # (nhóm, loại) -> [các file đủ cũ, tổng cỡ]
        for z in self.zfiles:
            row = rows.setdefault((z.group, z.kind), [[], 0])
            row[1] += z.size
            if old(z):
                row[0].append(z)
        self.zgroups.clear()
        self.zdetail.clear()
        self.zrows = {}
        order = sorted(rows.items(), key=lambda kv: -sum(z.size for z in kv[1][0]))
        for i, (key, (files, total)) in enumerate(order):
            iid = f"z{i}"
            self.zrows[iid] = (key, files)
            self.zgroups.add(iid, f"{key[0]}  ·  {key[1]}",
                             (f"{len(files):,}", format_size(sum(z.size for z in files)),
                              format_size(total)),
                             keys={"#0": f"{key[0]} {key[1]}".lower(), "count": len(files),
                                   "size": sum(z.size for z in files), "all": total})
            if key in checked:
                self.zgroups.set(iid, True)
        self.zgroups.sorter.apply()
        self.zgroups._changed()

    def _zalo_selection(self):
        return [z for i in self.zgroups.texts if i in self.zgroups.checked for z in self.zrows[i][1]]

    def _count_zalo(self, label):
        files = self._zalo_selection()
        label.configure(text=f"Đã tick {len(files):,} file · {format_size(sum(z.size for z in files))}"
                        if files else "")

    def _fill_zalo_files(self):
        selected = self.zgroups.tree.selection()
        ticked = {self.zitems[i].path for i in self.zdetail.checked if i in self.zitems}
        self.zdetail.clear()
        self.zitems = {}
        if not selected or selected[0] not in self.zrows:
            return
        # sắp cả nhóm rồi mới cắt bớt, để "cũ nhất" là cũ nhất thật chứ không chỉ trong 500 file to
        by = {"#0": lambda z: os.path.basename(z.path).lower(), "size": lambda z: z.size,
              "date": lambda z: z.mtime}
        order = self.zdetail.sorter
        files = sorted(self.zrows[selected[0]][1], key=by[order.col or "size"],
                       reverse=order.reverse if order.col else True)[:_LIMIT]
        for i, z in enumerate(files):
            iid = f"d{i}"
            self.zitems[iid] = z
            name = os.path.basename(z.path)
            self.zdetail.add(iid, f"{z.kind} - {name}", (format_size(z.size), _date(z.mtime)),
                             keys={"#0": name.lower(), "size": z.size, "date": z.mtime})
            if z.path in ticked:
                self.zdetail.set(iid, True)

    def _preview(self, iid):
        if iid not in self.zitems:
            return
        item = self.zitems[iid]
        self._background("Xem thử", lambda p, c: disk.zalo_preview(item, p), lambda _path: None)

    def _zalo_closed(self):
        if disk.zalo_running():
            messagebox.showwarning("Zalo", "Hãy thoát Zalo trước (chuột phải biểu tượng ở khay "
                                   "hệ thống → Thoát).")
            return False
        return True

    def _delete_zfiles(self):
        items = [(self.zitems[i].path, self.zitems[i].size) for i in self.zdetail.texts
                 if i in self.zdetail.checked]
        if not items or self._zalo_closed():
            self._delete(items, False, title="Xoá dữ liệu Zalo")

    def _delete_zalo(self, permanent):
        files = self._zalo_selection()
        if files and not self._zalo_closed():
            return
        real = any(not z.group.startswith("Bộ nhớ đệm") for z in files)
        self._delete([(z.path, z.size) for z in files], permanent,
                     "Ảnh / video / file trong tin nhắn sẽ KHÔNG mở lại được trong Zalo." if real else "",
                     title="Xoá dữ liệu Zalo")

    # ------------------------------------------------------------ thư mục dự án
    def _build_junk(self, page):
        self._note(page, "Chỉ liệt kê thư mục có file dự án bên cạnh chứng tỏ tạo lại được (package.json, "
                         "pubspec.yaml, *.csproj…). Xoá không mất mã nguồn; lần chạy sau phải cài / build "
                         "lại (cần mạng). Mục có dấu ⚠ thì xem ghi chú trước khi xoá.")
        row, info = self._bar(page)
        self.project = CheckTree(page, (("name", "Thư mục", 430, "w"), ("kind", "Loại", 140, "w"),
                                        ("size", "Dung lượng", 90, "e"),
                                        ("date", "Dự án sửa lần cuối", 120, "center"),
                                        ("note", "Ghi chú", 260, "w")),
                                 on_change=lambda: self._count(info, self.project, self.junk),
                                 on_open=lambda iid: _reveal(self.junk[iid][0]))
        self.project.pack(fill="both", expand=True)
        self._button(row, "Tick dự án cũ hơn 3 tháng", self._pick_old)
        self._button(row, "Bỏ tick", lambda: self.project.set_all(False))
        items = lambda: self._picked(self.project, self.junk)
        self._button(row, "Xoá vĩnh viễn", lambda: self._delete(items(), True, title="Xoá thư mục dự án"))
        self._button(row, "Đưa vào Thùng rác",
                     lambda: self._delete(items(), False, title="Xoá thư mục dự án"))

    def _find_junk(self):
        self.project.clear()
        self.junk = {}
        for i, j in enumerate(disk.project_junk(self.data)[:_LIMIT]):
            iid = f"j{i}"
            self.junk[iid] = (j.path, j.size, j.mtime, j.safe)
            self.project.add(iid, os.path.relpath(j.path, self.data.root),
                             (j.label, format_size(j.size), _date(j.mtime),
                              ("" if j.safe else "⚠ ") + j.note),
                             keys={"#0": os.path.relpath(j.path, self.data.root).lower(),
                                   "kind": j.label.lower(), "size": j.size, "date": j.mtime,
                                   "note": j.note.lower()})
        self.project.sorter.apply()

    def _pick_old(self):
        limit = time.time() - 90 * 86400
        for iid, (_path, _size, mtime, safe) in self.junk.items():
            self.project.set(iid, safe and mtime < limit)
        self.project._changed()
