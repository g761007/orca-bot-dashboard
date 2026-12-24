import unittest

from dashboard.projects import ProjectMap
from dashboard.text import MAX_LEN, clean_title, first_sentence, owner_question

PM = ProjectMap({"Alpha": ["阿法遊戲"], "Beta": []})


class CleanTitleTest(unittest.TestCase):
    def test_work_terms_in_the_closing_parentheses_are_removed(self):
        for title, want in (
            ("C-7 登入畫面（Draft PR，不合併）", "C-7 登入畫面"),
            ("登入畫面(draft pr, 不合併)", "登入畫面"),
            ("登入畫面（Draft PR)", "登入畫面"),                    # full-width and half-width mixed
            ("頁尾文字調整（新 PR）", "頁尾文字調整"),
            ("補圖（同分支，不合併）", "補圖"),
            ("換色（分支，不合併）", "換色"),
            ("動畫速度（本機分支，不推送） ", "動畫速度"),
            ("活動海報（本機 commit 不 push）", "活動海報"),
            ("書籤（Draft PR）（不合併）", "書籤"),
            ("書籤，（Draft PR）", "書籤"),                         # the comma led to the parentheses
        ):
            self.assertEqual(clean_title(title), want, title)

    def test_other_content_in_the_parentheses_stays(self):
        for title, want in (
            ("天氣圖示（D-2，Draft PR，不合併）", "天氣圖示（D-2）"),
            ("匯出報表（開分支、開 PR，不合併，X1-b）", "匯出報表（X1-b）"),
            ("使用說明(Draft PR; 第 2 版, 含截圖)", "使用說明(第 2 版, 含截圖)"),
            ("範本（Draft PR，不發布）", "範本（不發布）"),
            ("盤點（唯讀，不合併）", "盤點（唯讀）"),
            ("計算機（PR #6 續，不合併）", "計算機（PR #6 續）"),
            ("按鈕（藍色）（不合併）", "按鈕（藍色）"),
        ):
            self.assertEqual(clean_title(title), want, title)

    def test_the_same_words_elsewhere_are_left_alone(self):
        for title in (
            "Draft PR 的檢查流程",                       # no parentheses
            "說明不合併的原因",
            "（Draft PR，不合併）登入畫面",              # not at the end
            "整理（不合併）的分支清單",
            "Draft PR（說明文件）",
            "表格（不合併儲存格）", "表格（不合併儲存格，分支）",  # only part of a phrase
            "流程比較（新 PR、舊 PR）",
            "草稿（另開 PR 疊在草稿上）",
            "發布（合併、tag、推送）",
            "Git 教學（分支）",                          # too little to go by
            "安裝流程（唯讀）", "翻譯（Q9-c，Bot 請求）",
            "巢狀（甲（不合併））",                      # nested: not worth a guess
            "少一邊（Draft PR", "", "（ ，）",
        ):
            self.assertEqual(clean_title(title), title, title)

    def test_an_empty_result_falls_back_to_the_original_title(self):
        self.assertEqual(clean_title("（Draft PR）"), "")
        for title in ("（Draft PR，不合併）", "Alpha：（Draft PR）", "Alpha（不合併）"):
            self.assertEqual(PM.short_title(title, "Alpha"), title)

    def test_project_prefix_goes_first(self):
        self.assertEqual(PM.short_title("Alpha：C-7 登入畫面（Draft PR，不合併）", "Alpha"), "C-7 登入畫面")
        self.assertEqual(PM.short_title("阿法遊戲：關卡 0.6（地圖、道具）", "Alpha"), "關卡 0.6（地圖、道具）")
        self.assertEqual(PM.short_title("Alpha 和 Beta：指令（Draft PR）", "Beta"), "指令")


