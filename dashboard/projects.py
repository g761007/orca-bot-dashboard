"""Which project an item belongs to, by the names in the optional projects.ini.

The file is read on every request, so an edit shows up on the next page load
and also applies to items already in the database (projects are never stored).
"""
import configparser
import os
import re

from .privacy import mask_text, mask_title, pr_ref_parts
from .text import clean_title

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "projects.ini")
SECTION = "專案"
UNCATEGORIZED = "未分類"

# Text before the first colon; "https://..." is a URL, not a prefix.
_PREFIX_RE = re.compile(r"\s*([^：:\n]+)[：:](?!//)")
_JOINER = r"(?:[\s、,，&＆+＋/／・和與跟及とや]|および|\band\b)"
_JOINERS_RE = re.compile(_JOINER + "*", re.I)
# What follows the name belongs to it: "A 的…", "A の…", "A's …", "A for …".
_CONTINUES_RE = re.compile(_JOINER + r"|[的のはがをにでへも]|から|まで|['’]s\b|(?:or|of|for|in|on|to|with|vs|is|are|has)\b", re.I)


class ProjectFileError(Exception):
    """projects.ini cannot be used; the message is shown to the owner as is."""


def _name_pattern(name):
    """Match a name as a whole word. Chinese and Japanese have no spaces between
    words, so only two kinds of letters at either end of the name are guarded:
    ASCII letters and digits, and katakana, whose words are one run (メモ is not
    in メモリ)."""
    left = right = ""
    for kind, run in (("[A-Za-z0-9]", r"[A-Za-z0-9_\-]"), ("[ァ-ヺー]", "[ァ-ヺー]")):
        if re.match(kind, name):
            left = "(?<!%s)" % run
        if re.search(kind + "$", name):
            right = "(?!%s)" % run
    return left + re.escape(name) + right


class ProjectMap:
    def __init__(self, projects):
        """projects: {project name: [alias, ...]}"""
        self._project = {}  # lower-cased name or alias -> project name
        for name, aliases in projects.items():
            for alias in [name, *aliases]:
                self._project[alias.lower()] = name
        # Longest first, so a longer name wins over a shorter one inside it.
        names = sorted(self._project, key=len, reverse=True)
        self._names_re = re.compile("|".join(_name_pattern(n) for n in names) or r"(?!)", re.I)

    @property
    def names(self):
        """Project names in file order."""
        return list(dict.fromkeys(self._project.values()))

    def _find(self, text):
        return list(dict.fromkeys(self._project[m.group().lower()] for m in self._names_re.finditer(text)))

    def classify(self, title, pr_refs=()):
        """Projects of an item, in the order they appear. Never empty.

        Judged on the masked title, so raw and stored titles give the same answer.
        """
        title = mask_title(title)
        prefix = _PREFIX_RE.match(title)
        found = (prefix and self._find(prefix.group(1))) or self._find(title)
        if not found:
            repos = [parts[1] for parts in map(pr_ref_parts, pr_refs or []) if parts]
            found = list(dict.fromkeys(self._project.get(r.lower()) or mask_text(r) for r in repos))
        return found or [UNCATEGORIZED]

    def short_title(self, title, project):
        """Title for a card: without a leading part that only repeats project names
        and without work terms at the end. Used by the wall and the board."""
        prefix = _PREFIX_RE.match(title)
        if prefix and self._find(prefix.group(1)) and \
                _JOINERS_RE.fullmatch(self._names_re.sub("", prefix.group(1))):
            rest = title[prefix.end():]
        else:
            own = re.match(r"\s*" + _name_pattern(project), title, re.I)
            rest = re.sub(r"^\s*(?:[-–—|]\s+)?", "", title[own.end():]) if own else ""
            if _CONTINUES_RE.match(rest):  # "A 和 B ..." reads wrong without the A
                rest = ""
        return clean_title(rest.strip() or title) or title


def parse(text):
    lines = text.splitlines()

    def at(lineno, why):
        return ProjectFileError("第 %d 行「%s」%s" % (lineno, lines[lineno - 1].strip()[:40], why))

    for i, line in enumerate(lines, 1):
        # configparser would silently join an indented line to the one above it.
        if line[:1].isspace() and line.strip() and not line.strip().startswith("#"):
            raise at(i, "開頭有多餘的空格，請刪掉行首的空格")
    cp = configparser.ConfigParser(delimiters=("=",), comment_prefixes=("#",), inline_comment_prefixes=("#",),
                                   interpolation=None, default_section="")
    cp.optionxform = str
    try:
        cp.read_string(text)
    except configparser.MissingSectionHeaderError as e:
        raise at(e.lineno, "前面少了 [%s] 這一行" % SECTION)
    except configparser.ParsingError as e:
        raise at(e.errors[0][0], "看不懂，每行要寫成「專案名稱 = 別名, 別名」，等號用半形 =")
    except (configparser.DuplicateOptionError, configparser.DuplicateSectionError) as e:
        raise at(e.lineno, "重複了，同一個名稱只能寫一次")
    if cp.sections() != [SECTION]:
        raise ProjectFileError("段落名稱只能有一個 [%s]，現在是：%s" % (
            SECTION, "、".join("[%s]" % s for s in cp.sections()) or "沒有"))

    projects, seen = {}, {}
    for name, value in cp.items(SECTION):
        aliases = [a.strip() for a in re.split(r"[,，、]", value) if a.strip()]
        for alias in [name, *aliases]:
            if len(alias) < 2:
                raise ProjectFileError("「%s」這一行的「%s」太短，每個名稱至少要 2 個字" % (name, alias))
            if alias == UNCATEGORIZED:
                raise ProjectFileError("「%s」是保留的名稱，不能拿來當專案或別名" % UNCATEGORIZED)
            if alias.lower() in seen:
                raise ProjectFileError("「%s」重複了，同時寫在「%s」和「%s」" % (alias, seen[alias.lower()], name))
            seen[alias.lower()] = name
        projects[name] = aliases
    if not projects:
        raise ProjectFileError("[%s] 底下沒有任何專案" % SECTION)
    return ProjectMap(projects)


def load(path=DEFAULT_PATH):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return parse(f.read())
    except FileNotFoundError:
        return ProjectMap({})  # no names: projects come from the PR repo, else 未分類
    except UnicodeDecodeError:
        raise ProjectFileError("檔案不是 UTF-8 編碼，請用 UTF-8 重新存檔")
    except OSError as e:
        raise ProjectFileError("檔案打不開（%s）" % e.strerror)
