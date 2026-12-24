"""Short plain texts for cards: cleaned titles, and one sentence out of Markdown.

The result is plain text, not HTML. It is masked again after the markup is gone,
because markup inside a path or an id can hide it from the masking on write.
"""
import re

from .privacy import mask_text

MAX_LEN = 160  # two lines on a card hold far less; keeps a text without periods short
_MAX_LINE = 2000

# --- titles -----------------------------------------------------------------
# How the work is handed over, not what it is about. Only whole phrases count.
_WORK = r"(?:Draft\s*PR|新\s*PR|開\s*PR|開分支|不合併|不推送|不推|不\s*push|本機\s*commit|本機分支|同分支)"
_WORK_RE = re.compile(r"%s(?:[\s、]*%s)*" % (_WORK, _WORK), re.I)
_TAIL_RE = re.compile(r"[（(]([^（）()]*)[）)]\s*$")


def clean_title(title):
    """Title without the work terms in its closing parentheses; "" if nothing is left.

    Anything that is not exactly a work term stays: better too much than wrong.
    """
    while True:
        m = _TAIL_RE.search(title)
        if not m:
            return title
        parts = re.split(r"(\s*[，,；;]\s*)", m.group(1))
        segments = list(zip([""] + parts[1::2], parts[::2]))  # (separator before it, text)
        if not any(_WORK_RE.fullmatch(text.strip()) for _, text in segments):
            return title
        kept = ""
        for sep, text in segments:
            # 「分支」 says too little to go by on its own, but means nothing next to 「不合併」.
            if text.strip() in ("", "分支") or _WORK_RE.fullmatch(text.strip()):
                continue
            kept += (sep if kept else "") + text
        if kept:
            return title[:m.start(1)] + kept.strip() + title[m.end(1):].rstrip()
        title = title[:m.start()].rstrip(" \t\u3000，、；：,;:")


