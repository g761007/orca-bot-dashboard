"""Pictures in comments: Orca keeps the files, this program only remembers which they are and reads them.

The database holds the place of a file inside Orca's folder, never a whole path, and is not trusted
with it: the folder is fixed here, no link is followed on the way, and only a real picture gets out.
Neither the place nor the folder is ever sent to a page or written to the log.
"""
import json
import os
import re
import stat

from . import avatars
from .privacy import mask_text

# Where Orca keeps what is attached to a comment on a Mac. The home folder itself is what the system says.
HOME = os.path.expanduser("~")
FOLDER = ("Library", "Application Support", "orca", "agent-session-attachments")
MAX_BYTES = 20 * 1024 * 1024

# The last line of a comment with pictures, as the first version stored it. It stays in the database,
# where an older version still needs it. The pages show the pictures instead.
LINE = "（附圖 %d 張，未保存）"
_LINE_RE = re.compile(r"\n?（附圖 (\d{1,4}) 張，未保存）\Z")


# --- what the sync stores -----------------------------------------------------
def parse(images):
    """[{file, name, bytes}] as JSON. file is the place in Orca's folder, or None for a file elsewhere."""
    prefix, out = os.path.join(HOME, *FOLDER, ""), []
    for image in images if isinstance(images, list) else []:
        image = image if isinstance(image, dict) else {}
        path, name, size = image.get("path"), image.get("name"), image.get("bytes")
        file = path[len(prefix):] if isinstance(path, str) and path.startswith(prefix) else None
        out.append({"file": file if _parts(file) else None, "bytes": size if type(size) is int else None,
                    "name": mask_text(name.encode("utf-8", "replace").decode()) if isinstance(name, str) else None})
    return json.dumps(out)


def unknown(count):
    """For pictures of which nothing is left but their number."""
    return json.dumps([{"file": None, "bytes": None, "name": None}] * count)


def count_line(text):
    """(text without the line that counts the pictures, their number)"""
    m = _LINE_RE.search(text or "")
    return (text[:m.start()], int(m.group(1))) if m else (text, 0)


# --- reading a file -----------------------------------------------------------
def _parts(file):
    parts = file.split("/") if isinstance(file, str) and "\0" not in file else [""]
    return None if any(p in ("", ".", "..") for p in parts) else parts


def _open(image):
    """An open file, or None. Every step goes from the open folder before it, so nothing can be swapped
    for a link between a check and its use."""
    parts = _parts(image.get("file"))
    if not parts:
        return None
    try:
        fd = os.open(HOME, os.O_RDONLY | os.O_DIRECTORY)
        for name in (*FOLDER, *parts[:-1], None):
            folder = fd
            try:  # a pipe must not block
                fd = os.open(name or parts[-1], os.O_RDONLY | os.O_NOFOLLOW | (os.O_DIRECTORY if name else os.O_NONBLOCK),
                             dir_fd=folder)
            finally:
                os.close(folder)
    except (OSError, ValueError):  # gone, a link, not readable, or no possible name
        return None
    info = os.fstat(fd)
    # Another size than Orca wrote down: this is not the file that was attached.
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES or image.get("bytes") not in (None, info.st_size):
        os.close(fd)
        return None
    return open(fd, "rb")


def _content_type(head):
    """By the first bytes, as for the pictures of bots, and GIF."""
    return "image/gif" if head[:6] in (b"GIF87a", b"GIF89a") else avatars.content_type(head)


def _moves(f, ctype, head):
    """Whether it can be an animation. Every GIF counts as one."""
    if ctype == "image/png":  # acTL stands before the picture data
        at = 8
        for _ in range(1000):
            f.seek(at)
            start = f.read(8)
            if start[4:] in (b"acTL", b"IDAT", b""):
                return start[4:] == b"acTL"
            at += 12 + int.from_bytes(start[:4], "big")
        return True
    return ctype == "image/gif" or ctype == "image/webp" and _webp_moves(head)


def _webp_moves(data):
    return data[12:16] == b"VP8X" and bool(data[20] & 2)


def describe(image):
    """What a page may know: {name, type, moving}. type is None when there is no picture to show."""
    ctype, moving = None, False
    f = _open(image)
    if f:
        with f:
            head = f.read(32)
            ctype = _content_type(head) if len(head) == 32 else None
            moving = bool(ctype) and _moves(f, ctype, head)
    return {"name": image.get("name"), "type": ctype and ctype.partition("/")[2], "moving": moving}


