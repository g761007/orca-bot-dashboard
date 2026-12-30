"""Pictures in comments: what is stored of them, that older comments get theirs once, and that
nothing but a real picture out of Orca's folder ever reaches a page. All pictures are made here."""
import contextlib
import http.client
import io
import json
import os
import re
import sqlite3
import tempfile
import threading
import unittest
import zlib
from http.server import ThreadingHTTPServer
from unittest import mock
from urllib.parse import urlencode

from dashboard import pictures, server, store, sync
from dashboard.orca_cli import OrcaError
from tests.fixtures import FakeCli, raw_event, raw_item

SECRET = "SECRET-PLACE"  # stands in every path, and may never get out


def _chunk(tag, data):
    return len(data).to_bytes(4, "big") + tag + data + zlib.crc32(tag + data).to_bytes(4, "big")


IDAT = zlib.compress(b"\0\xff\0\0")
PNG = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", b"\0\0\0\1\0\0\0\1\x08\2\0\0\0") + _chunk(b"IDAT", IDAT) + _chunk(b"IEND", b"")
_FCTL = b"\0\0\0%c" + b"\0\0\0\1" * 2 + b"\0" * 14
APNG = PNG[:33] + _chunk(b"acTL", b"\0\0\0\2\0\0\0\0") + _chunk(b"fcTL", _FCTL % 0) + \
    _chunk(b"IDAT", IDAT) + _chunk(b"fcTL", _FCTL % 1) + _chunk(b"fdAT", b"\0\0\0\2" + IDAT) + _chunk(b"IEND", b"")


def _jpeg(*sizes, between=b""):
    return b"\xff\xd8\xff\xe0\0\x10JFIF" + b"\0" * 10 + between + b"".join(
        b"\xff\xc2\0\x0b\x08" + height.to_bytes(2, "big") + width.to_bytes(2, "big") + b"\1\1\x11\0" for width, height in sizes) + \
        b"\xff\xda\0\x08\1\1\0\0\x3f\0" + b"\0" * 9


JPEG = _jpeg((1, 1))


def _gif(frames, own_colours=False):
    start = b"GIF89a\1\0\1\0\x80\0\0" + b"\xff\0\0\0\0\xff" + b"\x21\xff\x0bNETSCAPE2.0\3\1\0\0\0"
    colours = b"\1\2\3\4\5\6" if own_colours else b""
    frame = b"\x21\xf9\4\0\5\0\0\0" + b"\x2c\0\0\0\0\1\0\1\0" + (b"\x80" if own_colours else b"\0") + colours + b"\2\2\x44\1\0"
    return start + frame * frames + b";"


VP8L = b"VP8L\x0d\0\0\0\x2f\0\0\0\x10\x07\x10\x11\x11\x88\x88\xfe\x07\0\0"


def _webp(*chunks):
    body = b"WEBP" + b"".join(chunks)
    return b"RIFF" + len(body).to_bytes(4, "little") + body


WEBP = _webp(VP8L)
_ANMF = b"ANMF" + (16 + len(VP8L)).to_bytes(4, "little") + b"\0" * 6 + b"\4\0\0\3\0\0" + b"\x64\0\0\0" + VP8L
MOVING_WEBP = _webp(b"VP8X\x0a\0\0\0\2\0\0\0\7\0\0\7\0\0", b"ANIM\6\0\0\0" + b"\0" * 6, _ANMF, _ANMF)
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.join(os.path.realpath(tmp.name), SECRET)
        self.folder = os.path.join(self.home, *pictures.FOLDER)
        os.makedirs(os.path.join(self.folder, "chat"))
        patch = mock.patch.object(pictures, "HOME", self.home)
        patch.start()
        self.addCleanup(patch.stop)
        self.db = os.path.join(tmp.name, "t.sqlite3")
        self.log = []

    def put(self, name, content, folder="chat"):
        path = os.path.join(self.folder, folder, name)
        with open(path, "wb") as f:
            f.write(content)
        return {"path": path, "name": name, "bytes": len(content)}

    def cli(self, *comments, item=1):
        """An Orca with one item, whose comments have these lists of images."""
        events = [raw_event("e%d" % (item * 100 + n), "commented", 1000 + n, {"text": "Text %d" % n, "images": images} if images else {"text": "Text %d" % n})
                  for n, images in enumerate(comments, 1)]
        events.insert(0, raw_event("e%d" % (item * 100), "made", 1000, {"status": "planned"}))
        return FakeCli({"Nova": [raw_item(item, "Nova", "A", "planned", 1000, last_event=events[-1]["id"])]}, {item: events}, [])

    def sync(self, cli):
        self.assertEqual(sync.run_sync(self.db, cli=cli, log=self.log.append, workers=1), (True, None))
        return cli

    @contextlib.contextmanager
    def conn(self):
        conn = store.connect(self.db)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def stored(self, item=1):
        with self.conn() as conn:
            return [e["images"] for e in store.load_item_content(conn, item)["events"] if e["kind"] == "commented"]


def together(*clis):
    """One Orca out of several with an item each."""
    items = [i for c in clis for i in c.items_by_bot["Nova"]]
    return FakeCli({"Nova": items}, {n: e for c in clis for n, e in c.events_by_item.items()}, [])


