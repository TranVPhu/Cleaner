"""Dọn rác bên trong distro WSL: Docker image không dùng, Docker build cache,
cache npm / pip / uv, apt cache, systemd journal.

`scan(distro)` trả về danh sách mục (dict) để người dùng chọn; `clean(distro, items)` xoá
các mục đã chọn. Xoá xong cần "thu gọn ổ ảo" (system.wsl_compact) thì ổ Windows mới trống thêm.
"""

import os
import re
import subprocess

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_DEC = {"B": 1, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}

# Các cache theo từng người dùng (đường dẫn tính từ thư mục home)
USER_CACHES = (
    (".npm/_cacache", "Cache npm"),
    (".cache/pip", "Cache pip"),
    (".cache/uv", "Cache uv"),
)

_SCAN = r"""
for d in /root /home/*; do
  [ -d "$d" ] || continue
  for p in %(caches)s; do
    [ -d "$d/$p" ] && printf 'cache\t%%s\t%%s\n' "$d/$p" "$(du -sb "$d/$p" 2>/dev/null | cut -f1)"
  done
done
[ -d /var/cache/apt/archives ] && printf 'apt\t-\t%%s\n' "$(du -sb /var/cache/apt/archives 2>/dev/null | cut -f1)"
[ -d /var/log/journal ] && command -v journalctl >/dev/null && \
  printf 'journal\t-\t%%s\n' "$(du -sb /var/log/journal 2>/dev/null | cut -f1)"
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  printf 'docker\tok\n'
  docker ps -aq | xargs -r docker inspect --format 'used {{.Image}} {{.Name}}'
  docker images --no-trunc --format 'image\t{{.ID}}\t{{.Repository}}:{{.Tag}}\t{{.Size}}\t{{.CreatedSince}}'
  docker system df --format 'df\t{{.Type}}\t{{.Size}}\t{{.Reclaimable}}'
fi
"""


def _sh(distro, script, timeout=600):
    """Chạy script sh (qua stdin, tránh lỗi trích dẫn tham số) với quyền root trong distro."""
    try:
        p = subprocess.run(["wsl.exe", "-d", distro, "-u", "root", "--exec", "sh", "-s"],
                           input=script.replace("\r\n", "\n").encode("utf-8"),
                           capture_output=True, creationflags=_NO_WINDOW, timeout=timeout,
                           env={**os.environ, "WSL_UTF8": "1"})
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError(f"Không chạy được WSL: {e}") from e
    out = p.stdout.decode("utf-8", errors="replace")
    if p.returncode != 0 and not out.strip():
        err = p.stderr.decode("utf-8", errors="replace").replace("\x00", "").strip()
        raise RuntimeError(err or f"WSL lỗi (mã {p.returncode})")
    return out


def _docker_size(text):
    """'351MB' / '16.96GB (99%)' -> byte (Docker dùng đơn vị thập phân)."""
    m = re.match(r"\s*([\d.]+)\s*([kKMGT]?B)", text or "")
    return int(float(m.group(1)) * _DEC[m.group(2).upper()]) if m else 0


def _quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


def scan(distro) -> list:
    """Danh sách mục: {key, kind, name, size, detail, selectable, ...}."""
    caches = " ".join(_quote(p) for p, _ in USER_CACHES)
    out = _sh(distro, _SCAN % {"caches": caches})
    items, used, images = [], {}, {}
    labels = dict(USER_CACHES)
    for line in out.splitlines():
        f = line.split("\t")
        kind = f[0]
        if kind == "cache" and len(f) >= 3:
            path, size = f[1], int(f[2] or 0)
            home, _, rel = path.partition("/.")
            items.append({"key": "cache:" + path, "kind": "cache", "path": path, "size": size,
                          "name": f"{labels.get('.' + rel, 'Cache')} ({home.rsplit('/', 1)[-1]})",
                          "detail": path, "selectable": True})
        elif kind == "apt" and len(f) >= 3:
            items.append({"key": "apt", "kind": "apt", "size": int(f[2] or 0),
                          "name": "Cache gói apt", "detail": "apt-get clean", "selectable": True})
        elif kind == "journal" and len(f) >= 3:
            items.append({"key": "journal", "kind": "journal", "size": int(f[2] or 0),
                          "name": "Nhật ký hệ thống (journal)",
                          "detail": "giữ lại 50 MB gần nhất", "selectable": True})
        elif line.startswith("used "):        # docker inspect không đổi \t thành tab
            _, image_id, name = (line.split(" ", 2) + [""])[:3]
            used.setdefault(image_id, []).append(name.lstrip("/"))
        elif kind == "image" and len(f) >= 5:
            img = images.setdefault(f[1], {"refs": [], "size": _docker_size(f[3]), "since": f[4]})
            img["refs"].append(f[2])
        elif kind == "df" and len(f) >= 4 and f[1] == "Build Cache":
            items.append({"key": "buildcache", "kind": "buildcache",
                          "size": _docker_size(f[3]), "name": "Docker build cache",
                          "detail": f"tổng {f[2]} - build lại sẽ chậm hơn lần đầu",
                          "selectable": True})
    for image_id, img in images.items():
        names = ", ".join(img["refs"])
        users = used.get(image_id)
        items.append({
            "key": "image:" + image_id, "kind": "image", "id": image_id, "refs": img["refs"],
            "size": img["size"], "name": "Docker image " + names,
            "detail": (f"đang dùng bởi {len(users)} container ({users[0]}"
                       + (", ..." if len(users) > 1 else "") + ")") if users
                      else f"không container nào dùng - tạo {img['since']}",
            "selectable": not users})
    order = {"image": 0, "buildcache": 1, "cache": 2, "apt": 3, "journal": 4}
    items.sort(key=lambda it: (order[it["kind"]], not it["selectable"], -it["size"]))
    return items


def _command(item):
    kind = item["kind"]
    if kind == "cache":
        return f"rm -rf -- {_quote(item['path'])}"
    if kind == "apt":
        return "apt-get clean"
    if kind == "journal":
        return "journalctl --vacuum-size=50M"
    if kind == "buildcache":
        return "docker builder prune -af"
    if kind == "image":
        # Xoá theo tên (không -f): Docker tự từ chối nếu image đang được container dùng
        refs = [r for r in item["refs"] if not r.startswith("<none>")] or [item["id"]]
        return " && ".join(f"docker image rm {_quote(r)}" for r in refs)
    raise ValueError(kind)


def clean(distro, items, progress=None) -> str:
    from .engine import format_size
    errors, freed = [], 0
    for i, item in enumerate(items):
        if progress:
            progress(i, len(items), item["name"])
        out = _sh(distro, f"out=$( {{ {_command(item)}; }} 2>&1 ) || printf 'FAIL\\t%s\\n' \"$out\"\n",
                  timeout=1800)
        fail = next((line[5:] for line in out.splitlines() if line.startswith("FAIL\t")), None)
        if fail is not None:
            errors.append(f"{item['name']}: {fail.strip().splitlines()[0] if fail.strip() else 'lỗi'}")
        else:
            freed += item["size"]
    text = (f"Đã dọn {len(items) - len(errors)}/{len(items)} mục trong {distro}, "
            f"khoảng {format_size(freed)}.\n\n"
            "Lưu ý: ổ C: chỉ trống thêm sau khi bấm \"Thu gọn ổ ảo\" "
            "(file .vhdx không tự co lại).")
    if errors:
        text += "\n\nLỗi:\n  " + "\n  ".join(errors)
    return text
