"""Phân tích ổ đĩa: thư mục/file lớn, file trùng, dữ liệu Zalo, thư mục dự án tạo lại được.

Mọi hàm quét chỉ đọc. Xoá chỉ xảy ra qua `remove()` với đúng danh sách người dùng đã chọn.
"""

import ctypes
import hashlib
import json
import os
import shutil
import stat
import tempfile
import time
import zipfile
from collections import namedtuple
from ctypes import wintypes

from .engine import format_size, running_processes
from .system import ticking

_REPARSE = 0x400                        # junction / symlink / file đám mây: không đi vào
MB = 1 << 20


class Cancelled(Exception):
    pass


def _check(cancel):
    if cancel is not None and cancel.is_set():
        raise Cancelled()


def _long(path):
    path = os.path.abspath(path)
    return path if path.startswith("\\\\") else "\\\\?\\" + path


# ---------------------------------------------------------------- ổ đĩa, thùng rác

def drives() -> list:
    """Các ổ cứng cố định, ví dụ ['C:\\\\', 'D:\\\\']."""
    k = ctypes.windll.kernel32
    mask = k.GetLogicalDrives()
    roots = [f"{chr(65 + i)}:\\" for i in range(26) if mask >> i & 1]
    return [r for r in roots if k.GetDriveTypeW(r) == 3]


class _RBINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_int64),
                ("i64NumItems", ctypes.c_int64)]


def recycle_bin_info(root):
    """(dung lượng, số mục) của Thùng rác trên một ổ."""
    info = _RBINFO(cbSize=ctypes.sizeof(_RBINFO))
    if ctypes.windll.shell32.SHQueryRecycleBinW(root, ctypes.byref(info)) != 0:
        return 0, 0
    return info.i64Size, info.i64NumItems


def empty_recycle_bin(root, progress=None) -> str:
    size, count = recycle_bin_info(root)
    if not count:
        return "Thùng rác đang trống."
    # không hỏi lại, không hiện tiến trình, không phát âm thanh
    def tick():                             # đếm số mục còn lại để ra %
        left = recycle_bin_info(root)[1]
        if progress:
            progress(max(count - left, 0), count, f"còn {left:,} mục")

    if progress:
        progress(0, count, f"{count:,} mục")
    with ticking(tick):
        code = ctypes.windll.shell32.SHEmptyRecycleBinW(None, root, 0x7)
    if code != 0:
        raise RuntimeError(f"Không đổ được Thùng rác (mã {code & 0xffffffff:#x}).")
    return f"Đã đổ Thùng rác ổ {root}: {count} mục, {format_size(size)}."


# ---------------------------------------------------------------- quét ổ

class ScanData:
    """dirs[đường dẫn] = (danh sách thư mục con, [(tên, cỡ, mtime)]); sizes[đường dẫn] = [cỡ, số file]."""

    def __init__(self, root):
        self.root, self.dirs, self.sizes, self.errors = root, {}, {}, 0

    def files(self):
        for folder, (_, files) in self.dirs.items():
            for name, size, mtime in files:
                yield os.path.join(folder, name), size, mtime


_COUNTS = os.path.join(os.environ.get("LOCALAPPDATA", "."), "Phu_Don_Rac", "scan_counts.json")


