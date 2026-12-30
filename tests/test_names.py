"""A text that names a project that is not shown. All names are invented."""
import time
import unittest

from dashboard import pictures
from dashboard.names import Name, common_folders, mentions, without, without_anywhere
from dashboard.projects import ProjectMap


def found(text, hidden, *shown):
    return mentions([text], [Name(hidden)], [Name(n) for n in shown])


class MentionTest(unittest.TestCase):
    def test_ways_to_write_a_name(self):
        for text in ("Dragon", "the DRAGON app", "Dragon's", "for Dragon.", "dragon-ios", "my_dragon", "dragon2", "DragonKit", "myDragon", "DRAGONKit",
                     "Ｄｒａｇｏｎ", "Dra\u200bgon", "https://x.org/?q=dragon", "https://x.org/%64ragon", "修正Dragon的登入", "~/work/dragon/a.py"):
            self.assertTrue(found(text, "Dragon"), text)
        for text in ("dragonfly", "snapdragon", "Drag on", "", None):
            self.assertFalse(found(text, "Dragon"), text)

    def test_names_of_several_words(self):
        for name in ("Star Quest", "star-quest", "star_quest", "StarQuest"):
            for text in ("Star Quest", "star-quest-poc", "STAR_QUEST", "StarQuest", "star.quest", "star%20quest"):
                self.assertTrue(found(text, name), (text, name))
            self.assertFalse(found("a star on a quest", name))

    def test_marks_of_markdown_between_the_words(self):
        for text in ("**Star** Quest", "star\\_quest", "`star`-`quest`", "~~Star~~Quest"):
            self.assertTrue(found(text, "Star Quest"), text)

    def test_signs_between_the_words(self):
        for text in ("Star+Quest", "Star/Quest", "Star\u00b7Quest", "Star\u2013Quest", "Star\u2011Quest", "Star\u2010Quest", "STAR + QUEST", "~/a/star/quest/b.py",
                     "https://x.org/star/quest", "https://x.org/star%2Fquest"):
            for name in ("Star Quest", "StarQuest", "star-quest", "Star+Quest", "Star/Quest", "Star\u2011Quest"):
                self.assertTrue(found(text, name), (text, name))
        for text in ("star, quest", "star (quest)", "star & quest", "star/quests", "tristar/quest"):
            self.assertFalse(found(text, "Star Quest"), text)

    def test_a_name_of_one_word_is_not_found_in_pieces(self):
        for text in ("dra+gon", "dra/gon", "C/D", "a C library", "C+", "C +"):
            for name in ("Dragon", "C++"):
                self.assertFalse(found(text, name), (text, name))
        for text in ("C++", "C++/Rust", "a/C++"):
            self.assertTrue(found(text, "C++"), text)

    def test_a_sign_can_also_stand_between_two_projects(self):
        """So what it joins is not surely the longer name that is shown, and the hidden one counts."""
        for text in ("Star + Quest", "Star/Quest", "star\u00b7quest", "Star \u2013 Quest"):
            self.assertTrue(found(text, "Star", "Star Quest"), text)
        for text in ("Star Quest", "star-quest", "StarQuest"):
            self.assertFalse(found(text, "Star", "Star Quest"), text)
        self.assertFalse(found("Star+Quest: a", "Star", "Star+Quest"))  # that is its own name

    def test_short_names_digits_and_signs(self):
        self.assertTrue(found("fix ai-tool", "AI"))
        self.assertFalse(found("the main thing said", "AI"))
        self.assertTrue(found("v app2", "app2"))
        self.assertFalse(found("v app23", "app2"))
        self.assertTrue(found("a C++ library", "C++"))
        self.assertTrue(found("a -- b", "--"))

    def test_chinese_and_japanese(self):
        self.assertTrue(found("修好霧港工坊的登入", "霧港工坊"))
        self.assertTrue(found("ﾒﾓ を直す", "メモ"))
        self.assertFalse(found("メモリを減らす", "メモ"))

    def test_a_part_of_a_longer_name_that_is_shown(self):
        self.assertFalse(found("fern-bot-page: a", "fern", "fern-bot-page"))
        self.assertFalse(found("Fern Bot Page: a", "bot", "fern-bot-page"))
        self.assertTrue(found("fern-bot-page: as in Fern", "fern", "fern-bot-page"))
        self.assertTrue(found("fern bot store", "bot store", "fern bot"))  # they only overlap
        self.assertTrue(found("fern-bot: a", "fern bot", "fern-bot"))      # the same length is a doubt

    def test_no_name_goes_across_two_texts(self):
        self.assertFalse(mentions(["a star", "quest b"], [Name("Star Quest")], []))