class StoreTest(Case):
    def test_only_the_place_inside_the_folder_is_stored(self):
        self.sync(self.cli([self.put("a.png", PNG), {"path": self.home + "/other.png", "name": "other.png", "bytes": 3}], None))
        self.assertEqual(self.stored(), [[{"file": "chat/a.png", "name": "a.png", "bytes": len(PNG)},
                                          {"file": None, "name": "other.png", "bytes": 3}], []])
        raw = b""
        for end in ("", "-wal"):
            if os.path.exists(self.db + end):
                with open(self.db + end, "rb") as f:
                    raw += f.read()
        self.assertIn(b"chat/a.png", raw)
        self.assertNotIn(SECRET.encode(), raw)

    def test_places_that_lead_elsewhere_are_not_stored(self):
        inside = self.folder + "/"
        for path in (inside + "../bot-items.sqlite", inside + "chat/../../x.png", inside + "chat//a.png", inside, inside + "chat/",
                     inside + "./a.png", inside + "a\0.png", self.folder + "-other/a.png", "chat/a.png", "", None, 7, ["x"]):
            with self.subTest(path=path):
                self.assertIsNone(json.loads(pictures.parse([{"path": path, "name": "a", "bytes": 1}]))[0]["file"])

    def test_names_are_masked_and_odd_values_do_no_harm(self):
        name = json.loads(pictures.parse([{"name": "ghp_" + "abcdefghijklmnop1234.png"}]))[0]["name"]
        self.assertTrue(name.startswith("[已遮蔽]"))
        for odd in (None, 7, "x", {}, {"path": "x"}):
            self.assertEqual(pictures.parse(odd), "[]")
        self.assertEqual(json.loads(pictures.parse([None, {"name": "\ud800x", "bytes": True}])),
                         [{"file": None, "bytes": None, "name": None}, {"file": None, "bytes": None, "name": "?x"}])

    def test_a_new_masking_rule_leaves_the_place_alone(self):
        folder = "12345678-1234-4abc-8def-1234567890ab"
        os.makedirs(os.path.join(self.folder, folder))
        self.sync(self.cli([self.put("a.png", PNG, folder)]))
        with self.conn() as conn:
            conn.execute("UPDATE events SET images=replace(images, '\"a.png\"', '\"me@example.com\"') WHERE images != '[]'")
            conn.execute("PRAGMA user_version=0")
        self.assertEqual(self.stored(), [[{"file": folder + "/a.png", "name": "[email]", "bytes": len(PNG)}]])

    def test_pictures_that_orca_forgets_stay_known(self):
        self.sync(self.cli([self.put("a.png", PNG)]))
        before = self.stored()
        with self.conn() as conn:
            conn.execute("UPDATE items SET content_synced=0")  # so that everything is read again
        cli = self.sync(self.cli(None))
        self.assertEqual((cli.event_calls, self.stored()), ([(1, None)], before))


