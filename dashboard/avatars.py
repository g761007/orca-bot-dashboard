"""The owner's own pictures of bots: avatars/<bot name>.png, .jpg, .jpeg or .webp.

The folder is beside projects.ini and stays out of Git. A bot's name can hold
any character, so it never becomes part of a path: the folder is listed and the
names in it are compared. Links are not followed, neither the folder nor a file.
"""
import os
import stat
from unicodedata import normalize

EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")
MAX_BYTES = 2 * 1024 * 1024


def content_type(head):
    """By the first bytes. The file name proves nothing, and an SVG could hold a script."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def _read(folder_fd, entry, limit):
    """(content type, the first `limit` bytes) of a picture file, or None."""
    try:
        fd = os.open(entry, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder_fd)
    except OSError:  # a link, removed meanwhile, or not readable
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            return None
        with open(fd, "rb", closefd=False) as f:
            data = f.read(limit)
    finally:
        os.close(fd)
    kind = content_type(data)
    return (kind, data) if kind else None


def _find(folder, names, limit):
    """{bot name: (content type, bytes)} for the names that have a usable picture."""
    wanted = {normalize("NFC", n): n for n in names}  # Finder may write "é" as two characters
    found = {}
    try:
        folder_fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return found
    try:
        for entry in sorted(os.listdir(folder_fd)):
            stem, ext = os.path.splitext(entry)
            name = wanted.get(normalize("NFC", stem))
            if name is not None and name not in found and ext.lower() in EXTENSIONS:
                picture = _read(folder_fd, entry, limit)
                if picture:
                    found[name] = picture
    finally:
        os.close(folder_fd)
    return found


def available(folder, names):
    """The names that have a picture, so that the page asks for no others."""
    found = _find(folder, names, 12)
    return [n for n in names if n in found]


def load(folder, name):
    """(content type, bytes) of one picture, or None."""
    return _find(folder, [name], MAX_BYTES).get(name)
