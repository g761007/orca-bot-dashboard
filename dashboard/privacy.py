"""Masking of item text (titles and stored content) and PR references.

Every rule replaces only the secret itself, so the sentence around it stays
readable. The rules look for shapes and can miss something; a text that only
talks about passwords or tokens must not change. tests/test_privacy.py has
examples of both.
"""
import re
from functools import lru_cache

MASKED = "[已遮蔽]"

# "\b" would not do in front: Python counts Chinese characters as letters, so
# there is no such border between them and a key.
_START = r"(?<![A-Za-z0-9_])"

_PEM_RE = re.compile(
    r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----"
    r"(?:(?:(?!-----).)+-----END [A-Z0-9 ]+-----"  # a whole block
    r"|(?:\s|\\[nr])*(?:[A-Za-z0-9+/=]{16,}(?:\s|\\[nr])*)+)", re.S)  # or one that was cut off

_TOKEN_RE = re.compile(_START + r"(?:" + "|".join((
    r"(?:sk-|gh[oprsu]_|github_pat_|xox[abeoprs]-|AKIA)[A-Za-z0-9_\-]{8,}",
    r"ASIA[A-Z0-9]{16}(?![A-Za-z0-9])",
    r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}(?:\.[A-Za-z0-9_\-]+)*",  # JWT
    r"AIza[A-Za-z0-9_\-]{30,}|ya29\.[A-Za-z0-9_\-]{20,}|GOCSPX-[A-Za-z0-9_\-]{20,}|1//0[A-Za-z0-9_\-]{30,}",  # Google
    r"(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}|whsec_[A-Za-z0-9+/=]{24,}",  # Stripe
    r"glpat-[A-Za-z0-9_\-]{20,}|xapp-[A-Za-z0-9\-]{20,}",
    r"npm_[A-Za-z0-9]{30,}|pypi-[A-Za-z0-9_\-]{50,}|hf_[A-Za-z0-9]{30,}",
    r"lin_api_[A-Za-z0-9]{30,}|ntn_[A-Za-z0-9]{40,}|SG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{32,}",
    r"[0-9]{8,10}:AA[A-Za-z0-9_\-]{33}(?![A-Za-z0-9_\-])",  # Telegram
)) + ")")

_WEBHOOK_RE = re.compile(
    r"(https://(?:hooks\.slack\.com/(?:services|workflows|triggers)"
    r"|(?:[a-z]+\.)?discord(?:app)?\.com/api/(?:v[0-9]+/)?webhooks)/)[A-Za-z0-9/_\-]{16,}")

_AUTH_RE = re.compile(
    _START + r"((?i:bearer)\s+(?=[A-Za-z0-9._~+/=\-]*[0-9])(?=[A-Za-z0-9._~+/=\-]{16})"
    r"|(?i:authorization[\"']?\s*[:=]\s*[\"']?(?:basic|digest|token))\s+(?=[A-Za-z0-9._~+/=\-]*(?:[0-9=]|[a-z][A-Z])))"
    r"[A-Za-z0-9._~+/=\-]{8,}(?<![.])")

# scheme://user:password@host, but not the "user:password" of a manual.
_URL_PASSWORD_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9+.\-]{1,20}://[^\s/:@\[\]<>\"']{0,200}:)"
    r"(?!(?i:password|passwd|pass|pwd|pw|secret|token|x+|\*+|\.+)@)[A-Za-z0-9._~!*+=%^&\-]{1,200}(?=@)")

# A named value: password=..., "apiKey": "...", --token ... It has to look like a secret, so it needs
# a digit, and must not be a placeholder, code, a path, a file name, a version or a date.
# "KEY= OTHER=1" sets KEY to nothing, so an equals sign has a space on both sides or on none.
_SEPARATOR = (r"[\"'`*_]{0,3}(?:[ \t]*(?::=|=>|[:：])[ \t]*|[ \t]+[=＝][ \t]+|[=＝])"
              r"(?:[*_]{1,3}[ \t]*)?[\"'`]{0,3}")
_CHAR = r"[A-Za-z0-9._~!@#$%^*+=/:?\-]"
_VALUE = (
    r"(?![$<{*%.~/\[(])"
    r"(?![a-z]+:?/)"                                            # projects/1/x, https://
    r"(?![A-Za-z_][\w\-]*(?:\.[A-Za-z_][\w\-]*)+(?![\w.\-]))"   # config.db1.key, secrets1.yaml
    r"(?![a-z]+(?:[_\-](?:[a-z]+|[0-9]{1,3}))+(?![\w\-]))"      # my_secret_2
    r"(?!v?[0-9]+(?:[.\-][0-9]+)+(?![\w.\-]))"                  # 1.2.3, 2026-12-24
    r"(?!" + _CHAR + r"{0,200}[(\[{])(?=" + _CHAR + r"{0,200}[0-9])"  # sha256(value); not to the end of a long text
)
_REST = r"(?:" + _CHAR + r"|&(?!\w+=))"  # "&next=" begins another value
_NAMED_RE = re.compile(
    r"((?:(?i:password|passwd|passphrase|pwd|secret|api[_\- ]?key"
    r"|(?:access|secret|account|private|client)[_\-]?(?:access[_\-]?)?key"
    r"|(?:access|auth|refresh|session|id)[_\-]?token)|密碼|密码|口令|金鑰)" + _SEPARATOR +
    r"|--(?i:password|passwd|api-key|secret|client-secret)[ \t]+[\"']?)" + _VALUE + _REST + r"{6,}(?<![.:!?])")
