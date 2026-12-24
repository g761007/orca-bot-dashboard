"""What the overview shows first: questions for the owner, then the longest waits.

The question comes from the board and the reason from the wall, so all pages
say the same about an item.
"""
from .board import question_to_owner
from .wall import is_overdue, waiting_note

NEEDS_LIMIT, WAITING_LIMIT = 5, 3


def build_priority(view, data, project_map, load_content):
    """view: from metrics.build_view. load_content: as in board.build_board."""
    items = {it["number"]: it for it in data["items"]}

    def oldest(status, limit):
        rows = [r for r in view["items"] if r["status"] == status]
        rows.sort(key=lambda r: (r["status_since"] is None, r["status_since"] or 0, r["number"]))
        for r in rows[:limit]:
            title = project_map.short_title(r["title"], r["projects"][0]) if project_map else r["title"]
            yield r, {"number": r["number"], "title": title}

    needs_you, waiting = [], []
    for _, row in oldest("needs_you", NEEDS_LIMIT):
        row["question"], row["questions"] = question_to_owner(load_content(row["number"]))
        needs_you.append(row)
    for r, row in oldest("waiting", WAITING_LIMIT):
        row["note"] = waiting_note(items[r["number"]], data["events"].get(r["number"]))
        row["overdue"] = is_overdue(r["status_since"], view["now"])
        waiting.append(row)
    return {"needs_you": needs_you, "waiting": waiting}