class OlderCommentsTest(Case):
    """A database of the version before, which stored only the number of pictures."""

    def older(self):
        with self.conn() as conn:
            conn.execute("ALTER TABLE events DROP COLUMN images")

    def test_they_get_their_pictures_once(self):
        orca = together(self.cli([self.put("a.png", PNG)], None), self.cli(None, item=2), self.cli([self.put("b.png", PNG)], item=3))
        self.sync(orca)
        want = [self.stored(n) for n in (1, 2, 3)]
        self.older()
        orca.event_calls.clear()
        self.sync(orca)
        self.assertEqual(sorted(orca.event_calls), [(1, None), (3, None)])  # not item 2, which has none
        self.assertEqual([self.stored(1)[0], self.stored(3)], [want[0][0], want[2]])
        self.assertIn("pictures: looked up for 2 of 2 older comments", self.log)
        orca.event_calls.clear()
        self.sync(orca)
        self.assertEqual(orca.event_calls, [])

    def test_an_interrupted_run_goes_on_where_it_stopped(self):
        orca = together(*(self.cli([self.put("%d.png" % n, PNG)], item=n) for n in (1, 2, 3)))
        self.sync(orca)
        self.older()
        real, done = store.set_pictures, []

        def killed(conn, number, images):
            if done:
                raise KeyboardInterrupt
            done.append(number)
            real(conn, number, images)

        with mock.patch.object(store, "set_pictures", killed), self.assertRaises(KeyboardInterrupt):
            sync.run_sync(self.db, cli=orca, log=self.log.append, workers=1)
        self.assertEqual(len(done), 1)
        orca.event_calls.clear()
        self.sync(orca)
        self.assertEqual(sorted(orca.event_calls), [(n, None) for n in (1, 2, 3) if n not in done])
        self.assertEqual([self.stored(n)[0][0]["file"] for n in (1, 2, 3)], ["chat/1.png", "chat/2.png", "chat/3.png"])

    def failing(self, orca, codes):
        """An Orca that cannot show some items: {number: code of the error}."""
        real = orca.events

        def events(number, after=None):
            found = real(number, after)
            if number in codes:
                raise OrcaError(codes[number], command="bot item show", exit=1)
            return found

        orca.events = events
        return orca

    def asked(self, orca):
        """Which items the next sync asks for."""
        orca.event_calls.clear()
        self.sync(orca)  # which counts as a good one
        return sorted(n for n, _ in orca.event_calls)

    def test_an_item_that_cannot_be_read_stops_nothing(self):
        for code in ("orca_timeout", "orca_failed", "orca_not_json"):
            with self.subTest(code=code):
                orca = together(self.cli([self.put("a.png", PNG)]), self.cli([self.put("b.png", PNG)], item=2))
                self.sync(orca)
                self.older()
                codes = {1: code}
                self.failing(orca, codes)
                self.assertEqual([self.asked(orca) for _ in range(3)], [[1, 2], [1], [1]])
                self.assertEqual((self.stored(1), self.stored(2)[0][0]["file"]), ([None], "chat/b.png"))
                with self.conn() as conn:  # the history itself is complete, so no chart gets a gap
                    self.assertEqual(store.item_sync_state(conn, 1)["events_complete"], 1)
                codes.clear()
                self.assertEqual([self.asked(orca), self.asked(orca)], [[1], []])
                self.assertEqual(self.stored(1)[0][0]["file"], "chat/a.png")

    def test_an_item_that_orca_has_removed_is_settled_at_once(self):
        """Neither "not synced yet" for ever, nor asked for again and again."""
        for code in ("orca_failed", "orca_error", None):  # None: it answers with an empty history
            with self.subTest(code=code):
                orca = together(self.cli([self.put("a.png", PNG)] * 2), self.cli([self.put("b.png", PNG)], item=2))
                self.sync(orca)
                self.older()
                del orca.items_by_bot["Nova"][0], orca.events_by_item[1]
                self.failing(orca, {1: code} if code else {})
                self.assertEqual([self.asked(orca), self.asked(orca)], [[1, 2], []])
                self.assertEqual(self.stored(1), [[{"file": None, "bytes": None, "name": None}] * 2])
                self.assertEqual(self.stored(2)[0][0]["file"], "chat/b.png")

    def test_what_does_not_prove_that_an_item_was_removed(self):
        orca = self.cli([self.put("a.png", PNG)])
        self.sync(orca)
        self.older()
        orca.items_by_bot["Nova"] = []
        real, codes = orca.bots, {1: "orca_timeout"}
        self.failing(orca, codes)
        self.assertEqual((self.asked(orca), self.stored()), ([1], [None]))  # only slow
        codes[1], calls = "orca_failed", []

        def closing():  # Orca answers at the start of the sync, and then no more
            calls.append(1)
            if len(calls) > 1:
                raise OrcaError("orca_failed", command="bot list", exit=1)
            return real()

        with mock.patch.object(orca, "bots", closing):
            self.assertEqual((self.asked(orca), self.stored(), len(calls)), ([1], [None], 2))
        codes.clear()  # the list does not have it, but it can still be read, as with a bot that was removed
        self.assertEqual((self.asked(orca), self.stored()[0][0]["file"]), ([1], "chat/a.png"))

    def test_a_slow_orca_does_not_keep_the_sync_long(self):
        orca = together(*(self.cli([self.put("%d.png" % n, PNG)], item=n) for n in range(1, 21)))
        self.sync(orca)
        self.older()
        codes = dict.fromkeys(range(1, 21), "orca_timeout")
        self.failing(orca, codes)
        self.assertEqual(len(self.asked(orca)), sync.PICTURES_TIMEOUTS)
        for n in range(1, 21):
            self.assertEqual(self.stored(n), [None])
        for n in range(6, 21):  # five of them stay slow, more than are tried at once
            del codes[n]
        for _ in range(20):
            self.assertLessEqual(len(self.asked(orca)), 20)
        self.assertEqual([n for n in range(1, 21) if self.stored(n) == [None]], [1, 2, 3, 4, 5])

    def test_it_stops_after_a_while_also_without_a_timeout(self):
        orca = together(*(self.cli([self.put("%d.png" % n, PNG)], item=n) for n in range(1, 6)))
        self.sync(orca)
        self.older()
        clock, real, limits = [0], sync._fetch_events, []

        def slow(cli, number, *rest):
            clock[0] += sync.PICTURES_FOR_S / 2
            limits.append(cli.timeout)
            return real(cli, number, *rest)

        with mock.patch.object(sync, "_fetch_events", slow), mock.patch.object(sync.time, "monotonic", lambda: clock[0]):
            self.assertEqual([len(self.asked(orca)) for _ in range(4)], [2, 2, 1, 0])
        self.assertEqual(set(limits), {sync.PICTURES_TIMEOUT_S})  # a single answer is not waited for as long as in the rest of the sync

    def test_a_comment_that_orca_no_longer_has(self):
        both = self.cli([self.put("a.png", PNG)] * 2, [self.put("b.png", PNG)])
        self.sync(both)
        self.older()
        del both.events_by_item[1][1]
        self.sync(both)
        self.assertEqual(self.stored(), [[{"file": None, "bytes": None, "name": None}] * 2, [{"file": "chat/b.png", "name": "b.png", "bytes": len(PNG)}]])

    def test_an_answer_that_stops_early_proves_nothing(self):
        orca = self.cli([self.put("a.png", PNG)], [self.put("b.png", PNG)])
        self.sync(orca)
        self.older()
        whole = orca.events_by_item[1]
        orca.events_by_item[1] = whole[:2]
        self.sync(orca)
        self.assertEqual([i and i[0]["file"] for i in self.stored()], ["chat/a.png", None])
        orca.events_by_item[1] = whole
        self.sync(orca)
        self.assertEqual([i[0]["file"] for i in self.stored()], ["chat/a.png", "chat/b.png"])

    def test_comments_that_an_older_version_adds_when_it_runs_again(self):
        orca = self.cli([self.put("a.png", PNG)])
        self.sync(orca)
        with self.conn() as conn:  # as the version before does it
            conn.execute("INSERT INTO events(item_number, event_id, kind, actor_kind, at, text) VALUES(1,'e109','commented','bot',1009,'Later\n（附圖 1 張，未保存）')")
            conn.execute("UPDATE items SET item_last_event_id='e109', events_cursor='e109'")
        orca.items_by_bot["Nova"][0]["lastEventId"] = "e109"
        orca.events_by_item[1].append(raw_event("e109", "commented", 1009, {"text": "Later", "images": [self.put("b.png", PNG)]}))
        self.sync(orca)
        self.assertEqual([i[0]["file"] for i in self.stored()], ["chat/a.png", "chat/b.png"])

    def test_the_line_stays_in_the_database_for_an_older_version(self):
        self.sync(self.cli([self.put("a.png", PNG)]))
        with self.conn() as conn:
            self.assertEqual(conn.execute("SELECT text FROM events WHERE kind='commented'").fetchone()[0], "Text 1\n（附圖 1 張，未保存）")


