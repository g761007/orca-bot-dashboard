"""What the program has to tell the reader when something is wrong: a code and values, not a sentence.

The pages have a sentence for every code in the reader's language, under "server.<code>" in
static/words/. The sentences here are the English ones once more, for the terminal; a test compares
them. Values are text from outside: a path, a line of projects.ini, the name of an error.
"""
import json

from .privacy import mask_text

ENGLISH = {
    "orca_missing": "the orca command was not found; set ORCA_BIN to its full path",
    "orca_not_run": "{path} could not be run ({reason}); set ORCA_BIN to the full path of the orca command",
    "orca_timeout": "orca {command} took too long",
    "orca_failed": "orca {command} failed (exit {exit})",
    "orca_not_json": "orca {command} did not answer with JSON",
    "orca_error": "orca {command} reported an error",
    "orca_odd": "orca {command} gave an answer that this version does not understand",
    "item_unreadable": "the answer from orca for item #{number} could not be understood ({type})",
    "sync_running": "another sync is still running",
    "unexpected": "{detail}",
    "db_not_written": "the database could not be written, another program may be using it ({reason})",
    "db_not_read": "The database cannot be read right now, another program may be using it. This page tries again every minute.",
    "data_not_read": "The data cannot be read right now. This page tries again every minute.",
    "not_found": "There is nothing at this address.",
    "other_host": "Only the addresses 127.0.0.1 and localhost are allowed.",
    "other_site": "Requests from other websites are refused.",
    # projects.ini
    "ini_indent": "line {line}, “{text}”, begins with spaces; remove them",
    "ini_no_section": "the line [projects] is missing before line {line}, “{text}”",
    "ini_syntax": "line {line}, “{text}”, is not in the form “name = alias, alias”",
    "ini_repeated": "line {line}, “{text}”, is a repeat; each name can be listed only once",
    "ini_section": "there must be one section, [projects], but the file has {found}",
    "ini_nothing": "there must be one section, [projects], but the file has none",
    "ini_both": "use either [projects] or [專案], not both",
    "ini_short": "“{alias}” in the line of “{name}” is too short; names need at least 2 characters",
    "ini_reserved": "“{alias}” is reserved and cannot be the name or alias of a project",
    "ini_two_projects": "“{alias}” is listed for two projects, “{first}” and “{second}”",
    "ini_empty": "there are no projects under [{section}]",
    "ini_encoding": "the file is not in UTF-8; save it again as UTF-8",
    "ini_unreadable": "the file cannot be opened ({reason})",
    # settings.json; only the settings page shows these
    "settings_gone": "the file settings.json is gone, although settings were saved before",
    "settings_unreadable": "the file settings.json cannot be opened ({reason})",
    "settings_syntax": "line {line} of settings.json is not valid JSON",
    "settings_invalid": "a value in the settings is not allowed ({where})",
    "settings_changed": "The settings, projects.ini or the projects have changed in the meantime. Nothing was saved.",
    "settings_not_written": "the settings could not be saved ({reason})",
    "settings_request": "This request to save settings is not allowed.",
}
OLD_TEXT = "old_text"  # a sentence that an older version stored, in Chinese


class Problem(Exception):
    """str() is the English sentence, data() is what the pages get."""

    def __init__(self, code, **values):
        super().__init__(ENGLISH[code].format(**{
            k: ", ".join(v) if isinstance(v, list) else v for k, v in values.items()}))
        self.code, self.values = code, values

    def data(self):
        return dict(self.values, code=self.code)


def to_text(problems):
    """For the error column of a sync. Each value is masked on its own, so the JSON stays whole."""
    return json.dumps([{k: mask_text(v) if isinstance(v, str) else v for k, v in p.data().items()}
                       for p in problems], ensure_ascii=False)


def from_text(text):
    """[{"code": …, values}] from the error column, or None without an error."""
    if text is None:
        return None
    try:
        problems = json.loads(text)
    except ValueError:
        problems = None
    if isinstance(problems, list) and problems and all(isinstance(p, dict) and "code" in p for p in problems):
        return problems
    return [{"code": OLD_TEXT, "text": text}]