def load(image, play=False):
    """(content type, bytes), or None. An animation only with play; otherwise its first frame, so that
    nothing can flash before somebody asks for it."""
    f = _open(image)
    if not f:
        return None
    with f:
        data = f.read(MAX_BYTES)
    ctype = _content_type(data) if len(data) >= 32 else None
    if ctype and not play:
        try:
            data = _still(ctype, data)
        except IndexError:  # it ends too early
            data = None
    return (ctype, data) if ctype and data else None


# --- the first frame ----------------------------------------------------------
# Nothing is decoded: the parts that make it move are left out of the copy that is sent.
def _still(ctype, data):
    if ctype == "image/gif":
        return _first_of_gif(data)
    if ctype == "image/png" and b"acTL" in data:
        return _png_without_animation(data)
    if ctype == "image/webp" and _webp_moves(data):
        return _first_of_webp(data)
    return data


def _first_of_gif(d):
    def after_blocks(at):  # each begins with its length, and one of length 0 is the last
        while d[at]:
            at += d[at] + 1
        return at + 1

    def colours(flags):
        return 3 << (flags & 7) + 1 if flags & 0x80 else 0

    at = 13 + colours(d[10])
    while d[at] == 0x21:  # extensions, such as the time a frame is shown
        at = after_blocks(at + 2)
    if d[at] != 0x2C:
        return None
    at = after_blocks(at + 10 + colours(d[at + 9]) + 1)
    return d[:at] + b";"


def _png_without_animation(d):
    out, at = [d[:8]], 8
    while at < len(d):
        end = at + 12 + int.from_bytes(d[at:at + 4], "big")
        if d[at + 4:at + 8] not in (b"acTL", b"fcTL", b"fdAT"):
            out.append(d[at:end])
        at = end
    return b"".join(out)


def _first_of_webp(d):
    """The first frame as a picture of its own, in the size of the frame."""
    at = 12
    while d[at:at + 4] != b"ANMF":
        at += 8 + _even(int.from_bytes(d[at + 4:at + 8], "little"))
        if at >= len(d):
            return None
    frame = d[at + 8:at + 8 + int.from_bytes(d[at + 4:at + 8], "little")]
    head = b"VP8X\x0a\0\0\0" + bytes([0x10 if frame[16:20] in (b"ALPH", b"VP8L") else 0, 0, 0, 0]) + frame[6:12]
    body = b"WEBP" + head + frame[16:]
    return b"RIFF" + len(body).to_bytes(4, "little") + body


def _even(n):
    return n + n % 2


# --- what a page gets ---------------------------------------------------------
def for_page(content):
    """The content of an item from store.load_item_content, with pictures as describe() tells them."""
    for e in content["events"]:
        stored = e.pop("images")
        text, count = count_line(e["text"])
        if stored or stored is None and count:
            e["text"] = text
        e["images"] = [describe(image) for image in stored or ()]
        e["images_unread"] = count if stored is None else 0  # until the next sync has asked Orca for them
    return content


# A picture inside a text: as Markdown, or as the place of a file in Orca's folder.
_IN_TEXT_RE = re.compile(r"!\[[^\]\n]*\](?:\([^)\n]*\)|\[[^\]\n]*\])?|(?:file://)?[~/][^\n\"'`<>()\[\]]*?%s/[^\s\"'`<>()\[\]]*" % FOLDER[-1])


def leave_out(content):
    """The same content as if no comment ever had a picture: no names, no number, no place of a file."""
    def clean(text):
        return text and _IN_TEXT_RE.sub("", text)

    for e in content["events"]:
        e["images"], e["text"] = [], clean(count_line(e["text"])[0] if e["text"] else e["text"])
    content["description"], content["done_means"] = clean(content["description"]), clean(content["done_means"])
    for link in content["links"] or []:
        link.update({k: clean(v) for k, v in link.items() if isinstance(v, str)})
    return content


def find(content, event_id, n):
    """The n-th picture (from 0) of that comment as it is stored, or None."""
    for e in content["events"]:
        if e["id"] == event_id:
            return e["images"][n] if e["images"] and 0 <= n < len(e["images"]) else None
    return None
