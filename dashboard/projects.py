"""Which project an item belongs to, by the names in the optional projects.ini.

The file is read on every request, so an edit shows up on the next page load
and also applies to items already in the database (projects are never stored).
"""
import configparser
import os
import re

from .messages import Problem
from .privacy import mask_text, mask_title, pr_ref_parts
from .text import clean_title

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "projects.ini")
SECTIONS = ("專案", "projects")  # either one
# The group of items without a project. It is part of addresses (/project?name=未分類), so it stays
# the same in every language; the pages show a translated name for it.
UNCATEGORIZED = "未分類"

# Text before the first colon; "https://..." is a URL, not a prefix.
_PREFIX_RE = re.compile(r"\s*([^：:\n]+)[：:](?!//)")
_JOINER = r"(?:[\s、,，&＆+＋/／・和與跟及とや]|および|\band\b)"
_JOINERS_RE = re.compile(_JOINER + "*", re.I)
# What follows the name belongs to it: "A 的…", "A の…", "A's …", "A for …".
_CONTINUES_RE = re.compile(_JOINER + r"|[的のはがをにでへも]|から|まで|['’]s\b|(?:or|of|for|in|on|to|with|vs|is|are|has)\b", re.I)


class ProjectFileError(Problem):
    """projects.ini cannot be used."""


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

    def as_dict(self):
        """As it was given to __init__, in lower case; the name itself is among its aliases."""
        out = {}
        for alias, name in self._project.items():
            out.setdefault(name, []).append(alias)
        return out

    def aliases(self, name):
        """The name and its aliases in lower case; a project that is not in the file has only its name."""
        return set(self.as_dict().get(name, [name.lower()]))

    def owner(self, name):
        """The project in the file that has this name or alias, or None."""
        return self._project.get(name.lower())

    def of_repos(self, pr_refs):
        """The projects of the repositories of these pull requests."""
        repos = [parts[1] for parts in map(pr_ref_parts, pr_refs or []) if parts]
        return list(dict.fromkeys(self._project.get(r.lower()) or mask_text(r) for r in repos))

    def _find(self, text):
        found = (m.group() for m in self._names_re.finditer(text))
        # re.I also takes "ſ" for "s", which lower() does not
        return list(dict.fromkeys(filter(None, (self._project.get(n.lower()) or self._project.get(n.casefold()) for n in found))))

    def classify(self, title, pr_refs=()):
        """Projects of an item, in the order they appear. Never empty.

        Judged on the masked title, so raw and stored titles give the same answer.
        """
        title = mask_title(title)
        prefix = _PREFIX_RE.match(title)
        found = (prefix and self._find(prefix.group(1))) or self._find(title)
        return found or self.of_repos(pr_refs) or [UNCATEGORIZED]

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

    def at(lineno, code):
        return ProjectFileError(code, line=lineno, text=lines[lineno - 1].strip()[:40])

    for i, line in enumerate(lines, 1):
        # configparser would silently join an indented line to the one above it.
        if line[:1].isspace() and line.strip() and not line.strip().startswith("#"):
            raise at(i, "ini_indent")
    cp = configparser.ConfigParser(delimiters=("=",), comment_prefixes=("#",), inline_comment_prefixes=("#",),
                                   interpolation=None, default_section="")
    cp.optionxform = str
    try:
        cp.read_string(text)
    except configparser.MissingSectionHeaderError as e:
        raise at(e.lineno, "ini_no_section")
    except configparser.ParsingError as e:
        raise at(e.errors[0][0], "ini_syntax")
    except (configparser.DuplicateOptionError, configparser.DuplicateSectionError) as e:
        raise at(e.lineno, "ini_repeated")
    found = cp.sections()
    if not found:
        raise ProjectFileError("ini_nothing")
    if set(found) == set(SECTIONS):  # which one counts would be a guess
        raise ProjectFileError("ini_both")
    if len(found) > 1 or found[0] not in SECTIONS:
        raise ProjectFileError("ini_section", found=["[%s]" % s for s in found])

    projects, seen = {}, {}
    for name, value in cp.items(found[0]):
        aliases = [a.strip() for a in re.split(r"[,，、]", value) if a.strip()]
        for alias in [name, *aliases]:
            if len(alias) < 2:
                raise ProjectFileError("ini_short", name=name, alias=alias)
            if alias == UNCATEGORIZED:
                raise ProjectFileError("ini_reserved", alias=alias)
            if alias.lower() in seen:
                raise ProjectFileError("ini_two_projects", alias=alias, first=seen[alias.lower()], second=name)
            seen[alias.lower()] = name
        projects[name] = aliases
    if not projects:
        raise ProjectFileError("ini_empty", section=found[0])
    return ProjectMap(projects)


def load(path=DEFAULT_PATH):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return parse(f.read())
    except FileNotFoundError:
        return ProjectMap({})  # no names: projects come from the PR repo, else 未分類
    except UnicodeDecodeError:
        raise ProjectFileError("ini_encoding")
    except OSError as e:
        raise ProjectFileError("ini_unreadable", reason=e.strerror)