class PageTest(Case):
    """What the pages get, and how the texts change."""

    def page(self):
        with self.conn() as conn:
            return [e for e in pictures.for_page(store.load_item_content(conn, 1))["events"] if e["kind"] == "commented"]

    def test_pictures_instead_of_the_line(self):
        self.sync(self.cli([self.put("a.png", PNG), self.put("b.gif", _gif(2)), {"path": "/x", "name": "<b>c.png", "bytes": 1}], None))
        first, second = self.page()
        self.assertEqual((first["text"], first["images_unread"], first["images"]), ("Text 1", 0, [
            {"name": "a.png", "type": "png", "moving": False}, {"name": "b.gif", "type": "gif", "moving": True},
            {"name": "<b>c.png", "type": None, "moving": False}]))
        self.assertEqual((second["text"], second["images"]), ("Text 2", []))

    def test_until_orca_was_asked_only_the_number_is_known(self):
        self.sync(self.cli([self.put("a.png", PNG)] * 3, None))
        with self.conn() as conn:
            conn.execute("UPDATE events SET images=NULL")
        first, second = self.page()
        self.assertEqual((first["text"], first["images"], first["images_unread"]), ("Text 1", [], 3))
        self.assertEqual((second["text"], second["images_unread"]), ("Text 2", 0))

    def test_a_comment_that_only_quotes_the_line_stays_as_it_is(self):
        quote = "I read this:\n（附圖 2 張，未保存）"
        cli = self.cli(None)
        cli.events_by_item[1][1]["data"]["text"] = quote
        self.sync(cli)
        self.assertEqual((self.page()[0]["text"], self.page()[0]["images"]), (quote, []))

    def test_what_can_move_is_marked(self):
        for name, content, kind, moving in (("a.gif", _gif(1), "gif", True), ("a.png", APNG, "png", True), ("b.png", PNG, "png", False),
                                            ("a.webp", MOVING_WEBP, "webp", True), ("b.webp", WEBP, "webp", False), ("a.jpg", JPEG, "jpeg", False)):
            with self.subTest(name=name):
                file = json.loads(pictures.parse([self.put(name, content)]))[0]
                self.assertEqual(pictures.describe(file), {"name": name, "type": kind, "moving": moving})


class PathInTextTest(Case):
    """A text can name a file in Orca's folder by its whole path. The pages show the name only."""
    FOLDER = "/Library/Application Support/orca/agent-session-attachments/"

    def test_only_the_name_is_left(self):
        for home in ("~", "/Users/someone", "file:///Users/someone", pictures.os.path.expanduser("~")):
            for chat in ("chat-1/", "[id]/", "12345678-1234-4abc-8def-1234567890ab/", "", "a/b/"):
                for name in ("a.png", "Screen Shot 2026-12-30 at 1.02.03 PM.png", "截圖 1.png", "[已遮蔽].png", "no-ending"):
                    path = home + self.FOLDER + chat + name
                    for around in ("%s", "See %s, it is new", "`%s`", "[x](%s)", "圖在%s。", '"%s"', "a\n- %s\n- b"):
                        with self.subTest(path=path, around=around):
                            self.assertEqual(pictures.names_only(around % path), around % name)
        self.assertEqual(pictures.names_only("ls ~/Library/Application\\ Support/orca/agent-session-attachments/c/a.png"), "ls a.png")
        self.assertEqual(pictures.names_only("file:///Users/x/Library/Application%20Support/orca/agent-session-attachments/c/a%20b.png"), "a%20b.png")

    def test_everything_else_stays(self):
        path = "~" + self.FOLDER + "chat-1/"
        self.assertEqual(pictures.names_only(path + "a b.png and ~/Documents/x y/b.png, " + path + "c.png、~/Library/d.png /tmp/chat-1/e.png"),
                         "a b.png and ~/Documents/x y/b.png, c.png、~/Library/d.png /tmp/chat-1/e.png")
        self.assertEqual(pictures.names_only("~" + self.FOLDER + "a.png、~/other/b.png"), "a.png、~/other/b.png")
        for text in (None, "", "The folder agent-session-attachments/ is Orca's", "~" + self.FOLDER, "`~" + self.FOLDER + "chat-1/`", "~" + self.FOLDER + "chat-1/ holds them",
                     "~/Library/Application Support/orca/other/a.png", "~/x/agent-session-attachments/chat-1/a.png", "Library/Application Support/orca/agent-session-attachments/chat-1/a.png"):
            self.assertEqual(pictures.names_only(text), text)


