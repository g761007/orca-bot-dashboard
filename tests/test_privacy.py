import unittest

from dashboard.privacy import mask_text, pr_url


class MaskTextTest(unittest.TestCase):
    def test_home_paths_become_tilde(self):
        self.assertEqual(mask_text("看 /Users/alice/orca/x.md 的設定"), "看 ~/orca/x.md 的設定")
        self.assertEqual(mask_text("/home/bob/a"), "~/a")

    def test_internal_ids_are_hidden(self):
        s = mask_text("chat 12345678-1234-4abc-8def-1234567890ab via orca_session_id:abc-123 and term_9f8e")
        self.assertNotIn("12345678", s)
        self.assertNotIn("orca_session_id", s)
        self.assertNotIn("term_9f8e", s)
        self.assertEqual(s.count("[id]"), 3)

    def test_message_ids_and_email_addresses_hidden(self):
        s = mask_text("see msg_0123456789 from Alice <12345+alice@users.noreply.example.com>")
        self.assertEqual(s, "see [id] from Alice <[email]>")

    def test_commit_hashes_hidden_but_versions_and_words_kept(self):
        self.assertEqual(mask_text("revert 0a1b2c3d"), "revert [hash]")
        self.assertEqual(mask_text("Birch 0.2.3 發布"), "Birch 0.2.3 發布")
        self.assertEqual(mask_text("add facade"), "add facade")  # letters only, not a hash

    def test_token_like_strings_hidden(self):
        self.assertNotIn("ghp_", mask_text("token ghp_abcdefghijklmnop1234"))

    def test_masking_twice_equals_masking_once(self):
        parts = ["/Users/alice/a", "/home/bob", "/Users/home/x", "12345678-1234-4abc-8def-1234567890ab", "0a1b2c3d4e",
                 "orca_session_id:abc-1", "task_9f8e", "a+b@users.example.com", "ghp_abcdefghijklmnop1234", "Acorn："]
        for a in parts:
            for b in parts:
                for joint in ("", " ", "@", "/", ":", "-", "的"):
                    once = mask_text(a + joint + b)
                    self.assertEqual(mask_text(once), once, a + joint + b)

    def test_empty(self):
        self.assertEqual(mask_text(None), "")


class PrUrlTest(unittest.TestCase):
    def test_only_well_formed_refs(self):
        self.assertEqual(pr_url("acme/widget#7"), "https://github.com/acme/widget/pull/7")
        self.assertIsNone(pr_url("javascript:alert(1)#1"))
        self.assertIsNone(pr_url("acme/widget"))
        self.assertIsNone(pr_url(None))


if __name__ == "__main__":
    unittest.main()
