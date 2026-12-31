"""
Attachments over HF: a photo or small file inside an ordinary HF message.

On the air it stays plain and decodable by anyone (97.113): a sentence,
then a block with the file's name, type and size, then the file in
base64 -- gzip first for text-like files when that helps (a standard,
published method, the way Winlink compresses). Photos are shrunk before
they go: the original never leaves the computer.

    📎 damage.jpg (18 KB) · roof on the north side
    OFFGRID-FILE 1
    name: damage.jpg
    type: image/jpeg
    size: 18234
    encoding: base64
    sha256: 3f2a9c...
    <base64 lines>
    OFFGRID-FILE END

Received files are kept in ~/.local/share/offgrid-comms/files/<STATION>/
and only opened when you choose to; programs and scripts are never opened.
"""

import base64
import gzip
import hashlib
import mimetypes
import os
import re
from pathlib import Path

MARK = "OFFGRID-FILE 1"
END = "OFFGRID-FILE END"
DEFAULT_MAX_KB = 50
DECODE_MAX = 2 * 1024 * 1024                 # never unpack more than this, whatever a message claims
STORE = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "offgrid-comms" / "files"

PHOTO_SIZES = {"small": (480, 45), "medium": (800, 55)}     # longest side px, JPEG quality
IMAGE_TYPES = ("image/jpeg", "image/png", "image/gif", "image/bmp", "image/tiff", "image/webp", "image/heic")
TEXTY = ("text/", "application/json", "application/xml", "application/gpx+xml", "application/geo+json",
         "application/x-gpx+xml", "application/csv")
# what Open may hand to the desktop; everything else is Save only
SAFE_OPEN = ("image/", "text/plain", "text/csv", "application/pdf", "application/gpx+xml",
             "application/x-gpx+xml", "application/json", "application/geo+json",
             "application/vnd.oasis.opendocument.", "application/vnd.openxmlformats-officedocument.")
NEVER_OPEN_EXT = {".sh", ".bash", ".py", ".pl", ".rb", ".exe", ".bat", ".cmd", ".com", ".msi", ".desktop",
                  ".appimage", ".deb", ".rpm", ".jar", ".js", ".vbs", ".ps1", ".run", ".bin", ".so", ".dll",
                  ".html", ".htm", ".svg", ".lnk", ".scr"}


# ------------------------------------------------------------------ helpers

def guess_type(name):
    t, _ = mimetypes.guess_type(name)
    if not t and name.lower().endswith(".gpx"):
        t = "application/gpx+xml"
    return t or "application/octet-stream"


def is_image(mime):
    return mime in IMAGE_TYPES


def safe_name(name):
    """A plain file name: no folders, no hidden files, nothing odd."""
    name = os.path.basename(str(name or "")).strip()
    name = re.sub(r"[^A-Za-z0-9._ +()-]", "_", name).strip(". ") or "file"
    return name[:80]


def human(n):
    return f"{n} B" if n < 1024 else f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / 1048576:.1f} MB"


def airtime_s(nbytes, bps):
    """Rough seconds on the air: the bytes at the link speed, plus ARQ
    overhead (about a quarter) and ~20 s to connect and hand over."""
    bps = max(100, int(bps or 600))
    return int(nbytes * 8 / bps * 1.25 + 20)


def airtime_text(seconds):
    return f"about {seconds} s" if seconds < 90 else f"about {round(seconds / 60)} min"


def can_open(name, mime):
    ext = os.path.splitext(name.lower())[1]
    if ext in NEVER_OPEN_EXT:
        return False
    return any(mime.startswith(p) for p in SAFE_OPEN)


# ------------------------------------------------------------------ photos