class FirstFrameTest(Case):
    """Without play nothing gets out that could move."""

    def load(self, content, play=False):
        found = pictures.load(json.loads(pictures.parse([self.put("x", content)]))[0], play)
        return found and found[1]

    def test_the_first_frame_only(self):
        for own_colours in (False, True):
            self.assertEqual(self.load(_gif(5, own_colours)), _gif(1, own_colours))
        self.assertEqual(self.load(APNG), PNG)
        self.assertEqual(self.load(MOVING_WEBP), _webp(b"VP8X\x0a\0\0\0\x10\0\0\0\4\0\0\3\0\0", VP8L))

    def test_everything_when_somebody_presses_play(self):
        for content in (_gif(5), APNG, MOVING_WEBP):
            self.assertEqual(self.load(content, play=True), content)

    def test_pictures_that_do_not_move_are_sent_as_they_are(self):
        for content in (PNG, JPEG, WEBP):
            self.assertEqual(self.load(content), content)

    def test_broken_ones_are_not_shown_instead_of_moving(self):
        whole = _gif(2)
        for end in range(32, whole.index(b"\x2c") + 14):
            self.assertIsNone(self.load(whole[:end]), end)
        self.assertIsNone(self.load(_gif(0).ljust(60, b";")))
        self.assertIsNone(self.load(_webp(b"VP8X\x0a\0\0\0\2\0\0\0\7\0\0\7\0\0")))
        self.assertNotIn(b"acTL", self.load(APNG[:-30]))


class SizeTest(Case):
    """Small files that would take gigabytes to show, wherever in the file the size stands."""
    BIG = (12000, 12000)  # neither side is too long

    def shown(self, content, play=False):
        return pictures.load(json.loads(pictures.parse([self.put("x", content)]))[0], play) is not None

    def png(self, size, frame=None, again=b""):
        big = lambda *numbers: b"".join(n.to_bytes(4, "big") for n in numbers)
        moving = _chunk(b"acTL", big(1, 0)) + _chunk(b"fcTL", big(0, *frame, 0, 0) + b"\0" * 6) if frame else b""
        return PNG[:8] + _chunk(b"IHDR", big(*size) + b"\1\0\0\0\0") + again + moving + PNG[33:]

    def gif(self, size, *frames):
        two = lambda n: n.to_bytes(2, "little")
        return b"GIF89a" + two(size[0]) + two(size[1]) + b"\0\0\0" + b"".join(
            b"\x2c" + b"".join(map(two, frame)) + b"\0\2\2\x44\1\0" for frame in frames) + b";" + b"\0" * 9

    def vp8l(self, size):
        return b"VP8L\x0d\0\0\0\x2f" + (size[0] - 1 | size[1] - 1 << 14).to_bytes(4, "little") + VP8L[13:]

    def vp8(self, size):
        return b"VP8 \x14\0\0\0\x10\0\0\x9d\1\x2a" + b"".join(n.to_bytes(2, "little") for n in size) + b"\0" * 10

    def webp(self, size, inner, frame=None):
        three = lambda n: n.to_bytes(3, "little")
        head = b"VP8X\x0a\0\0\0" + (b"\2" if frame else b"\0") + b"\0\0\0" + three(size[0] - 1) + three(size[1] - 1)
        if frame:
            inner = b"ANMF" + (16 + len(inner)).to_bytes(4, "little") + b"\0" * 6 + three(frame[0] - 1) + three(frame[1] - 1) + b"\0" * 4 + inner
        return _webp(head, inner)

    def test_the_limits_leave_room_for_real_pictures(self):
        for size in ((6212, 2546), (1506, 10498), (6400, 6250), (2000, 20000)):
            self.assertTrue(self.shown(self.png(size)), size)
            self.assertTrue(self.shown(_jpeg(size)), size)
            self.assertTrue(self.shown(self.gif(size, (0, 0, *size))), size)
        for size in ((6401, 6250), (1, 20001), (20001, 1), (65535, 65535)):
            self.assertFalse(self.shown(self.png(size)), size)
            self.assertFalse(self.shown(_jpeg(size)), size)
            self.assertFalse(self.shown(self.gif(size, (0, 0, *size))), size)
        self.assertFalse(self.shown(self.png((2 ** 31, 2 ** 31))))
        for size, good in (((6400, 6250), True), ((6401, 6250), False), ((16383, 16383), False)):
            for content in (_webp(self.vp8(size)), _webp(self.vp8l(size)), self.webp(size, self.vp8l(size)), self.webp(size, self.vp8(size))):
                self.assertEqual(self.shown(content), good, (size, content[12:20]))

    def test_a_size_that_is_not_the_one_at_the_top_counts_too(self):
        small = (10, 10)
        for name, content, moves in (
                ("a second head of a PNG", self.png(small, again=self.png(self.BIG)[8:33]), False),
                ("a frame of a PNG", self.png(small, frame=self.BIG), True),
                ("the first frame of a GIF", self.gif(small, (0, 0, *self.BIG)), False),
                ("the place of a frame of a GIF", self.gif(small, (11990, 11990, 10, 10)), False),
                ("a later frame of a GIF", self.gif(small, (0, 0, 10, 10), (0, 0, *self.BIG)), True),
                ("the picture in a WebP", self.webp(small, self.vp8l(self.BIG)), False),
                ("the picture in a WebP, the other kind", self.webp(small, self.vp8(self.BIG)), False),
                ("a frame of a WebP", self.webp(small, self.vp8l(small), self.BIG), False),
                ("the picture in a frame of a WebP", self.webp(small, self.vp8l(self.BIG), small), False),
                ("a second size in a JPEG", _jpeg(small, self.BIG), False),
                ("a size behind bytes that a browser skips", _jpeg(self.BIG, between=b"\0"), False),
                ("the same behind bytes that say nothing", _jpeg(self.BIG, between=b"\xff\xff\xff"), False),
                ("a size inside a part that is none for a browser", _jpeg(small, between=b"\xff\0\0\x0f" + _jpeg(self.BIG)[20:33]), False)):
            with self.subTest(name=name):
                self.assertFalse(self.shown(content, play=True))
                self.assertEqual(self.shown(content), moves)  # the first frame alone can be fine
        for content in (_jpeg(small), _jpeg(small, between=b"\xff\xff\xff"), self.gif(small, (0, 0, 10, 10), (0, 0, 10, 10)), self.png(small, frame=small),
                        self.webp(small, self.vp8l(small), small), _webp(self.vp8(small))):
            self.assertTrue(self.shown(content) and self.shown(content, play=True), content[:20])

    def test_a_file_without_a_size_is_no_picture(self):
        for content in (_jpeg(), JPEG[:22].ljust(40, b"\0"), _webp(b"EXIF\x20\0\0\0" + b"\0" * 32), PNG[:8] + _chunk(b"tEXt", b"x" * 30)):
            self.assertFalse(self.shown(content), content[:24])

    def test_nothing_in_a_broken_file_goes_wrong(self):
        for content in (PNG, APNG, JPEG, _jpeg((9, 9), (9, 9)), _gif(3, True), WEBP, MOVING_WEBP, self.webp((9, 9), self.vp8((9, 9)), (9, 9))):
            for at in range(len(content)):
                for changed in (content[:at], content[:at] + b"\xff" + content[at + 1:], content[:at] + b"\0" + content[at + 1:]):
                    self.shown(changed)
                    self.shown(changed, play=True)