def _last_counts():
    """{ổ: số file của lần quét trước} - để ước lượng % chính xác hơn."""
    try:
        with open(_COUNTS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _remember_count(root, count):
    try:
        os.makedirs(os.path.dirname(_COUNTS), exist_ok=True)
        counts = {**_last_counts(), root: count}
        with open(_COUNTS, "w", encoding="utf-8") as f:
            json.dump(counts, f)
    except OSError:
        pass


def scan(root, progress=None, cancel=None) -> ScanData:
    data = ScanData(root)
    used = shutil.disk_usage(root).used or 1        # ước lượng %: đã đếm / đã dùng trên ổ
    expected = _last_counts().get(root)             # lần sau: theo số file, đều hơn
    stack, order, count, last, counted = [root], [], 0, 0.0, 0
    while stack:
        _check(cancel)
        folder = stack.pop()
        subdirs, files = [], []
        try:
            with os.scandir(folder) as entries:
                for e in entries:
                    try:
                        st = e.stat(follow_symlinks=False)
                        if st.st_file_attributes & _REPARSE:
                            continue
                        if e.is_dir(follow_symlinks=False):
                            subdirs.append(e.path)
                        else:
                            files.append((e.name, st.st_size, st.st_mtime))
                    except OSError:
                        data.errors += 1
        except OSError:
            data.errors += 1
        data.dirs[folder] = (subdirs, files)
        order.append(folder)
        stack.extend(subdirs)
        count += len(files)
        counted += sum(f[1] for f in files)
        if progress and time.time() - last > 0.3:
            last = time.time()
            progress(min(count / expected if expected else counted / used, 0.99), f"{count:,} file - {folder[:70]}")
    _remember_count(root, count)
    for folder in reversed(order):              # con luôn nằm sau cha
        subdirs, files = data.dirs[folder]
        data.sizes[folder] = [
            sum(f[1] for f in files) + sum(data.sizes[d][0] for d in subdirs),
            len(files) + sum(data.sizes[d][1] for d in subdirs)]
    return data


# ---------------------------------------------------------------- file lớn

_KINDS = {
    "Video": ".mp4 .mkv .avi .mov .wmv .flv .webm .m4v .mpg .ts",
    "Ảnh": ".jpg .jpeg .png .heic .raw .cr2 .nef .dng .psd .bmp .tif .jxl",
    "Nén": ".zip .rar .7z .tar .gz .xz",
    "Bộ cài / ảnh đĩa": ".iso .img .exe .msi .apk .msix",
    "Ổ ảo": ".vhdx .vhd .vmdk .vdi .qcow2",
    "Tài liệu": ".pdf .doc .docx .ppt .pptx .xls .xlsx .onepkg",
    "Âm thanh": ".mp3 .wav .flac .m4a .ogg",
}
_EXT_KIND = {ext: kind for kind, exts in _KINDS.items() for ext in exts.split()}
KINDS = ["Tất cả", *_KINDS, "Khác"]


def kind_of(path):
    return _EXT_KIND.get(os.path.splitext(path)[1].lower(), "Khác")


_PERSONAL = {"Video", "Ảnh", "Nén", "Tài liệu", "Âm thanh"}


def safe_to_pick(path):
    """Bản trùng được phép tự tick: nội dung cá nhân, không phải file chương trình / mô hình."""
    return kind_of(path) in _PERSONAL or path.lower().endswith(".iso")


def large_files(data, min_size, kind="Tất cả", limit=500) -> list:
    found = [(p, s, m) for p, s, m in data.files()
             if s >= min_size and (kind == "Tất cả" or kind_of(p) == kind)]
    return sorted(found, key=lambda f: -f[1])[:limit]


# ---------------------------------------------------------------- file trùng

# trùng lặp trong các thư mục này là bình thường (thư viện, SDK, kết quả build) - xoá là hỏng
_CODE_DIRS = {"node_modules", ".git", "venv", ".venv", "site-packages", "__pycache__", ".dart_tool",
              "build", "dist", "bin", "obj", "lib", "sdk", "androidcache", "target", ".gradle"}
_NEVER_DIRS = {"$recycle.bin", "system volume information", "windows", "program files",
               "program files (x86)", "programdata", "appdata", "zalo data", "zalodata"}


def _skip_for_duplicates(folder, files, include_code):
    name = os.path.basename(folder).lower()
    if name in _NEVER_DIRS:
        return True
    return not include_code and (name in _CODE_DIRS or any(f[0] == "pyvenv.cfg" for f in files))


def _digest(path, size, full, cancel, on_bytes=None):
    h = hashlib.blake2b(digest_size=20)
    with open(_long(path), "rb") as f:
        if full:
            while chunk := f.read(4 * MB):
                _check(cancel)
                h.update(chunk)
                if on_bytes:
                    on_bytes(len(chunk))
        else:
            h.update(f.read(65536))
            if size > 131072:
                f.seek(-65536, os.SEEK_END)
                h.update(f.read(65536))
    return h.digest()


def find_duplicates(data, min_size, include_code=False, progress=None, cancel=None) -> list:
    """[(cỡ, [(đường dẫn, mtime)])], nhóm tốn chỗ nhất trước; bản nên giữ đứng đầu mỗi nhóm."""
    by_size, stack = {}, [data.root]
    while stack:
        folder = stack.pop()
        subdirs, files = data.dirs[folder]
        if folder != data.root and _skip_for_duplicates(folder, files, include_code):
            continue
        stack.extend(subdirs)
        for name, size, mtime in files:
            if size >= min_size:
                by_size.setdefault(size, []).append((os.path.join(folder, name), mtime))

    candidates = []                             # trùng cỡ + trùng 64 KB đầu và cuối
    sizes = [(s, v) for s, v in by_size.items() if len(v) > 1]
    for i, (size, items) in enumerate(sizes):
        _check(cancel)
        if progress and i % 50 == 0:
            progress(0.2 * i / len(sizes), f"so sánh nhanh {i}/{len(sizes)} nhóm cùng kích thước")
        heads, seen = {}, set()
        for path, mtime in items:
            try:
                st = os.stat(_long(path))
                if st.st_ino and (st.st_dev, st.st_ino) in seen:    # hardlink: xoá không lợi gì
                    continue
                seen.add((st.st_dev, st.st_ino))
                heads.setdefault(_digest(path, size, False, cancel), []).append((path, mtime))
            except OSError:
                continue
        candidates += [(size, v) for v in heads.values() if len(v) > 1]

    total = sum(size * len(v) for size, v in candidates) or 1
    done, last = [0], [0.0]

    def on_bytes(n):
        done[0] += n
        if progress and time.time() - last[0] > 0.3:
            last[0] = time.time()
            progress(0.2 + 0.8 * min(done[0] / total, 1.0),
                     f"so toàn bộ nội dung {format_size(done[0])} / {format_size(total)}")

    groups = []
    for size, items in candidates:
        full = {}
        for path, mtime in items:
            try:
                full.setdefault(_digest(path, size, True, cancel, on_bytes), []).append((path, mtime))
            except OSError:
                continue
        for same in full.values():
            if len(same) > 1:
                same.sort(key=lambda f: (f[0].count(os.sep), f[1], len(f[0])))
                groups.append((size, same))
    return sorted(groups, key=lambda g: -g[0] * (len(g[1]) - 1))


# ---------------------------------------------------------------- thư mục dự án tạo lại được

Junk = namedtuple("Junk", "path label size mtime note safe")

_SKIP_PROJECT = {"$recycle.bin", "windows", "program files", "program files (x86)", "appdata",
                 "sdk", "pub_cache", "gradle_home", "site-packages", ".git"}


def project_junk(data) -> list:
    """Chỉ nhận thư mục khi cạnh nó có file dự án chứng tỏ tạo lại được."""
    found, stack = [], [data.root]
    while stack:
        folder = stack.pop()
        subdirs, files = data.dirs[folder]
        names = {f[0].lower() for f in files}
        if os.path.basename(folder).lower() == "bin" and "flutter.bat" in names:
            continue
        node, flutter = "package.json" in names, "pubspec.yaml" in names
        gradle = bool(names & {"build.gradle", "build.gradle.kts"})
        dotnet = any(n.endswith((".csproj", ".vcxproj")) for n in names)
        pyinstaller = any(n.endswith(".spec") for n in names)
        newest = max((f[2] for f in files), default=0)
        for sub in subdirs:
            name = os.path.basename(sub).lower()
            inner = {f[0].lower() for f in data.dirs[sub][1]}
            label, note, safe = None, "", True
            if name == "node_modules" and node:
                label, note = "Thư viện Node", "tạo lại: npm install"
            elif "pyvenv.cfg" in inner:
                safe = bool(names & {"requirements.txt", "pyproject.toml"})
                label = "Môi trường Python"
                note = ("tạo lại: python -m venv + pip install" if safe
                        else "không có requirements.txt")
            elif name in ("build", ".dart_tool") and flutter:
                label, note = "Flutter", "tạo lại khi build"
            elif name == ".next" and node:
                label, note = "Next.js", "tạo lại khi build"
            elif name in ("build", "dist") and node:
                label, note, safe = "Kết quả build Node", "kiểm tra không có file cần giữ", False
            elif name == "build" and gradle:
                label, note = "Gradle", "tạo lại khi build"
            elif name == "build" and pyinstaller:
                label, note = "PyInstaller", "file tạm khi đóng gói"
            elif name == "target" and names & {"cargo.toml", "pom.xml"}:
                label, note = "Rust / Maven", "tạo lại khi build"
            elif name in ("bin", "obj") and dotnet:
                label, note = ".NET / C++", "tạo lại khi build"
            if label:
                size = data.sizes[sub][0]
                if size >= 10 * MB:
                    found.append(Junk(sub, label, size, newest, note, safe))
            elif name not in _SKIP_PROJECT:
                stack.append(sub)
    return sorted(found, key=lambda j: -j.size)


# ---------------------------------------------------------------- Zalo

ZFile = namedtuple("ZFile", "path size mtime group kind key")

_ZALO_CACHE = {"cache", "temp", "update", "richthumb", "zinstant", "sticker"}
ZALO_GROUPS = {"cache": "Bộ nhớ đệm (xoá an toàn)", "resource": "Ảnh / file trong tin nhắn",
               "picture": "Ảnh", "video": "Video", "filenoise": "File đã tải về",
               "file": "File đã tải về"}
_XOR = 0x93                             # Zalo PC xáo mọi byte của một số file đính kèm
_MAGIC = ((b"\xff\xd8\xff", 0, "Ảnh", ".jpg"), (b"\x89PNG", 0, "Ảnh", ".png"),
          (b"GIF8", 0, "Ảnh", ".gif"), (b"\xff\x0a", 0, "Ảnh", ".jxl"), (b"JXL ", 4, "Ảnh", ".jxl"),
          (b"ftyp", 4, "Video", ".mp4"), (b"%PDF", 0, "PDF", ".pdf"),
          (b"PK\x03\x04", 0, "Word / Excel / ZIP", ".zip"),
          (b"\xd0\xcf\x11\xe0", 0, "Word / Excel cũ", ".doc"), (b"Rar!", 0, "RAR", ".rar"),
          (b"7z\xbc\xaf", 0, "7z", ".7z"))


def _sniff(head):
    """(loại, đuôi, khoá XOR) theo vài byte đầu."""
    for key in (0, _XOR):
        data = bytes(b ^ key for b in head)
        for magic, offset, kind, ext in _MAGIC:
            if data[offset:offset + len(magic)] == magic:
                return kind, ext, key
    return "Khác", "", 0


def find_zalo() -> str:
    candidates = [os.path.join(d, n) for d in drives() for n in ("Zalo Data", "ZaloData")]
    candidates.append(os.path.join(os.environ.get("APPDATA", ""), "ZaloData"))
    return next((c for c in candidates if os.path.isdir(os.path.join(c, "media"))), "")


def zalo_scan(folder, progress=None, cancel=None) -> list:
    """Chỉ đọc thư mục `media`; thư mục `message` (lịch sử chat) không bao giờ được liệt kê."""
    media = os.path.join(folder, "media")
    if not os.path.isdir(media):
        raise RuntimeError("Không thấy thư mục 'media' - hãy chọn đúng thư mục dữ liệu Zalo.")
    if progress:
        progress(0.0, "đang đếm file")
    total = sum(len(files) for _, _, files in os.walk(media)) or 1
    result, last, seen = [], 0.0, 0
    for base, _, files in os.walk(media):
        _check(cancel)
        seen += len(files)
        parts = [p.lower() for p in os.path.relpath(base, media).split(os.sep)]
        group = next((p for p in parts if p in _ZALO_CACHE), None)
        if group:
            group = "cache"
        elif "zalodownloads" in parts[:-1]:
            group = parts[parts.index("zalodownloads") + 1]
        if group not in ZALO_GROUPS:
            continue                    # không rõ là gì thì không đụng tới
        for name in files:
            path = os.path.join(base, name)
            try:
                st = os.stat(_long(path))
                with open(_long(path), "rb") as f:
                    kind, _ext, key = _sniff(f.read(12))
            except OSError:
                continue
            result.append(ZFile(path, st.st_size, st.st_mtime, ZALO_GROUPS[group], kind, key))
        if progress and time.time() - last > 0.3:
            last = time.time()
            progress(min(seen / total, 0.99), f"đã đọc {seen:,} / {total:,} file")
    return result


def zalo_preview(item, progress=None) -> str:
    """Chép (và giải xáo) một file Zalo ra thư mục tạm rồi mở để xem."""
    with open(_long(item.path), "rb") as f:
        _kind, ext, key = _sniff(f.read(12))
    if ext not in (".jpg", ".png", ".gif", ".jxl", ".mp4", ".pdf", ".zip"):
        raise RuntimeError("Loại file này không xem thử được.")
    folder = os.path.join(tempfile.gettempdir(), "Phu_Don_Rac_xem_thu")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, "xem_thu" + ext)
    table = bytes(b ^ key for b in range(256))
    total, done = os.path.getsize(_long(item.path)) or 1, 0
    with open(_long(item.path), "rb") as src, open(target, "wb") as dst:
        while chunk := src.read(4 * MB):
            dst.write(chunk.translate(table) if key else chunk)
            done += len(chunk)
            if progress:
                progress(done / total, "đang chuẩn bị file")
    if ext == ".zip":                   # docx / xlsx / pptx cũng là zip
        try:
            with zipfile.ZipFile(target) as z:
                names = z.namelist()
        except zipfile.BadZipFile:
            names = []
        for prefix, office in (("word/", ".docx"), ("xl/", ".xlsx"), ("ppt/", ".pptx")):
            if any(n.startswith(prefix) for n in names):
                os.replace(target, target[:-4] + office)
                target = target[:-4] + office
    os.startfile(target)
    return target


