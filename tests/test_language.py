"""The words of the pages: static/words/ has one file per language, and nothing stands anywhere else."""
import json
import os
import re
import unittest

from dashboard import live
from dashboard.messages import ENGLISH, OLD_TEXT

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
FILE_RE = re.compile(r'^\(window\.LANGUAGES \?\?= \{\}\)\["([\w-]+)"\] = (\{.*\});$', re.S | re.M)
PLACE_RE = re.compile(r"\{(\w+)\}")
CJK_RE = re.compile("[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\uff66-\uff9d]")
KANA_RE = re.compile("[\u3041-\u3096\u30a1-\u30fa]")


def read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def document(name):
    with open(os.path.join(os.path.dirname(STATIC), name), encoding="utf-8") as f:
        return f.read()


def load():
    found = {}
    for name in sorted(os.listdir(os.path.join(STATIC, "words"))):
        tag, data = FILE_RE.search(read("words/" + name)).groups()
        assert name == tag + ".js", name
        found[tag] = json.loads(data, object_pairs_hook=no_repeats)
    return found


def no_repeats(pairs):
    assert len({k for k, _ in pairs}) == len(pairs), [k for k, _ in pairs]
    return dict(pairs)


def forms(entry):
    return [entry] if isinstance(entry, str) else list(entry.values())


LANGUAGES = load()
EN, JA, ZH = (LANGUAGES[tag]["words"] for tag in ("en", "ja", "zh-Hant-TW"))
SCRIPTS = {n: read(n) for n in sorted(os.listdir(STATIC)) if n.endswith(".js")}
PAGES = {n: read(n) for n in ("index.html", "settings.html")}


class WordsTest(unittest.TestCase):
    def test_every_language_has_every_key_with_the_same_values(self):
        for tag, language in LANGUAGES.items():
            words = language["words"]
            self.assertEqual(set(words) ^ set(EN), set(), tag)
            for key, entry in words.items():
                for text in forms(entry):
                    self.assertTrue(text.strip(), (tag, key))
                    self.assertEqual(set(PLACE_RE.findall(text)), set(PLACE_RE.findall(forms(EN[key])[0])), (tag, key))
                    self.assertNotRegex(PLACE_RE.sub("", text), "[<>&{}]", (tag, key))  # words, never HTML

    def test_forms_for_one_and_many(self):
        for tag, language in LANGUAGES.items():
            for key, entry in language["words"].items():
                if not isinstance(entry, str):
                    self.assertEqual((set(entry), tag), ({"one", "other"}, "en"), key)
                    self.assertIn("{n}", entry["other"], key)
        # A noun in the plural right after a number needs a form for 1.
        for key, entry in EN.items():
            if isinstance(entry, str):
                self.assertNotRegex(entry, r"\{n\} (?:\w+ )?(?:items|messages|questions|updates)\b", key)

    def test_every_language_formats_the_same_dates(self):
        for tag, language in LANGUAGES.items():
            dates = set(language["dates"])
            self.assertTrue("week" in dates or {"week_from", "week_to"} <= dates, tag)
            self.assertEqual(dates - {"week", "week_from", "week_to"}, set(LANGUAGES["en"]["dates"]) - {"week"}, tag)

    def test_no_chinese_or_japanese_in_the_english_words(self):
        self.assertEqual({k: v for k, v in EN.items() if k != "server.ini_both" and any(CJK_RE.search(f) for f in forms(v))}, {})

    def test_nothing_is_left_untranslated(self):
        same = {"common.names", "status.in_progress", "period.day", "period.week", "period.month", "trend.period", "trend.pair",
                "projects.none", "item.description", "item.changed", "item.other_site", "server.unexpected", "chart.value", "chart.tip", "picture.stop",
                "page.settings", "settings.in_use", "settings.no_group", "settings.counting", "settings.items", "settings.move_yes"}
        self.assertEqual({k for k in JA if JA[k] == ZH[k]} - same, set())
        self.assertEqual({k for k in ZH if KANA_RE.search(ZH[k])}, set())
        for key, text in JA.items():
            for ch in CJK_RE.findall(text.replace("[專案]", "").replace("個別", "")):  # a Japanese word, too
                self.assertTrue(ch.encode("cp932", "ignore"), (key, ch))  # no character that Japanese does not have
                # characters that Japanese writes in another way today
                self.assertNotIn(ch, "專圖國會發學實對讀顯舊單關當變應體區經續處總覽圍號條點擇將請還這沒裡說個們為與從讓嗎", (key, ch))

    def test_every_key_is_used_and_every_used_key_exists(self):
        areas = {key.split(".")[0] for key in EN}
        used = set(re.findall(r'data-t(?:-label|-tip)?="([^"]+)"', "".join(PAGES.values())))
        for script in SCRIPTS.values():
            used |= {k for k in re.findall(r'["\'`]([a-z]+\.[a-z0-9_]+)["\'`]', script) if k.split(".")[0] in areas}
        built = {m for script in SCRIPTS.values() for m in re.findall(r"`(\w+)\.\$\{", script)}
        self.assertEqual(built, {"status", "server", "team", "step"})  # the only keys that are put together
        icons = re.search(r"const STATUS_ICON = \{(.*?)\n\};", SCRIPTS["app.js"], re.S).group(1)
        used |= {"status." + s for s in re.findall(r"(\w+): \"", icons)}
        used |= {"server." + code for code in [*ENGLISH, OLD_TEXT]}
        used |= {"team." + s for s in live.TEAM_ORDER} | {"step." + s for s in (*live.STEPS.values(), "work")}
        self.assertEqual(used - set(EN), set(), "used, but there are no words for it")
        self.assertEqual(set(EN) - used, set(), "words that nothing uses")

    def test_the_pages_know_every_message_of_the_server(self):
        for code, text in ENGLISH.items():
            self.assertEqual(EN["server." + code], text)  # the terminal and the page say the same

    def test_no_words_stand_outside_the_word_files(self):
        page = re.sub(r"<noscript>.*?</noscript>|<!--.*?-->|<script.*?</script>|<title>.*?</title>", "", "".join(PAGES.values()), flags=re.S)
        texts = {t.strip() for t in re.findall(r">([^<]*)<", page)} - {"", "&emsp;", "orca-bot-dashboard", "PR", "‹", "›", "✕"}
        self.assertEqual(texts, set())
        self.assertEqual(re.findall(r'(?:aria-label|title|alt)="[^"]', page), [])
        # What the server or the database calls something, and characters to look for.
        known = ("[已遮蔽]", "未分類", "年月日", "年月", "ぁ-ゖァ-ヺｦ-ﾝ")
        for name, script in SCRIPTS.items():
            for word in known:
                script = script.replace(word, "")
            self.assertEqual(CJK_RE.findall(script), [], name)

    def test_the_page_loads_every_language(self):
        for name, page in PAGES.items():
            loaded = re.findall(r'src="/static/words/([\w-]+)\.js"', page)
            self.assertEqual(loaded, ["zh-Hant-TW", "en", "ja"], name)  # the order of the menu
            self.assertEqual(set(loaded), set(LANGUAGES))
            for tag in loaded:
                self.assertIn('lang="%s"' % tag, re.search("<noscript>.*?</noscript>", page, re.S).group(), name)