class ServedTest(Case):
    def setUp(self):
        super().setUp()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(
            self.db, self.log.append, projects_path=os.path.join(self.home, "projects.ini")))
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()

    def request(self, path, headers={}):
        conn = http.client.HTTPConnection(*self.httpd.server_address, timeout=5)
        try:
            conn.request("GET", path, headers=headers)
            res = conn.getresponse()
            return res.status, res.headers, res.read()
        finally:
            conn.close()

    def picture(self, n=0, headers={}, **query):
        return self.request("/api/picture?" + urlencode(dict({"item": 1, "comment": "e101", "n": n}, **query)), headers)

    def refused(self, message, n=0, **query):
        """Not found, and the item itself says that the picture is not there."""
        status, headers, body = self.picture(n, **query)
        self.assertEqual((status, json.loads(body)), (404, {"error": {"code": "not_found"}}), message)

    def shown(self):
        return [e["images"] for e in json.loads(self.request("/api/item/1")[2])["events"] if e["kind"] == "commented"][0]

    def set_file(self, file, size=None):
        """Whatever the database says, true or not."""
        with self.conn() as conn:
            conn.execute("UPDATE events SET images=? WHERE event_id='e101'", (json.dumps([{"file": file, "name": "x.png", "bytes": size}]),))

    def test_a_picture_and_its_headers(self):
        self.sync(self.cli([self.put("a.txt", PNG), self.put("b.png", JPEG), self.put("c.gif", _gif(3)), self.put("d", WEBP)]))
        for n, content, ctype in ((0, PNG, "image/png"), (1, JPEG, "image/jpeg"), (2, _gif(1), "image/gif"), (3, WEBP, "image/webp")):
            status, headers, body = self.picture(n)
            self.assertEqual((status, body, headers["Content-Type"]), (200, content, ctype))
            self.assertEqual([headers[h] for h in ("X-Content-Type-Options", "Cache-Control", "Cross-Origin-Resource-Policy", "X-Frame-Options")],
                             ["nosniff", "no-store", "same-origin", "DENY"])
            self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertEqual(self.picture(2, play=1)[2], _gif(3))
        for value in ("0", "", "true", "11"):
            self.assertEqual(self.picture(2, play=value)[2], _gif(1))

    def test_other_sites_get_nothing(self):
        self.sync(self.cli([self.put("a.png", PNG)]))
        port = self.httpd.server_address[1]
        own = "http://127.0.0.1:%d" % port
        self.assertEqual(self.picture(headers={"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"})[0], 200)
        for headers in ({"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"},
                        {"Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"},  # another port
                        {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"},
                        {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe"},
                        {"Origin": "https://example.com"}, {"Origin": "null"}, {"Origin": own + "0"}, {"Host": "example.com:%d" % port}):
            with self.subTest(headers=headers):
                status, _, body = self.picture(headers=headers)
                self.assertEqual(status, 403)
                self.assertNotIn(b"PNG", body)

    def test_numbers_that_are_wrong_or_no_numbers(self):
        self.sync(self.cli([self.put("a.png", PNG)], None))
        self.assertEqual(self.picture()[0], 200)
        for n in (1, 9999, 99999, -1, "", "0x0", "0.0", " 0", "٠", "0\n", "a", "1e0"):
            self.refused(n, n)
        for item in (2, 0, -1, "", "x", "1/", "1 ", "9" * 19, "9" * 5000, "١"):
            self.refused(item, item=item)
        for comment in ("e102", "e100", "e999", "", "E101", "e101 ", "e101'--", "%", "../e101"):
            self.refused(comment, comment=comment)
        for path in ("/api/picture", "/api/picture?item=1", "/api/picture?item=1&n=0", "/api/picture?item=1&comment=e101", "/api/picture?%FF=%FE",
                     "/api/picture/1/e101/0", "/api/picture/", "/api/picture?file=chat/a.png"):
            self.assertEqual(self.request(path)[0], 404, path)

    def test_a_place_in_the_database_cannot_lead_out_of_the_folder(self):
        self.sync(self.cli([self.put("a.png", PNG)]))
        outside = os.path.join(self.home, "Library", "Application Support", "orca", "outside.png")
        with open(outside, "wb") as f:
            f.write(PNG)
        os.symlink(outside, os.path.join(self.folder, "chat", "link.png"))
        os.symlink("a.png", os.path.join(self.folder, "chat", "near.png"))  # even to a good neighbour
        os.symlink(os.path.dirname(outside), os.path.join(self.folder, "linked"))
        os.symlink("chat", os.path.join(self.folder, "same"))
        for file in ("../outside.png", "chat/../../outside.png", outside, "/" + outside, "//" + outside, "chat/link.png", "chat/near.png",
                     "linked/outside.png", "same/a.png", "chat", "chat/", "chat//a.png", "./chat/a.png", ".", "..", "", "/", "a\0b", "chat/a.png\0",
                     "chat/a.png/", "chat/a.png/x", "\ud800", "x" * 5000, "%2e%2e/outside.png", "~/outside.png", None, 7, [], {"a": 1}, True):
            with self.subTest(file=file):
                self.set_file(file)
                self.refused(file)
                self.assertEqual(self.shown(), [{"name": "x.png", "type": None, "moving": False}])
        self.set_file("chat/a.png")
        self.assertEqual(self.picture()[0], 200)

    def test_no_step_on_the_way_may_be_a_link(self):
        self.sync(self.cli([self.put("a.png", PNG)]))
        for depth in range(1, len(pictures.FOLDER) + 1):
            place = os.path.join(self.home, *pictures.FOLDER[:depth])
            os.rename(place, place + ".real")
            os.symlink(place + ".real", place)
            self.refused(depth)
            os.unlink(place)
            os.rename(place + ".real", place)
        self.assertEqual(self.picture()[0], 200)

    def test_special_files(self):
        os.mkfifo(os.path.join(self.folder, "chat", "pipe.png"))
        os.mkdir(os.path.join(self.folder, "chat", "folder.png"))
        self.sync(self.cli([self.put("a.png", PNG)]))
        for file in ("chat/pipe.png", "chat/folder.png"):  # a pipe that nobody writes to must not block either
            self.set_file(file)
            self.refused(file)
        self.put("closed.png", PNG)
        os.chmod(os.path.join(self.folder, "chat", "closed.png"), 0)
        self.set_file("chat/closed.png")
        self.refused("not readable")

    def test_only_real_pictures(self):
        for content in (SVG, b"<!doctype html><script>alert(1)</script>".ljust(60), b"", b"\x89PNG", b"\x89PNG\r\n\x1a\n", b"BM" + b"\0" * 60,
                        b"%PDF-1.7".ljust(60), b" " + PNG, b"GIF88a".ljust(60), b"RIFF\0\0\0\0WAVE".ljust(60)):
            for name in ("x.png", "x.gif", "x.svg"):
                with self.subTest(content=content[:12], name=name):
                    self.sync(self.cli([self.put(name, content)]))
                    self.set_file("chat/" + name)
                    self.refused(name)
                    self.assertIsNone(self.shown()[0]["type"])

    def test_a_file_that_is_gone_or_another_one_now(self):
        image = self.put("a.png", PNG)
        self.sync(self.cli([image]))
        self.put("a.png", APNG)  # a picture, too, but not the one of the comment
        self.refused("changed")
        self.put("a.png", PNG)
        self.assertEqual(self.picture()[0], 200)
        os.remove(image["path"])
        self.refused("gone")
        self.assertEqual(self.shown(), [{"name": "a.png", "type": None, "moving": False}])

    def test_a_damaged_list_of_pictures_breaks_no_page(self):
        """The overview and the board read the comments, too, for the question to the owner."""
        cli = self.cli([self.put("a.png", PNG)])
        cli.items_by_bot["Nova"][0]["status"] = "needs_you"
        cli.events_by_item[1][1:1] = [raw_event("e100b", "status", 1001, {"from": "planned", "to": "needs_you"})]
        self.sync(cli)
        for damaged in ("[1", "", "x", '["x"]', "[null]", "5", "null", '{"a":1}', "[" * 200000, '[{"file":', b"\xff\xfe"):
            with self.subTest(damaged=damaged[:12]):
                with self.conn() as conn:
                    conn.execute("UPDATE events SET images=? WHERE event_id='e101'", (damaged,))
                for path in ("/api/view", "/api/wall", "/api/board?name=%E6%9C%AA%E5%88%86%E9%A1%9E", "/api/item/1"):
                    status, _, body = self.request(path)
                    self.assertEqual((status, b"Text 1" in body), (200, path != "/api/wall"), path)
                self.assertEqual(self.shown(), [])
                self.refused("damaged")
        with self.conn() as conn:
            conn.execute("""UPDATE events SET images='[{"name": "\\ud800.png", "file": 5}, {}]' WHERE event_id='e101'""")
        self.assertEqual([i["name"] for i in self.shown()], ["?.png", None])
        self.assertEqual(self.request("/api/view")[0], 200)

    def test_a_small_file_with_a_huge_picture(self):
        huge = PNG[:16] + (16000).to_bytes(4, "big") * 2 + PNG[24:]
        self.sync(self.cli([self.put("a.png", huge), self.put("b.png", PNG)]))
        self.refused("huge")
        self.assertEqual(self.picture(1)[0], 200)

    def test_size_limit(self):
        self.assertGreater(pictures.MAX_BYTES, 7.2 * 1024 * 1024)  # the largest one seen so far
        with mock.patch.object(pictures, "MAX_BYTES", 200):
            self.sync(self.cli([self.put("a.png", PNG.ljust(200, b"\0")), self.put("b.png", PNG.ljust(201, b"\0"))]))
            self.assertEqual(len(self.picture(0)[2]), 200)
            self.refused("too large", 1)

    def test_no_answer_and_no_log_names_a_place(self):
        """The folder of the home, of the chat and of a file that is elsewhere, in all answers, good and bad."""
        os.mkdir(os.path.join(self.folder, "SECRET-CHAT"))
        images = [self.put("a.png", PNG, "SECRET-CHAT"), self.put("b.png", SVG, "SECRET-CHAT"), {"path": self.home + "/c.png", "name": "c.png", "bytes": 1}]
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            self.sync(self.cli(images))
            answers = [self.picture(n) for n in range(4)]
            answers += [self.request(p) for p in ("/", "/api/view", "/api/item/1", "/api/wall", "/api/status", "/api/board?name=%E6%9C%AA%E5%88%86%E9%A1%9E")]
            os.remove(images[0]["path"])
            answers += [self.picture(), self.request("/api/item/1")]
        everything = errors.getvalue() + "\n".join(self.log) + "".join(str(h) + b.decode("utf-8", "replace") for _, h, b in answers)
        self.assertIn("a.png", everything)
        self.assertEqual(re.findall(r"SECRET\S*|Application Support|agent-session\S*|" + re.escape(self.home), everything), [])

    def test_a_path_in_a_text_is_shown_as_a_name_everywhere(self):
        """In the item, the overview, the wall, the board and the look for news. What is stored stays as it is."""
        folder = "/Users/someone" + PathInTextTest.FOLDER + "chat/"
        told = {"needs_you": "Is %sq 1.png fine?", "waiting": "For %sw 2.png", "in_progress": "Made %sp 3.png", "planned": "Then %sl 4.png"}
        clis = []
        for n, (status, text) in enumerate(told.items(), 1):
            text = text % folder
            cli = self.cli(None, item=n)
            cli.items_by_bot["Nova"][0]["status"] = status
            cli.events_by_item[n][1:] = [raw_event("e%d" % (n * 100 + 1), "status", 1001, {"from": "planned", "to": status, "note": text}),
                                         raw_event("e%d" % (n * 100 + 2), "commented", 1001, {"text": text})]
            cli.items_by_bot["Nova"][0]["lastEventId"] = "e%d" % (n * 100 + 2)
            clis.append(cli)
        self.sync(together(*clis))
        with self.conn() as conn:
            stored = [r[0] for r in conn.execute("SELECT text FROM events WHERE text IS NOT NULL ORDER BY item_number, event_id")]
        self.assertEqual(stored, [t % folder.replace("/Users/someone", "~") for t in told.values() for _ in range(2)])
        want = {"/api/view": ("q 1", "w 2"), "/api/wall": ("w 2",), "/api/board?name=%E6%9C%AA%E5%88%86%E9%A1%9E": ("q 1", "w 2", "p 3", "l 4"),
                "/api/item/1": ("q 1",), "/api/item/2": ("w 2",), "/api/item/3": ("p 3",), "/api/item/4": ("l 4",)}
        for home, (path, names) in [(home, w) for home in ("~", "/Users/someone") for w in want.items()]:
            with self.subTest(home=home, path=path):
                with self.conn() as conn:  # the second time as if it had never been masked
                    conn.execute("UPDATE events SET text=replace(text, '~/', ?)", (home + "/",))
                body = self.request(path)[2].decode()
                self.assertNotIn("agent-session", body)
                for name in names:
                    self.assertRegex(body, "(Is|For|Made|Then) %s.png" % name)

    def test_a_page_that_leaves_early_writes_nothing_to_the_log(self):
        self.sync(self.cli([self.put("a.png", PNG)]))
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), mock.patch.object(pictures, "load", side_effect=BrokenPipeError):
            with self.assertRaises(http.client.HTTPException):
                self.picture()
        self.assertEqual(errors.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