def zalo_running() -> bool:
    return "zalo.exe" in running_processes()


# ---------------------------------------------------------------- xoá / chuyển

def protected(path):
    """Lý do không cho xoá, hoặc None."""
    full = os.path.normcase(os.path.abspath(path))
    drive, rest = os.path.splitdrive(full)
    parts = [p for p in rest.split(os.sep) if p]
    if not parts:
        return "gốc ổ đĩa"
    if parts[0] in ("windows", "program files", "program files (x86)", "programdata",
                    "system volume information", "$recycle.bin"):
        return "thư mục hệ thống"
    if parts[-1] in ("pagefile.sys", "hiberfil.sys", "swapfile.sys"):
        return "file hệ thống"
    if parts[-1].endswith((".vhdx", ".vhd")):
        return "ổ ảo (Docker / WSL) - xoá là mất toàn bộ dữ liệu bên trong"
    if "message" in parts and any("zalo" in p for p in parts):
        return "lịch sử chat Zalo"
    if parts[0] == "users" and len(parts) <= 2:
        return "thư mục người dùng"
    return None


class _SHFILEOP(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", ctypes.c_void_p),
                ("pTo", ctypes.c_void_p), ("fFlags", ctypes.c_ushort),
                ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                ("lpszProgressTitle", wintypes.LPCWSTR)]


