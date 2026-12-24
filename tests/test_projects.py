import os
import tempfile
import unittest

from dashboard import projects
from dashboard.privacy import mask_text
from dashboard.projects import ProjectFileError, ProjectMap, parse

PM = ProjectMap({
    "Acorn": ["acornV9"], "Birch": [], "Cedar": [], "星星": ["太空遊戲", "star-poc"],
    "Maple": ["LeafShip", "maple-ios"], "Elm": [], "QZ": ["qz_ios"], "web-kit": [], "web-kit-docs": [],
    "星星貼紙": [],
})


class ClassifyTest(unittest.TestCase):
    def test_name_in_prefix(self):
        self.assertEqual(PM.classify("Acorn：修正登入"), ["Acorn"])
        self.assertEqual(PM.classify("Acorn 第二輪：三列"), ["Acorn"])
        self.assertEqual(PM.classify("Birch 0.2.3: release"), ["Birch"])

    def test_nothing_to_go_by(self):
        self.assertEqual(PM.classify("整理首頁導覽順序"), ["未分類"])
        self.assertEqual(PM.classify("https://example.com 的問題"), ["未分類"])
        self.assertEqual(PM.classify(""), ["未分類"])
        self.assertEqual(PM.classify(None, None), ["未分類"])
        self.assertEqual(PM.classify("雜事：清理空間"), ["未分類"])  # an unknown prefix is not a project

    def test_prefix_then_pr_then_uncategorized_and_merges_case(self):
        items = [
            ("Cedar：A", []),
            ("Cedar：B", []),
            ("沒有前綴", ["acme/cedar#12"]),
            ("沒有前綴也沒 PR", []),
            ("另一個", ["acme/widget#3"]),
        ]
        self.assertEqual([PM.classify(*i) for i in items],
                         [["Cedar"], ["Cedar"], ["Cedar"], ["未分類"], ["widget"]])

    def test_order_prefix_beats_title_beats_pr(self):
        self.assertEqual(PM.classify("Acorn：換上 Elm 的封面", ["acme/birch#1"]), ["Acorn"])
        self.assertEqual(PM.classify("修正：Elm 的封面", ["acme/birch#1"]), ["Elm"])  # prefix names nothing
        self.assertEqual(PM.classify("修正封面", ["acme/birch#1"]), ["Birch"])

    def test_alias_maps_to_the_project_in_every_step(self):
        self.assertEqual(PM.classify("太空遊戲：關卡"), ["星星"])
        self.assertEqual(PM.classify("Review maple-ios PR #6"), ["Maple"])
        self.assertEqual(PM.classify("修正封面", ["acme/star-poc#1"]), ["星星"])

    def test_two_projects_at_the_same_step(self):
        self.assertEqual(PM.classify("星星和 Acorn：上傳"), ["星星", "Acorn"])
        self.assertEqual(PM.classify("Cedar 與 Birch 換上新圖示"), ["Cedar", "Birch"])
        self.assertEqual(PM.classify("升級", ["acme/birch#1", "acme/elm#2", "acme/birch#3"]), ["Birch", "Elm"])
        self.assertEqual(PM.classify("太空遊戲和星星：同一個專案"), ["星星"])  # two names, one project

    def test_latin_names_match_whole_words_only(self):
        for title in ("QZE 值班表", "Elmbase 匯入", "elmX", "old-elm 移除", "my_elm", "Birch2 規格"):
            self.assertEqual(PM.classify(title), ["未分類"], title)
        for title in ("修QZ的錯", "修 qz 的錯", "（QZ）問題", "qz_ios 4.4", "QZ/公告"):
            self.assertEqual(PM.classify(title), ["QZ"], title)

    def test_longer_name_wins_over_a_shorter_one_inside_it(self):
        self.assertEqual(PM.classify("web-kit-docs 首頁"), ["web-kit-docs"])
        self.assertEqual(PM.classify("web-kit 首頁"), ["web-kit"])
        self.assertEqual(PM.classify("星星貼紙：第一批"), ["星星貼紙"])  # no word boundary to rely on

    def test_chinese_names_match_inside_text(self):
        self.assertEqual(PM.classify("星星規格 v1.4：配色"), ["星星"])


    def test_english_and_japanese_titles(self):
        pm = ProjectMap({"Acorn": [], "Birch": [], "メモ": ["memo-app"], "ひまわり": [], "星図": []})
        for title, want in (
            ("Acorn: fix the login", ["Acorn"]), ("Fix: the login of Acorn", ["Acorn"]), ("[Acorn] Fix login", ["Acorn"]),
            ("Acorn's login", ["Acorn"]), ("Acorns and oaks", ["未分類"]), ("Acorn and Birch: icons", ["Acorn", "Birch"]),
            ("Acorn：ログインを直す", ["Acorn"]), ("Acornのログインを直す", ["Acorn"]), ("【Birch】公開の準備", ["Birch"]),
            ("メモ：検索", ["メモ"]), ("新しいメモを追加", ["メモ"]), ("メモ・ひまわり：共通の色", ["メモ", "ひまわり"]),
            ("メモリの使用量を減らす", ["未分類"]), ("カメモの写真", ["未分類"]), ("メモー", ["未分類"]),  # katakana is one word
            ("ひまわりの設定画面", ["ひまわり"]), ("新星図鑑", ["星図"]),  # no boundary to go by, as in Chinese
        ):
            self.assertEqual(pm.classify(title), want, title)