class FirstSentenceTest(unittest.TestCase):
    def check(self, cases):
        for text, want in cases:
            self.assertEqual(first_sentence(text), want, repr(text))

    def test_stops_at_the_first_sentence(self):
        self.check((
            ("正在收尾。接著併入主線。", "正在收尾。"),
            ("真的可以嗎？可以。", "真的可以嗎？"),
            ("太好了！！接著做。", "太好了！！"),
            ("All tests pass. Next is the review.", "All tests pass."),
            ("Is it OK? Yes.", "Is it OK?"),
            ("沒有句號\n第二行", "沒有句號"),
            ("", ""), (None, ""), ("\n \n", ""),
        ))

    def test_does_not_stop_inside_numbers_names_and_quotes(self):
        self.check((
            ("試用版 0.7 已合併。接著做封面。", "試用版 0.7 已合併。"),
            ("升到 v1.2 後再測。", "升到 v1.2 後再測。"),
            ("PR #16 併入時要改 1.3.0 的版號。完。", "PR #16 併入時要改 1.3.0 的版號。"),
            ("Release v1.2 is out. Next.", "Release v1.2 is out."),
            ("改 config.py 和 a.example.com 的設定。好。", "改 config.py 和 a.example.com 的設定。"),
            ("看 https://a.example/x?y=1.5&z=2 的結果。好。", "看 https://a.example/x?y=1.5&z=2 的結果。"),
            ("Use a tool, e.g. make. Then stop.", "Use a tool, e.g. make."),
            ("步驟：1. 合併 2. 打 tag。做完說一聲。", "步驟：1. 合併 2. 打 tag。"),
            ("按「送出。」之後會更新（約 3 秒。）才對。好。", "按「送出。」之後會更新（約 3 秒。）才對。"),
        ))

    def test_a_full_stop_ends_a_sentence_only_where_it_really_does(self):
        self.check((
            ("Moved to 1.4.0 and main.py on example.com. Next is the review.", "Moved to 1.4.0 and main.py on example.com."),
            ("Pick a tool, e.g. Make, i.e. GNU Make. Then stop.", "Pick a tool, e.g. Make, i.e. GNU Make."),
            ("Uploaded v0.8 (6). Waiting for the store.", "Uploaded v0.8 (6)."),
            ("Build v0.8 (6) is up. Please try it.", "Build v0.8 (6) is up."),
            ("Upgraded to 1.4.0. Next is the review.", "Upgraded to 1.4.0."),
            ("The answer is 42. Next question.", "The answer is 42."),
            ("Fixed the crash. 3 tests are new.", "Fixed the crash."),
            ("See No. 5 and approx. 30 others, until Dec. 24. Then we ship.", "See No. 5 and approx. 30 others, until Dec. 24."),
            ("Is it done? No. Next week.", "Is it done?"), ("No. Next week.", "No."),
            ("Steps: 1. Merge 2. Tag 3. Upload. Done.", "Steps: 1. Merge 2. Tag 3. Upload."),
            ("The build is green. iOS comes next.", "The build is green."),
            ("Waiting for approx. two more, etc. and so on. Bye.", "Waiting for approx. two more, etc. and so on."),
            ('The button says "Stop. Now." and works. Good.', 'The button says "Stop. Now." and works.'),
            ('It said "Stop." Then it ended.', 'It said "Stop."'), ("It said “Stop.” Then it ended.", "It said “Stop.”"),
            ("Really?! Yes.", "Really?!"), ("Wait... What? Yes.", "Wait..."),
        ))

    def test_japanese_sentences(self):
        self.check((
            ("レビューが終わりました。次は公開です。", "レビューが終わりました。"),
            ("本当に消しますか？はい。", "本当に消しますか？"), ("できました！次へ進みます。", "できました！"),
            ("「保存。」を押すと、1.4.0（ベータ。）になります。次へ。", "「保存。」を押すと、1.4.0（ベータ。）になります。"),
            ("main.py を直しました。example.com で確認できます。", "main.py を直しました。"),
            ("- **重要：** 設定を変えました。\n- 次", "重要： 設定を変えました。"),
        ))

    def test_half_width_marks_between_chinese_or_japanese_words(self):
        self.check((("可以嗎?可以。", "可以嗎?"), ("好了!接著做。", "好了!"), ("いいですか?はい。", "いいですか?")))

    def test_markdown_is_removed(self):
        self.check((
            ("\n\n## 完成了，等你看 ##\n\n內文。", "完成了，等你看"),
            ("- **重點：** 先做 *這個*。\n- 第二項", "重點： 先做 這個。"),
            ("3. 第三步。", "第三步。"), ("- [x] 做好了", "做好了"), ("> 引用的話。後面", "引用的話。"),
            ("**整行粗體**\n- 細節", "整行粗體"), ("**兩行的\n粗體**", "兩行的"),
            ("[Draft PR](https://a.example/pull/8) 開好了，全過。交給你。", "Draft PR 開好了，全過。"),
            ("[說明](docs/a_(b).md)寫好了。", "說明寫好了。"), ("![畫面](x.png) 做好了。", "畫面 做好了。"),
            ("`make test` 全過。", "make test 全過。"),
            ("改了 `src/**/*.py` 和 `a_b. C`，好了。完", "改了 src/**/*.py 和 a_b. C，好了。"),
            ("檔名是 my_file_name，算式是 3 * 4 * 5。", "檔名是 my_file_name，算式是 3 * 4 * 5。"),
            (r"這是 \*星號\*。", "這是 *星號*。"),
            ("#16 合併了。", "#16 合併了。"),                 # not a heading
        ))

    def test_what_is_not_a_sentence_is_skipped(self):
        self.check((
            ("```sh\nmake test. ok\n```\n跑完了。", "跑完了。"),
            ("```\n只有程式碼", ""),
            ("| 欄 | 值 |\n|---|---|\n| a | b |\n結論在這裡。", "結論在這裡。"),
            ("---\n\n本文。", "本文。"),
            ('@"~/x/report. v2.md"\n報告在附件。', "報告在附件。"),
            ("[Image #1] 這張怪怪的\n（附圖 1 張，未保存）", "這張怪怪的"),
            ("[Image #1]\n（附圖 1 張，未保存）", ""),
        ))

    def test_html_is_only_text(self):
        self.check((
            ('<img src=x onerror="alert(1)"> 好了。後面', '<img src=x onerror="alert(1)"> 好了。'),
            ("<script>alert(1)</script>", "<script>alert(1)</script>"),
            ("[點我](javascript:alert(1)) 看看。", "點我 看看。"),
        ))

    def test_masked_also_when_markup_hid_the_value(self):
        self.assertEqual(first_sentence("檔案在 /Users/alice/x。"), "檔案在 ~/x。")
        self.assertEqual(first_sentence("提交 0a1b**2c3d4e** 好了。"), "提交 [hash] 好了。")
        self.assertEqual(first_sentence("提交 [hash](說明) 好了。"), "提交 [hash](說明) 好了。")

    def test_long_text_without_a_period_is_cut(self):
        got = first_sentence("很長" * 5000)
        self.assertEqual((len(got), got[-1]), (MAX_LEN, "…"))
        self.assertLessEqual(len(first_sentence("`a`" * 9000)), MAX_LEN)

    def test_private_use_characters_in_the_text_do_no_harm(self):
        self.assertEqual(first_sentence("圖示 \ue000\ue005 和 `code`。"), "圖示 和 code。")


