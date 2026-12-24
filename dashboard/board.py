"""Project board: one project, one column of cards per status.

Which items are shown, their order and the filters come from the wall, so the
two pages cannot disagree. This adds what a card has room for and a lane has not.
"""
from .metrics import ALL_STATUSES, OPEN_STATUSES, last_activity
from .privacy import pr_url
from .projects import UNCATEGORIZED
from .text import first_sentence, owner_question
from .wall import _cell, build_wall

COLUMNS = OPEN_STATUSES + ("closed",)
CLOSED_LIMIT = 5  # shown before "還有 N 件"


def latest_line(content):
    """First sentence of the newest comment, else of the description, else ""."""
    comments = [e["text"] for e in content["events"] if e["kind"] == "commented"]
    return first_sentence(comments[-1] if comments else None) or first_sentence(content["description"])


def question_to_owner(content):
    """(question, how many) asked when the item last became needs_you, or (None, 0).

    There is no field for it: Orca stores the question as a comment made at the
    same moment as the status change. An older comment is never used instead.
    """
    asked_at = next((e["at"] for e in reversed(content["events"]) if e["to_status"] == "needs_you"), None)
    for e in content["events"]:
        if e["kind"] == "commented" and e["at"] == asked_at and e["text"]:
            return owner_question(e["text"])
    return None, 0


def _card(row, item, events, load_content):
    card = {k: row[k] for k in ("number", "title", "full_title", "bot", "status", "since")}
    card["updated_at"] = last_activity(item, events)
    card["prs"] = [{"ref": r, "url": pr_url(r)} for r in item.get("pr_refs") or [] if pr_url(r)]
    if row["status"] == "waiting":
        card["note"] = row["note"]
    elif row["status"] == "needs_you":
        card["note"], card["questions"] = question_to_owner(load_content(row["number"]))
    elif row["status"] in OPEN_STATUSES:
        card["note"] = latest_line(load_content(row["number"]))
    return card


def build_board(data, now_ms, project_map, project, load_content, closed="7", bot=None):
    """load_content(number) returns the stored text of one item (store.load_item_content)."""
    items = {it["number"]: it for it in data["items"]}
    activity = dict.fromkeys(project_map.names + [UNCATEGORIZED], 0)
    unknown_open = 0
    for it in items.values():
        names = project_map.classify(it.get("title"), it.get("pr_refs"))
        for name in names:
            last = last_activity(it, data["events"].get(it["number"]))
            activity[name] = max(activity.get(name, 0), last or 0)
        if project in names and it.get("status") not in ALL_STATUSES and bot in (None, "", it.get("bot") or "未知"):
            unknown_open += 1
    board = {"now": now_ms, "project": project, "found": project in activity, "closed": closed, "bot": bot or "",
             # latest activity first; 未分類 is not a project, so it comes last
             "projects": sorted(activity, key=lambda n: (n == UNCATEGORIZED, -activity[n], n))}
    if not board["found"]:
        return board

    wall = build_wall(data, now_ms, project_map, closed, bot)
    cells = next((l["cells"] for l in wall["lanes"] if l["name"] == project), None) or \
        {"closed": p["closed"] for p in wall["idle"] if p["name"] == project}
    board["unknown_open"] = unknown_open
    board["columns"] = {}
    for column in COLUMNS:
        cards = [_card(r, items[r["number"]], data["events"].get(r["number"]), load_content)
                 for r in (cells[column]["items"] if column in cells else [])]
        board["columns"][column] = _cell(cards, CLOSED_LIMIT if column == "closed" else len(cards))
    return board