class MaskedTitleTest(unittest.TestCase):
    def test_masking_a_title_does_not_move_the_item(self):
        for title, prs, want in (
            ("Acorn：把 /Users/alice/repo 的 0a1b2c3d4e 合併", [], ["Acorn"]),           # prefix
            ("把 0a1b2c3d4e 併進太空遊戲的分支", [], ["星星"]),                          # alias in the middle
            ("檢查 /Users/alice/acornV9/build 的輸出", [], ["Acorn"]),                  # alias inside a path
            ("星星和 Acorn：從 main 0a1b2c3d4e 打包", [], ["星星", "Acorn"]),            # two projects
            ("還原 0a1b2c3d4e", ["acme/birch#1"], ["Birch"]),                          # PR repo only
            ("看 dispatch:abc-1 的 Birch：Acorn 的問題", [], ["Birch"]),                 # a masked id held a colon
            ("清掉 /Users/alice/tmp 和 0a1b2c3d4e", [], ["未分類"]),
        ):
            masked = mask_text(title)
            self.assertNotEqual(masked, title)
            self.assertEqual((PM.classify(title, prs), PM.classify(masked, prs)), (want, want), title)


class ShortTitleTest(unittest.TestCase):
    def test_removes_only_what_repeats_the_project(self):
        for title, project, short in (
            ("Acorn：修正登入", "Acorn", "修正登入"),
            ("太空遊戲：關卡 0.6", "星星", "關卡 0.6"),          # alias used as prefix
            ("星星和 Acorn：說明頁", "Acorn", "說明頁"),
            ("Acorn 第二輪：三列", "Acorn", "第二輪：三列"),    # the prefix says more than the name
            ("星星規格 v1.4：配色", "星星", "規格 v1.4：配色"),
            ("Birch 首頁配色", "Birch", "首頁配色"),
            ("LeafShip 1.2 海報", "Maple", "LeafShip 1.2 海報"),    # another name than the lane: keep
            ("Cedar 與 Birch 換上新圖示", "Cedar", "Cedar 與 Birch 換上新圖示"),
            ("Birchland 導覽", "Birch", "Birchland 導覽"),
            ("Birch：", "Birch", "Birch："),                      # never empty
            ("沒有前綴", "未分類", "沒有前綴"),
        ):
            self.assertEqual(PM.short_title(title, project), short, title)

    def test_english_and_japanese_titles(self):
        pm = ProjectMap({"Acorn": [], "Birch": [], "メモ": []})
        for title, project, short in (
            ("Acorn: fix the login", "Acorn", "fix the login"), ("Acorn login page", "Acorn", "login page"),
            ("Acorn - Fix the login", "Acorn", "Fix the login"), ("Acorn and Birch: icons", "Birch", "icons"),
            ("Acorn：ログインを直す", "Acorn", "ログインを直す"), ("Acorn と Birch：アイコン", "Birch", "アイコン"),
            ("メモ・Birch：共通の色", "メモ", "共通の色"), ("メモ 検索画面", "メモ", "検索画面"),
            # reads wrong without the name
            ("Acorn's login page", "Acorn", "Acorn's login page"), ("Acorn for iPad", "Acorn", "Acorn for iPad"),
            ("Acorn and Birch share a font", "Acorn", "Acorn and Birch share a font"),
            ("Acornのログイン画面", "Acorn", "Acornのログイン画面"), ("メモを同期する", "メモ", "メモを同期する"),
            ("Acorn -5 degrees", "Acorn", "-5 degrees"),
        ):
            self.assertEqual(pm.short_title(title, project), short, title)