_TOKEN_VALUE_RE = re.compile(
    r"((?<![A-Za-z])(?i:token)" + _SEPARATOR + r"|--(?i:token)[ \t]+[\"']?)"
    r"(?=[^\s]{0,200}[A-Za-z])" + _VALUE + _REST + r"{20,}(?<![.:!?])")

# "password is ...", 密碼是..., 密碼為... is how sentences go on that hold no password. So there is more
# that it must not be: 8 characters, 12-digit, 16chars; base64-encoded, PBKDF2-SHA256; 100000 times.
_SENTENCE_RE = re.compile(
    r"(" + _START + r"(?i:password|passwd|passphrase|pwd)[ \t]+is|(?:密碼|密码|口令)[ \t]*[是為为])"
    r"([ \t]*[:：]?[ \t]*[\"'`「『“]?)"
    r"(?![0-9]{1,3}[\-_]?[a-z]+(?:[\-_][a-z]+)*(?![\w\-]))"
    r"(?![A-Za-z]+[0-9]{0,3}(?:[\-_/][A-Za-z]+[0-9]{0,3})+(?![\w\-]))"
    r"(?!(?i:1password|argon2\w*))"
    r"(?=" + _CHAR + r"{0,200}[A-Za-z]|[0-9]+(?![\w \t]))" + _VALUE + _REST + r"{8,}(?<![.:!?])")

_HOME_RE = re.compile(r"/(?:Users|home)/[^/\s]+")
# The same folder in an address, on Windows, and as Claude names its project folders.
_OTHER_HOME_RE = re.compile(r"%2F(?:Users|home)%2F[^%/\s\"'&]+|(?<![A-Za-z0-9])[A-Za-z]:\\Users\\[^\\\s\"'/:*?<>|]+"
                            r"|(?<![^\s/\"'`(\[=:])-Users-[A-Za-z0-9.]+")
_UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_HANDLE_RE = re.compile(
    r"(?:orca_session_id:|dispatch:|structworker_|term_|run_|ctx_|task_|wf_|msg_)[A-Za-z0-9_:\-]+"
)
# Inside a long run of letters only 64 characters are tried, or a text without "@" would be read
# to its end again from every one of them.
_MAIL_CHAR = r"[A-Za-z0-9._%+\-]"
_EMAIL_RE = re.compile(r"(?:(?<!" + _MAIL_CHAR + r")" + _MAIL_CHAR + r"+|" + _MAIL_CHAR + r"{1,64})"
                       r"@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
# Hex runs of 7+ chars with at least one digit and one letter look like commit
# hashes or digests.
_HASH_RE = re.compile(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,64}\b")

_PR_REF_RE = re.compile(r"^([A-Za-z0-9_.\-]+)/([A-Za-z0-9_.\-]+)#(\d+)$")


def _mask_block(m):
    """A text can name both lines without a key between them."""
    return MASKED if re.search(r"[A-Za-z0-9+/=]{16}", m.group()[40:]) else m.group()


# (what it finds, pattern, replacement), in this order: an address with a password looks like a mail address.
RULES = (
    ("private key", _PEM_RE, _mask_block),
    ("key", _TOKEN_RE, MASKED),
    ("webhook", _WEBHOOK_RE, r"\1" + MASKED),
    ("authorization", _AUTH_RE, r"\1" + MASKED),
    ("password in an address", _URL_PASSWORD_RE, r"\1" + MASKED),
    ("named secret", _NAMED_RE, r"\1" + MASKED),
    ("named token", _TOKEN_VALUE_RE, r"\1" + MASKED),
    ("password in a sentence", _SENTENCE_RE, r"\1\2" + MASKED),
    ("mail address", _EMAIL_RE, "[email]"),
    ("home folder", _HOME_RE, "~"),
    ("home folder, other forms", _OTHER_HOME_RE, "~"),
    ("uuid", _UUID_RE, "[id]"),
    ("orca id", _HANDLE_RE, "[id]"),
    ("hash", _HASH_RE, "[hash]"),
)


def mask_text(text):
    """Remove keys and passwords, local paths, internal ids and hashes."""
    s = text or ""
    for _, pattern, replacement in RULES:
        s = pattern.sub(replacement, s)
    return s


# For titles from the database, which every request needs again. They were masked when they were
# stored and this only makes sure, so the cache holds nothing secret. Not for texts from Orca.
mask_title = lru_cache(maxsize=4096)(mask_text)


def pr_ref_parts(ref):
    m = _PR_REF_RE.match(ref or "")
    return m.groups() if m else None


def pr_url(ref):
    """Build a GitHub PR URL only from a well-formed owner/repo#n reference."""
    parts = pr_ref_parts(ref)
    if not parts:
        return None
    owner, repo, num = parts
    return "https://github.com/%s/%s/pull/%s" % (owner, repo, num)
