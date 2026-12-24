"""What the server has to say reaches the pages as a code with values, never as a sentence."""
import json
import unittest

from dashboard import messages
from dashboard.messages import Problem


class ProblemTest(unittest.TestCase):
    def test_a_sentence_for_the_terminal_and_data_for_the_pages(self):
        p = Problem("orca_failed", command="bot list", exit=1)
        self.assertEqual(str(p), "orca bot list failed (exit 1)")
        self.assertEqual(p.data(), {"code": "orca_failed", "command": "bot list", "exit": 1})

    def test_values_are_only_text(self):
        for value in ("{exit}", "{0}", "%s", "<b>x</b>", "{command.__class__}"):
            self.assertIn(value, str(Problem("orca_timeout", command=value)))

    def test_the_stored_form_is_masked_and_comes_back(self):
        text = messages.to_text([
            Problem("orca_not_run", path="/Users/alice/bin/orca", reason='password="dummyPass0dummyPass0" is wrong'),
            Problem("item_unreadable", number=7, type="KeyError")])
        self.assertNotIn("alice", text)
        self.assertNotIn("dummyPass0", text)
        first, second = messages.from_text(text)  # masking does not break the JSON
        self.assertEqual((first["code"], first["path"]), ("orca_not_run", "~/bin/orca"))
        self.assertEqual(second, {"code": "item_unreadable", "number": 7, "type": "KeyError"})

    def test_what_an_older_version_stored(self):
        self.assertIsNone(messages.from_text(None))
        for text in ("找不到 orca CLI；請設定 ORCA_BIN 指向 orca 執行檔", "", "7", "[]", "null", '{"code": "x"}', '["x"]', '[{"a": 1}]'):
            self.assertEqual(messages.from_text(text), [{"code": "old_text", "text": text}], text)
        self.assertEqual(messages.from_text(json.dumps([{"code": "newer"}])), [{"code": "newer"}])  # the page has a general sentence


if __name__ == "__main__":
    unittest.main()