class ProjectFileTest(unittest.TestCase):
    def test_reads_names_aliases_comments_and_separators(self):
        pm = parse("# 說明\n[專案]\n星星 = 太空遊戲、star-poc，stars  # 註解\nBirch =\n")
        self.assertEqual(pm.classify("stars 圖示"), ["星星"])
        self.assertEqual(pm.classify("太空遊戲：A"), ["星星"])
        self.assertEqual(pm.classify("Birch：A"), ["Birch"])

    def test_broken_files_name_the_line_or_the_name(self):
        for text, code, values in (
            ("星星 = 太空\n", "ini_no_section", {"line": 1, "text": "星星 = 太空"}),
            ("[專案]\n星星 = 太空\nBirch\n", "ini_syntax", {"line": 3, "text": "Birch"}),
            ("[projects]\n星星 ＝ 太空\n", "ini_syntax", {"line": 2, "text": "星星 ＝ 太空"}),
            ("[專案]\n星星 = 太空\n Birch =\n", "ini_indent", {"line": 3, "text": "Birch ="}),
            ("[projects]\nBirch =\nBirch = kb\n", "ini_repeated", {"line": 3, "text": "Birch = kb"}),
            ("[專案]\nBirch =\n[專案]\nElm =\n", "ini_repeated", {"line": 3, "text": "[專案]"}),
            ("[專案]\nBirch =\nbirch = kb\n", "ini_two_projects", {"alias": "birch", "first": "Birch", "second": "birch"}),
            ("[專案]\n星星 = stars\nElm = Stars\n", "ini_two_projects", {"alias": "Stars", "first": "星星", "second": "Elm"}),
            ("[專案]\n星星 = a\n", "ini_short", {"name": "星星", "alias": "a"}),
            ("[專案]\n未分類 = 雜事\n", "ini_reserved", {"alias": "未分類"}),
            ("[專安]\n星星 =\n", "ini_section", {"found": ["[專安]"]}),
            ("[Projects]\nElm =\n[other]\n", "ini_section", {"found": ["[Projects]", "[other]"]}),
            ("[projects]\nElm =\n[專案]\nBirch =\n", "ini_both", {}),
            ("[專案]\n[projects]\nBirch =\n", "ini_both", {}),
            ("[projects]\n# 都刪光了\n", "ini_empty", {"section": "projects"}),
            ("", "ini_nothing", {}),
        ):
            with self.assertRaises(ProjectFileError, msg=text) as cm:
                parse(text)
            self.assertEqual((cm.exception.code, cm.exception.values), (code, values), text)

    def test_the_section_may_have_an_english_name(self):
        for section in ("專案", "projects"):
            pm = parse("[%s]\nElm = elm-app\n" % section)
            self.assertEqual((pm.names, pm.classify("elm-app 4.4")), (["Elm"], ["Elm"]))

    def test_without_a_file_the_pr_repo_names_the_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            pm = projects.load(os.path.join(tmp, "projects.ini"))
        self.assertEqual(pm.names, [])
        self.assertEqual(pm.classify("Acorn：修正登入", ["acme/widget#3"]), ["widget"])
        self.assertEqual(pm.classify("Acorn：修正登入"), ["未分類"])
        self.assertEqual(pm.short_title("Acorn：修正登入", "未分類"), "Acorn：修正登入")

    def test_unreadable_or_wrongly_encoded_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "projects.ini")
            with self.assertRaisesRegex(ProjectFileError, "cannot be opened"):  # there, but not a file
                projects.load(tmp)
            with open(path, "wb") as f:
                f.write("[專案]\n星星 =\n".encode("big5"))
            with self.assertRaisesRegex(ProjectFileError, "UTF-8"):
                projects.load(path)

    def test_the_example_file_works_as_its_comments_say(self):
        pm = projects.load(os.path.join(os.path.dirname(projects.DEFAULT_PATH), "projects.example.ini"))
        for title, want in (
            ("acorn_web 4.4：標題", ["Acorn"]), ("Birch 和 Acorn：標題", ["Birch", "Acorn"]),  # two projects stay two
            ("Cedar：標題", ["Cedar"]), ("Cedarwood 導覽", ["未分類"]),
            ("星星規格", ["星星"]), ("小星星球", ["星星"]),
        ):
            self.assertEqual(pm.classify(title), want, title)
        self.assertEqual(pm.classify("標題", ["acme/birch-app#1"]), ["Birch"])
        with open(os.path.join(os.path.dirname(projects.DEFAULT_PATH), "projects.example.ini"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(parse(text.replace("[projects]", "[專案]")).names, pm.names)
        self.assertEqual(ProjectMap({"メモ": []}).classify("メモリ"), ["未分類"])


if __name__ == "__main__":
    unittest.main()