class PageNamesTest(unittest.TestCase):
    """The page of all projects and the page of one project: nobody may take one for the other."""

    ALL = {"en": "Project board", "ja": "プロジェクトボード", "zh-Hant-TW": "專案看板"}
    ONE = {"en": "Single project", "ja": "個別プロジェクト", "zh-Hant-TW": "單一專案"}
    READMES = {"en": "README.md", "ja": "README.ja.md", "zh-Hant-TW": "README.zh-TW.md"}

    def texts(self):
        """Everything of the interface and the documents that a reader sees, by its place."""
        found = {(tag, key): " ".join(forms(entry)) for tag, language in LANGUAGES.items() for key, entry in language["words"].items()}
        found.update(ENGLISH)
        found.update((name, document(name)) for name in [*self.READMES.values(), "docs/DESIGN.md", "projects.example.ini", "static/index.html", "static/settings.html"])
        return found

    def test_the_old_names_are_gone(self):
        old = re.compile(r"project[\s-]*wall|專案\s*牆|プロジェクト\s*一覧", re.I)
        self.assertEqual({place: old.findall(text) for place, text in self.texts().items() if old.search(text)}, {})

    def test_a_board_is_always_the_project_board(self):
        # "Board" alone was the page of one project, and "wall" the page of all. Files and code keep these names.
        code = re.compile(r"```.*?```|`[^`]*`|<!--.*?-->|<script.*?</script>|(?:src|srcset|href|id|data-[\w-]+)=\"[^\"]*\"", re.S)
        names = re.compile("|".join(self.ALL.values()) + "|ダッシュボード", re.I)
        alone = re.compile(r"\b(?:boards?|walls?)\b|看板|牆|ボード|ウォール", re.I)
        for place, text in self.texts().items():
            self.assertEqual(alone.findall(names.sub("", code.sub("", text))), [], place)

    def test_the_two_pages_never_share_a_word(self):
        for tag, language in LANGUAGES.items():
            words = language["words"]
            self.assertEqual((words["page.wall"], words["page.project"]), (self.ALL[tag], self.ONE[tag]))
            self.assertNotEqual(words["page.wall"].casefold(), words["page.project"].casefold(), tag)
            self.assertEqual(words["page.to_wall"], "‹ " + words["page.wall"], tag)

    def test_the_documents_use_the_names_of_the_pages(self):
        for tag, name in self.READMES.items():
            headings = re.findall(r"^### (.+?)[,，、] ?`/(\w+)", document(name), re.M)
            settings = LANGUAGES[tag]["words"]["page.settings"]
            self.assertEqual([h for h in headings if h[1]], [(self.ALL[tag], "board"), (self.ONE[tag], "project"), (settings, "settings")], name)
        for names in (self.ALL, self.ONE):
            self.assertIn("| %s | %s | %s |" % (names["en"], names["zh-Hant-TW"], names["ja"]), document("docs/DESIGN.md"))


if __name__ == "__main__":
    unittest.main()