class FolderTest(unittest.TestCase):
    """The folder above all work can be called like a project."""

    LINKS = {n: ["~/work/dragon/fern/a%d.py" % n, "https://github.com/acme/fern/issues/%d" % n, "acme/fern#%d" % n] for n in range(1, 7)}
    PROJECTS = {1: ["Fern"], 2: ["Moss"], 3: ["Oak"], 4: ["Fern"], 5: ["Fern"], 6: ["Fern"]}

    def test_what_all_have_in_common_names_nobody(self):
        folders = common_folders(self.LINKS, self.PROJECTS)
        self.assertEqual([without(folders, t) for t in self.LINKS[1]], ["a1.py", "issues/1".join(("fern/", "")), "fern#1"])

    def test_the_same_in_a_text(self):
        clean = without_anywhere(common_folders(self.LINKS, self.PROJECTS))
        for text in ("see ~/work/dragon/fern/a.py", "(https://github.com/dragon/fern)", "in ~/work/dragon/"):
            self.assertEqual(found(clean(text), "Dragon"), "github" in text, text)  # the owner there is acme
        self.assertFalse(found(clean("merged acme/fern#12"), "Acme"))
        for text in ("ask acme/fern", "~/work/dragon/dragon-ios", "the dragon app"):
            self.assertTrue(found(clean(text), "Acme") or found(clean(text), "Dragon"), text)
        self.assertEqual(without_anywhere([])("a/b"), "a/b")
        self.assertFalse(found(clean("star ~/work/dragon/quest"), "Star Quest"))  # what was around a folder is no name
        self.assertTrue(found(clean("see ~/work/dragon/star/quest"), "Star Quest"))

    def test_a_folder_of_few_projects_or_few_items_still_does(self):
        self.assertEqual(common_folders(self.LINKS, dict.fromkeys(self.LINKS, ["Fern", "Moss"])), [])
        links = {**self.LINKS, **{n: ["~/other/%d/x" % n, "https://x.org/%d/" % n, "o%d/x#1" % n] for n in range(7, 14)}}
        self.assertNotIn("~/work/", common_folders(links, self.PROJECTS))


class TimeTest(unittest.TestCase):
    """Time grows with the length, not with its square. Only the time of this thread counts, so a busy computer does not matter."""

    def test_leaving_pictures_out(self):
        folder = "/agent-session-attachments/"
        for text in ("/" * 100000 + folder, "/a" * 50000 + folder, "![" * 50000, "![a](" * 20000, folder * 4000, "~/Library/Application " * 5000 + folder):
            start = time.thread_time()
            pictures.none_in(text)
            self.assertLess(time.thread_time() - start, 3, text[:20])

    def test_looking_for_names(self):
        hidden = [Name("Dragon %d" % n) for n in range(300)]
        start = time.thread_time()
        for text in ("dragon " * 15000, "dragon/" * 15000, "dragon" + "+/" * 50000, "dragon + " * 12000):
            mentions([text], hidden, hidden)
        self.assertLess(time.thread_time() - start, 3)


class OddLetterTest(unittest.TestCase):
    def test_a_letter_that_only_looks_like_another_in_a_search(self):
        self.assertEqual(ProjectMap({"Moss": []}).classify("mo\u017fs: a"), ["Moss"])  # it was an error before


if __name__ == "__main__":
    unittest.main()
