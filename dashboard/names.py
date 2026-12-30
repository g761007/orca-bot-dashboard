"""Whether a text names a project that is not shown.

projects.py sorts items into projects and looks for clear names only. This one is stricter, because what
it misses is seen by others: in doubt a name counts. docs/DESIGN.md has the rules.
"""
import re
from unicodedata import normalize
from urllib.parse import unquote

_UNSEEN_RE = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
_GAP = r"[\s_.\-*`~\\]"  # with the marks of Markdown, which a reader does not see
_SIGNS = "+/\u00b7\u2010\u2013"  # + / · ‐ –; _plain() makes a hyphen that keeps a line together (U+2011) a ‐
_WIDE = _GAP[:-1] + _SIGNS + "]"
_GAP_RE, _WIDE_RE = re.compile(_GAP + "+"), re.compile(_WIDE + "+")
_SIGN_RE = re.compile(r"(?<=\w)[%s]+(?=\w)" % _SIGNS)  # only between two words: "C++" is one word with its signs
# "StarQuest" and "DRAGONKit" are two words each.
_HUMP = r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])"
_HUMP_RE = re.compile(_HUMP)
# (what a name can begin or end with, no word goes on before it, or behind it)
_EDGES = (("[A-Za-z]", r"(?:(?<![A-Za-z])|%s)" % _HUMP, r"(?:(?![A-Za-z])|%s)" % _HUMP),
          ("[0-9]", "(?<![0-9])", "(?![0-9])"),
          ("[ァ-ヺー]", "(?<![ァ-ヺー])", "(?![ァ-ヺー])"))
_BETWEEN = "\0"  # two texts; no name goes across


def _plain(text):
    return normalize("NFKC", _UNSEEN_RE.sub("", text))


def _key(text):
    """For a quick look whether a name can be in a text at all."""
    return _WIDE_RE.sub("", text).lower()


class Name:
    def __init__(self, name):
        name = _plain(name)
        words = [w for part in _GAP_RE.split(name) for w in _HUMP_RE.split(part) if w] or [name]
        left = next((l for kind, l, _ in _EDGES if re.match(kind, name)), "")
        right = next((r for kind, _, r in _EDGES if re.search(kind + r"\Z", name)), "")
        self.key = _key(name)
        pieces = [p for w in words for p in _SIGN_RE.split(w)]
        self._wide, self._sure = (left + "(?i:" + (gap + "*").join(map(re.escape, some)) + ")" + right
                                  for gap, some in ((_WIDE, pieces), (_GAP, words)))

    def spans(self, text, sure=False):
        """Where the name is. sure: not where a sign stands between its words that can also stand between two
        names, as in "Star + Quest"."""
        return [m.span() for m in re.finditer(self._sure if sure else self._wide, text)]


def mentions(texts, hidden, shown):
    """Whether one of the texts has a name of hidden. A name that is only a part of a longer one of shown
    does not count, if it is surely that longer one. hidden and shown: lists of Name."""
    text = _BETWEEN.join(_plain(t) for t in texts if t)
    if "%" in text:  # as in an address
        text += _BETWEEN + _plain(unquote(text))
    key, longer = _key(text), None
    for name in hidden:
        found = name.spans(text) if name.key in key else ()
        if found and longer is None:
            longer = [span for n in shown if n.key in key for span in n.spans(text, sure=True)]
        if any(not any(a <= start and end <= b and b - a > end - start for a, b in longer) for start, end in found):
            return True
    return False


# --- folders that are the same for everybody ------------------------------------
_REPO_RE = re.compile(r"([\w.\-]+/)[\w.\-]+#\d+")
_ADDRESS_RE = re.compile(r"https?://([^/?#]+/)([^/?#]+/)?")


def _beginnings(text):
    """("path", [~/, ~/a/, ~/a/b/]) of what is the place of something, the same for the site and the owner of a
    repository, or None. The last part is never there: that is the thing itself."""
    m = _ADDRESS_RE.match(text)
    if m:
        return "address", [m.group()] if not m.group(2) else ["%s://%s" % (text.partition(":")[0], m.group(1)), m.group()]
    m = _REPO_RE.match(text)
    if m:
        return "repository", [m.group(1)]
    if text[:1] in ("~", "/"):
        return "path", [text[:i + 1] for i, c in enumerate(text) if c == "/"]
    return None


def common_folders(links, projects):
    """The beginnings that say nothing about an item, because more than half of all places of that kind have
    them, in items of at least three projects. links: {number: [text]}, projects: {number: [name]}."""
    with_kind, seen = {}, {}
    for number, texts in links.items():
        for kind, starts in filter(None, map(_beginnings, texts)):
            with_kind.setdefault(kind, set()).add(number)
            for start in starts:
                seen.setdefault((kind, start), set()).add(number)
    return sorted((start for (kind, start), numbers in seen.items() if 2 * len(numbers) > len(with_kind[kind])
                   and len({p for n in numbers for p in projects.get(n, ())}) >= 3), key=len, reverse=True)


def without(folders, text):
    return next((text[len(f):] for f in folders if text.startswith(f)), text)


def without_anywhere(folders):
    """A function that takes the same beginnings out of a text that somebody wrote. The owner of a repository
    counts as one only in owner/name#1."""
    if not folders:
        return lambda text: text
    found = re.compile("|".join(re.escape(f) + ("" if f[0] in "~/" or "://" in f else r"(?=[\w.\-]+#\d)") for f in folders))
    return lambda text: found.sub(_BETWEEN, text)