def shrink_photo(path, size="small"):
    """(jpeg_bytes, width, height) -- a small copy for HF. Uses GdkPixbuf,
    which comes with GTK. Raises ValueError if it isn't a picture."""
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib
    longest, quality = PHOTO_SIZES[size]
    try:
        pb = GdkPixbuf.Pixbuf.new_from_file(str(path))
    except GLib.Error as e:
        raise ValueError(f"can't read that picture: {e.message}")
    pb = pb.apply_embedded_orientation() or pb
    w, h = pb.get_width(), pb.get_height()
    scale = min(1.0, longest / max(w, h))
    if scale < 1.0:
        w, h = max(1, round(w * scale)), max(1, round(h * scale))
        pb = pb.scale_simple(w, h, GdkPixbuf.InterpType.BILINEAR)
    if pb.get_has_alpha():                      # JPEG has no transparency: put it on white
        flat = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, w, h)
        flat.fill(0xFFFFFFFF)
        pb.composite(flat, 0, 0, w, h, 0, 0, 1, 1, GdkPixbuf.InterpType.BILINEAR, 255)
        pb = flat
    ok, data = pb.save_to_bufferv("jpeg", ["quality"], [str(quality)])
    if not ok:
        raise ValueError("couldn't make the small copy")
    return bytes(data), w, h


# ------------------------------------------------------------------ pack / unpack

def pack(name, data, mime=None, caption=""):
    """The message body for one file (bytes)."""
    name = safe_name(name)
    mime = mime or guess_type(name)
    encoding = "base64"
    payload = data
    if mime.startswith(TEXTY) or mime in TEXTY:
        z = gzip.compress(data, compresslevel=9, mtime=0)
        if len(z) < len(data) * 0.9:
            payload, encoding = z, "gzip+base64"
    b64 = base64.b64encode(payload).decode()
    lines = [b64[i:i + 76] for i in range(0, len(b64), 76)]
    first = f"📎 {name} ({human(len(data))})" + (f" · {' '.join(caption.split())}" if caption.strip() else "")
    return "\n".join([first, MARK, f"name: {name}", f"type: {mime}", f"size: {len(data)}",
                      f"encoding: {encoding}", f"sha256: {hashlib.sha256(data).hexdigest()[:16]}"]
                     + lines + [END])


def on_air_size(body):
    return len(body.encode())


def find(body):
    """The attachment in a message body: {name, type, size, caption, data}
    or None. data is the decoded bytes; a damaged or oversized file is None."""
    body = body or ""
    i = body.find(MARK)
    if i < 0:
        return None
    first = body[:i].strip().splitlines()
    caption = ""
    if first:
        m = re.match(r"^📎 .*?\)(?: · (.*))?$", first[0])
        caption = (m.group(1) or "") if m else first[0]
    meta, data_lines = {}, []
    for line in body[i + len(MARK):].splitlines():
        line = line.strip()
        if not line:
            continue
        if line == END:
            break
        k, sep, v = line.partition(": ")
        if sep and k in ("name", "type", "size", "encoding", "sha256") and not data_lines:
            meta[k] = v.strip()
        else:
            data_lines.append(line)
    try:
        raw = base64.b64decode("".join(data_lines), validate=True)
        if meta.get("encoding") == "gzip+base64":
            d = gzip.GzipFile(fileobj=__import__("io").BytesIO(raw))
            raw = d.read(DECODE_MAX + 1)
        if len(raw) > DECODE_MAX:
            return None
    except (ValueError, OSError, EOFError):
        return None
    if meta.get("sha256") and hashlib.sha256(raw).hexdigest()[:16] != meta["sha256"]:
        return None
    name = safe_name(meta.get("name") or "file")
    return {"name": name, "type": meta.get("type") or guess_type(name), "size": len(raw),
            "caption": caption, "data": raw}


def summary(body):
    """The plain first line, for message lists ('📎 photo.jpg (18 KB) · caption')."""
    i = (body or "").find(MARK)
    return body[:i].strip().splitlines()[0] if i > 0 and body[:i].strip() else "📎 attachment"


def store(att, station, msg_file, root=None):
    """Keep a received file (once per message). Returns its path; never
    executable."""
    d = Path(root or STORE) / safe_name(station or "unknown")
    d.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"\.txt$", "", safe_name(msg_file))
    p = d / f"{stem}-{att['name']}"
    if not p.exists():
        tmp = p.with_name("." + p.name + ".tmp")
        tmp.write_bytes(att["data"])
        os.chmod(tmp, 0o644)
        os.replace(tmp, p)
    return p