class OwnerQuestionTest(unittest.TestCase):
    def test_the_line_above_the_options(self):
        text = "## 完成了\n\n細節。\n- 甲\n   - 甲的細節\n\n要照這張做嗎？\n   - 可以（建議）\n   - 不要\n（附圖 1 張，未保存）"
        self.assertEqual(owner_question(text), ("要照這張做嗎？", 1))
        self.assertEqual(owner_question("前言。\n\n請到 **設定** 頁面按確認。\n   - 按了"), ("請到 設定 頁面按確認。", 1))

    def test_first_of_several_and_how_many(self):
        text = "前言。\n\n1. 先做哪個？\n   - 甲\n   - 乙\n\n2. 要發布嗎？\n   - 要\n\n3. 還有別的嗎？"
        self.assertEqual(owner_question(text), ("先做哪個？", 3))
        text = "1. 第一步\n   - 細節\n\n可以開始嗎？\n   - 可以"  # the list belongs to the text above
        self.assertEqual(owner_question(text), ("可以開始嗎？", 1))
        self.assertEqual(owner_question("沒有編號的前言\n2. 要嗎？\n   - 要"), ("要嗎？", 1))

    def test_question_without_options(self):
        self.assertEqual(owner_question("收到。\n\n有哪幾點要改？"), ("有哪幾點要改？", 1))

    def test_questions_in_every_language_whatever_the_question_mark(self):
        for last in ("Which one do you want?", "Which one do you want？", "要用哪一個？", "要用哪個?請回覆", "どちらにしますか？",
                     "どちらにしますか?", "どちらにしますか。", "この案でよいでしょうか", "**この案でよいですか。**"):
            self.assertEqual(owner_question("Done. 完了。\n\n" + last), (last.strip("*"), 1), last)
        self.assertEqual(owner_question("Two ways.\n\n1. Which colour?\n   - Red\n   - Blue\n\n2. When?\n   - Today"),
                         ("Which colour?", 2))
        for text in ("See https://a.example/?b=2", "完了しました。\n確かに静かなほか"):  # no question
            self.assertEqual(owner_question(text)[0], text.split("\n")[0], text)

    def test_no_question_uses_the_first_sentence(self):
        self.assertEqual(owner_question("輪到你：把海報貼到門口。貼完說一聲。"), ("輪到你：把海報貼到門口。", 1))
        self.assertEqual(owner_question("開 http://127.0.0.1/?a=1 看。做完說一聲。\n連結 http://a.example/?b=2"),
                         ("開 http://127.0.0.1/?a=1 看。", 1))
        self.assertEqual(owner_question(None), ("", 1))

    def test_questions_that_the_sync_added(self):
        self.assertEqual(owner_question("說明\n• 用哪個？（甲／乙）\n• 何時？"), ("用哪個？（甲／乙）", 2))


if __name__ == "__main__":
    unittest.main()