# --- one sentence -----------------------------------------------------------
_FENCE_RE = re.compile(r"\s*`{3,}[^`]*$")
# Table rows, rules, and the note sync.py adds for images.
_SKIP_RE = re.compile(r"\s*(?:\||([-*_=])(?:\s*\1){2,}\s*$|（附圖 \d+ 張，未保存）\s*$)")
_MARKER_RE = re.compile(r"^\s*(?:(?:>|(?:#{1,6}|[-*+•]|\d{1,3}[.)]|\[[ xX]\])(?=\s))\s*)+")
_HEADING_RE = re.compile(r"^\s*(#{1,6}\s.*?)\s+#+\s*$")
_HELD_RE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)|\\([!-/:-@\[-`{-~])")
_PRIVATE_RE = re.compile("[\ue000-\uf8ff]")
_LINK_RE = re.compile(r"!?\[([^\[\]]*)\]\(U+(?:\(U*\)U*)*(?:\s+\"[^\"]*\")?\)".replace("U", "[!-'*-~\ue000-\uf8ff]"))
_ATTACHMENT_RE = re.compile(r'@"[^"]*"|\[Image #\d+\]')
_EMPHASIS_RES = [re.compile(p) for p in (
    r"\*\*(?=[^\s*])(.+?)(?<=\S)\*\*", r"(?<!\w)__(?=[^\s_])(.+?)(?<=\S)__(?!\w)",
    r"(?<!\*)\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?!\*)", r"(?<!\w)_(?=[^\s_])(.+?)(?<=[^\s_])_(?!\w)",
)]
_HALF_BOLD_RE = re.compile(r"^\*\*|\*\*$")  # its other half is on another line

_OPENERS, _CLOSERS = "（(「『《〈【[“", "）)」』》〉】]”"
_QUOTED_RE = re.compile(r'"[^"]*"')
_QUOTED_END_RE = re.compile(r"[.!?][\"”]\s+[A-Z]")  # He said "Stop." Then he left.
# A full stop after these ends nothing: always, and in front of a number ("No. 5", "Dec. 24").
_ABBREVIATION_RE = re.compile(r"(?<![A-Za-z])(?:e\.g|i\.e|vs|cf|Mr|Mrs|Ms|Dr)$", re.I)
_NUMBERED_RE = re.compile(r"(?<![A-Za-z])(?:nos?|v|vers?|vol|fig|sec|ch|pp?|approx|ca|max|min|"
                          r"jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)$", re.I)
_LIST_NUMBER_RE = re.compile(r"(?<![\w.#])(\d{1,3})$")


def _is_full_stop(before, after):
    """Whether the "." between the two ends a sentence. In doubt it does not: too long beats cut off."""
    if after and not after[0].isspace():  # 1.4.0, main.py, example.com
        return False
    after = after.lstrip()
    if _ABBREVIATION_RE.search(before) or (after[:1].isdigit() and _NUMBERED_RE.search(before)):
        return False
    if re.match(r"[a-z](?![a-z]*[A-Z])", after):  # small letters go on; "iOS" and "macOS" can begin a sentence
        return False
    number = _LIST_NUMBER_RE.search(before)  # "1. merge 2. tag", but not "The answer is 42. Next"
    return not (number and after and (number.group(1) == "1" or re.search(
        r"(?<![\w.#])%d\.\s" % (int(number.group(1)) - 1), before)))


def _is_end(s, i):
    ch, rest = s[i], s[i + 1:i + 2]
    if ch in "。！？":
        return rest not in tuple("。！？!?")
    if ch in "!?":
        return not re.match(r"[!-~！？]", rest)
    return ch == "." and _is_full_stop(s[:i], s[i + 1:])


def _cut(s):
    """Up to the first sentence end that is not inside quotes or parentheses."""
    depth, quoted = 0, {i for m in _QUOTED_RE.finditer(s) for i in range(m.start(), m.end())}
    for i, ch in enumerate(s):
        if ch in _OPENERS:
            depth += 1
        elif ch in _CLOSERS:
            depth = max(0, depth - 1)
        elif not depth and i not in quoted and _is_end(s, i):
            return s[:i + 1]
        if not depth and i and ch in "\"”" and _QUOTED_END_RE.match(s, i - 1):
            return s[:i + 1]
    return s


def _plain(line, cut=False):
    """One Markdown line as plain text; what is written inside `code` stays as it is."""
    held = []

    def hold(m):
        held.append(m.group(2) or m.group(3))
        return chr(0xE000 + len(held) - 1)

    s = _HEADING_RE.sub(r"\1", line[:_MAX_LINE])
    s = _HELD_RE.sub(hold, _PRIVATE_RE.sub("", _MARKER_RE.sub("", s)))
    s = _LINK_RE.sub(r"\1", _ATTACHMENT_RE.sub("", s))
    for emphasis in _EMPHASIS_RES:
        s = emphasis.sub(r"\1", s)
    s = _HALF_BOLD_RE.sub("", s.strip()).strip()
    if cut:
        s = _cut(s)
    s = _PRIVATE_RE.sub(lambda m: held[ord(m.group()) - 0xE000], s)
    s = mask_text(" ".join(s.split()))
    return s if len(s) <= MAX_LEN else s[:MAX_LEN - 1].rstrip() + "…"


def first_sentence(markdown):
    """First sentence of a Markdown text as plain text, or "" when it has none."""
    fenced = False
    for line in (markdown or "").splitlines():
        if _FENCE_RE.match(line):
            fenced = not fenced
        elif not fenced and not _SKIP_RE.match(line):
            sentence = _plain(line, cut=True)
            if sentence:
                return sentence
    return ""


# --- questions to the owner -------------------------------------------------
_OPTION_RE = re.compile(r" {3}- ")
_NUMBER_RE = re.compile(r"(\d{1,2})\. ")
# Not the "?" of a URL. Japanese questions often end with か and a full stop.
_ASKS_RE = re.compile(r"？|\?(?![A-Za-z0-9_=&%/])|"
                      r"(?:です|ます|でした|ました|ません|でしょう|だろう|ない|いい|よい|する|の)か。?[\s*_」』）)]*$")


def owner_question(comment):
    """(question, how many were asked) from the comment that asks the owner.

    Orca ends such a comment with the questions, each followed by its options as
    "   - ..." lines, and numbers them when there are several. Without any
    question the first sentence stands in: it says what the owner should do.
    """
    lines = [l for l in (comment or "").splitlines() if l.strip() and not _SKIP_RE.match(l)]
    if lines and lines[-1].startswith("• "):  # how sync.py adds questions the text lacks
        asked = [l for l in lines if l.startswith("• ")]
        return _plain(asked[0]), len(asked)
    asked, wanted = [], None  # read from the end; wanted = number of the question before
    while lines and wanted != 0:
        has_options = False
        while lines and _OPTION_RE.match(lines[-1]):
            has_options = bool(lines.pop())
        line = lines.pop() if lines else ""
        number = _NUMBER_RE.match(line)
        number = int(number.group(1)) if number else None
        if not line or (number != wanted if asked else not (has_options or _ASKS_RE.search(line))):
            break
        asked.insert(0, line)
        wanted = (number or 1) - 1
    return (_plain(asked[0]), len(asked)) if asked else (first_sentence(comment), 1)