def _recycle(paths):
    buffer = ctypes.create_unicode_buffer("\0".join(paths) + "\0\0")
    # ALLOWUNDO | NOCONFIRMATION | NOERRORUI | SILENT | WANTNUKEWARNING (hỏi nếu phải xoá hẳn)
    op = _SHFILEOP(wFunc=3, pFrom=ctypes.cast(buffer, ctypes.c_void_p),
                   fFlags=0x40 | 0x10 | 0x400 | 0x4 | 0x4000)
    ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))


def _force(func, path, _exc):
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _delete(path):
    path = _long(path)
    if os.path.isdir(path):
        shutil.rmtree(path, onerror=_force)
    else:
        try:
            os.remove(path)
        except PermissionError:
            _force(os.remove, path, None)


def remove(items, permanent, progress=None) -> str:
    """items: [(đường dẫn, cỡ)]. permanent=False đưa vào Thùng rác."""
    errors, done, freed = [], 0, 0
    todo = []
    for path, size in items:
        why = protected(path)
        if why:
            errors.append(f"{path}: {why}")
        elif os.path.exists(_long(path)):
            todo.append((path, size))
    # Thùng rác: chia làm khoảng 200 đợt để % nhảy đều (đếm theo số mục).
    # Xoá vĩnh viễn: từng mục, đếm theo dung lượng.
    step = 1 if permanent else max(1, len(todo) // 200)
    total = (sum(size for _, size in todo) if permanent else len(todo)) or 1
    drive = os.path.splitdrive(todo[0][0])[0] + "\\" if todo else ""
    free_before = shutil.disk_usage(drive).free if todo else 0
    reached, name = [0], [""]

    def report(amount):
        if progress:
            reached[0] = max(reached[0], min(amount, total))
            progress(reached[0], total, name[0])

    def tick():                 # xoá một thư mục lớn rất lâu: đo theo chỗ trống tăng lên
        if permanent:
            report(shutil.disk_usage(drive).free - free_before)

    for i in range(0, len(todo), step):
        batch = todo[i:i + step]
        name[0] = os.path.basename(batch[0][0])[:50]
        report(freed if permanent else i)
        with ticking(tick):
            if permanent:
                try:
                    _delete(batch[0][0])
                except OSError as e:
                    errors.append(f"{batch[0][0]}: {e.strerror or e}")
            else:
                _recycle([p for p, _ in batch])
        for path, size in batch:
            if not os.path.exists(_long(path)):
                done, freed = done + 1, freed + size
            elif not any(e.startswith(path) for e in errors):
                errors.append(f"{path}: chưa xoá được (đang mở hoặc đường dẫn quá dài)")
    report(total)
    verb = "Đã xoá vĩnh viễn" if permanent else "Đã đưa vào Thùng rác"
    text = f"{verb} {done} mục, {format_size(freed)}."
    if not permanent and done:
        text += "\nDung lượng chỉ trống ra sau khi đổ Thùng rác."
    if errors:
        text += f"\n\nKhông xoá được {len(errors)} mục:\n  " + "\n  ".join(errors[:8])
    return text


def move(items, destination, progress=None) -> str:
    """Chuyển file sang thư mục khác (ví dụ ổ cứng ngoài), không ghi đè."""
    errors, done, freed = [], 0, 0
    need = sum(size for _, size in items)
    if shutil.disk_usage(destination).free < need:
        raise RuntimeError(f"Ổ đích không đủ chỗ (cần {format_size(need)}).")
    free_before = shutil.disk_usage(destination).free
    reached, current = [0], [""]

    def report(amount):
        if progress and need:
            reached[0] = max(reached[0], min(amount, need))
            progress(reached[0], need, current[0])

    for path, size in items:
        name = os.path.basename(path)
        current[0] = name[:50]
        report(freed)
        why = protected(path)
        stem, ext = os.path.splitext(name)
        target, n = os.path.join(destination, name), 1
        while os.path.exists(target):
            n += 1
            target = os.path.join(destination, f"{stem} ({n}){ext}")
        try:
            if why:
                raise OSError(why)
            with ticking(lambda: report(free_before - shutil.disk_usage(destination).free)):
                shutil.move(_long(path), _long(target))
            done, freed = done + 1, freed + size
        except OSError as e:
            errors.append(f"{path}: {e.strerror or e}")
    text = f"Đã chuyển {done} file ({format_size(freed)}) sang {destination}."
    if errors:
        text += "\n\nLỗi:\n  " + "\n  ".join(errors[:8])
    return text
