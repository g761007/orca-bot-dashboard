"""Masking of item text (titles and stored content) and PR references."""
import re

_HOME_RE = re.compile(r"/(?:Users|home)/[^/\s]+")
_UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_HANDLE_RE = re.compile(
    r"(?:orca_session_id:|dispatch:|structworker_|term_|run_|ctx_|task_|wf_|msg_)[A-Za-z0-9_:\-]+"
)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
_TOKEN_RE = re.compile(r"\b(?:sk-|ghp_|gho_|ghs_|github_pat_|xox[abpr]-|AKIA)[A-Za-z0-9_\-]{8,}")
# Hex runs of 7+ chars with at least one digit and one letter look like commit
# hashes or digests.
_HASH_RE = re.compile(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,64}\b")

_PR_REF_RE = re.compile(r"^([A-Za-z0-9_.\-]+)/([A-Za-z0-9_.\-]+)#(\d+)$")


def mask_text(text):
    """Remove local paths, internal ids, token-like strings and hashes."""
    if not text:
        return text or ""
    s = _TOKEN_RE.sub("[已遮蔽]", text)
    s = _EMAIL_RE.sub("[email]", s)
    s = _HOME_RE.sub("~", s)
    s = _UUID_RE.sub("[id]", s)
    s = _HANDLE_RE.sub("[id]", s)
    s = _HASH_RE.sub("[hash]", s)
    return s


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
