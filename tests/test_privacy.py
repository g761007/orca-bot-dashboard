import time
import unittest

from dashboard.privacy import MASKED, mask_text, pr_url


def fake(*pieces):
    """Every key here is invented. It is put together from pieces, so that no whole one stands in this file."""
    return "".join(pieces)


BODY = "Dummy0" * 12  # letters and a digit, clearly no real key
# What it is, the text around it with one gap, and the invented secret for the gap.
SECRETS = [
    ("OpenAI, Anthropic", "%s", fake("sk", "-", BODY[:40])),
    ("GitHub", "%s", fake("gh", "p_", BODY[:36])),
    ("GitHub app", "%s", fake("gh", "u_", BODY[:36])),
    ("GitHub refresh", "%s", fake("gh", "r_", BODY[:36])),
    ("GitHub fine-grained", "%s", fake("github", "_pat_", BODY[:40])),
    ("GitLab", "%s", fake("gl", "pat-", BODY[:20])),
    ("Slack", "%s", fake("xo", "xb-", BODY[:30])),
    ("Slack app", "%s", fake("xa", "pp-1-", BODY[:30])),
    ("Slack webhook", "https://hooks.slack.com/services/%s", fake("T00DUMMY/", "B00DUMMY/", BODY[:24])),
    ("Discord webhook", "https://discord.com/api/webhooks/%s", fake("123456789012345678", "/", BODY[:60])),
    ("AWS key id", "%s", fake("AK", "IA", "DUMMY0DUMMY0DUMM")),
    ("AWS temporary key id", "%s", fake("AS", "IA", "DUMMY0DUMMY0DUMM")),
    ("AWS secret", "aws_secret_access_key = %s", fake(BODY[:19], "/", BODY[:20])),
    ("Google", "%s", fake("AI", "za", BODY[:35])),
    ("Google access", "%s", fake("ya", "29.", BODY[:60])),
    ("Google client", "%s", fake("GOC", "SPX-", BODY[:28])),
    ("Google refresh", "%s", fake("1/", "/0", BODY[:60])),
    ("Stripe", "%s", fake("sk", "_live_", BODY[:24])),
    ("Stripe restricted", "%s", fake("rk", "_live_", BODY[:24])),
    ("Stripe webhook", "%s", fake("wh", "sec_", BODY[:32])),
    ("npm", "%s", fake("np", "m_", BODY[:36])),
    ("PyPI", "%s", fake("py", "pi-", BODY[:60])),
    ("Hugging Face", "%s", fake("h", "f_", BODY[:34])),
    ("Linear", "%s", fake("lin", "_api_", BODY[:40])),
    ("Notion", "%s", fake("nt", "n_", BODY[:46])),
    ("SendGrid", "%s", fake("S", "G.", BODY[:22], ".", BODY[:43])),
    ("Telegram", "%s", fake("1234567890", ":A", "A", BODY[:33])),
    ("JWT", "%s", fake("ey", "J", BODY[:20], ".ey", "J", BODY[:30], ".", BODY[:40])),
    ("Bearer", "Authorization: Bearer %s", BODY[:32]),
    ("Basic", "authorization: basic %s", fake("ZHVt", "bXk6ZHVtbXkw")),
    ("password in an address", "postgres://app:%s@db.example.com/x", "dummy-Pass0"),
    ("password in a local address", "redis://:%s@localhost:6379/0", "dummyPass0"),
    ("password=", "password=%s", "dummyPass0"),
    ("DB_PASSWORD=", "export DB_PASSWORD='%s'", "dummy!Pass0"),
    ("password: with digits only", "password: %s", "00012345"),
    ("password in JSON", '{"password": "%s", "user": "x"}', "dummyPass0"),
    ("password in bold", "**密碼：** `%s`", "dummyPass0"),
    ("password in a query", "https://example.com/login?pwd=%s&next=/home", "dummyPass0"),
    ("password is", "The password is %s", "dummyPass01"),
    ("password is:", "Password is: %s", "dummy!Pass01"),
    ("密碼是", "新的密碼是 %s", "dummyPass01"),
    ("密碼是, nothing between", "密碼是%s", "dummyPass01"),
    ("密碼為", "登入密碼為：「%s」", "dummy-Pass0-Dummy9X"),
    ("密碼是, digits only", "密碼是%s", "00012345"),
    ("command line", "tool --password %s --verbose", "dummyPass0"),
    ("client secret", "client_secret: %s", BODY[:24]),
    ("api key", "apiKey = \"%s\"", BODY[:24]),
    ("token=", "https://example.com/hook?token=%s", BODY[:32]),
]
PEM = fake("-----BEGIN RSA ", "PRIVATE KEY-----")
PEM_END = fake("-----END RSA ", "PRIVATE KEY-----")

# Text that only looks a little like it, or talks about it. Not one character may change.
ORDINARY = """
請到設定頁重設密碼，密碼至少要 12 個字元，而且要有數字。
密碼：至少8個字，不能和上一次相同
密碼長度改成 16，token 上限改成 200000
把 token 換成短期的，過期時間 30 天；secret 不要寫進程式
登入失敗時顯示「密碼錯誤」，不要顯示 password 是什麼
API key 放在 .env，變數名稱是 OPENAI_API_KEY
Bearer token 要放在 Authorization header 裡
用 JWT 還是 session？eyJ 開頭的就是 JWT
私鑰的檔案開頭是 -----BEGIN PRIVATE KEY-----，結尾是 -----END PRIVATE KEY-----，中間是 base64
The password must have at least 12 characters and one digit.
password is required, the password is optional, passwords are case-sensitive
password is 8 characters or more, and 1 of them is a digit
The password is at least 12 characters, not 8, since v2.10.3
password is 12-digit numeric, password is 16characters long, passphrase is 20words-or-more
password is sha256 hashed, base64-encoded, then stored; the old password is md5-hashed-twice
The password is PBKDF2-SHA256 or Argon2id, never plain text; pwd is utf-8 text
The password is stored in config.db1.password by reset_password_v2.py, line 12345678
password is my_secret_2 in the example, the password is <PASSWORD_1> or $DB_PASS1 in others
The password is changed on 2026-12-24, and the password is 2026-12-24 in no case
密碼是必填欄位，密碼為空時顯示紅字，密碼是空的就不能送出
密碼是 8 到 16 個字，密碼為 12 位以上的英文和數字，密碼是8個字以上
密碼是 SHA256 雜湊後才存的，密碼為 PBKDF2-SHA256 的結果，密碼是 Argon2id 算的
密碼是 1Password 產生的，密碼是 OAuth2-only 的帳號沒有的
密碼是 2026-12-24 改的，密碼為 20261224 以後才需要，密碼是 100000 次迭代
密碼是什麼、密碼是誰設的、密碼為何要改，都記在 docs/password-rules-2026.md
密碼是用 bcrypt 存的，不是明碼；登入 3 次失敗就鎖 15 分鐘
password: required, token: optional, secret: string
password = None, secret = True, api_key: str
password=password, pwd=pwd, secret=secret
password=os.environ["DB_PASSWORD1"], api_key=config.db1.key, secret=settings.SECRET_KEY_2
password = getpass2("Password: "), secret=sha256(value), token=make_token_v2(user)
password=$DB_PASS1 api_key=${KEY_2} secret=<SECRET_1> token={{token1}} password=****1234
cd app && MAPS_API_KEY=  BUILD_CACHE_DIR=/tmp/run-7/out make test
export DB_PASSWORD= DB_HOST=db1.example.com SECRET= PORT=8080 TOKEN= NAME=long-enough-name-with-7
max_tokens=200000, token_count: 123456789012345678901234, tokens: 1500
secret: projects/123456/secrets/deploy-key/versions/7
password: secrets1.yaml, private_key: ~/.ssh/id_ed25519, api_key: https://example.com/v2/keys/1
secret rotation: 2026-12-24, access key: 2026-12-24
Basic authentication, basic understanding, bearer of bad news
Bearer authentication-with-refresh-tokens
postgres://user:password@localhost/db is the default in the docs
http://localhost:8770/project?name=a@b and https://example.com:8443/x@y
(https://example.com:80),me and you@home
https://github.com/acme/widget.git, ssh://github.com/acme/widget
fix(auth): rotate the npm token and drop pypi-publish-action-from-the-workflow
feat: sk-learn 1.5.2 → 1.6.0, bump xapp-sdk, use hf_hub_download and npm_config_registry
chore: update AIza prefix check, SG.UI tokens and ASIA region (ASIA-NORTHEAST1)
rename password_reset_v2.py, secret-santa-2026.md, api-key-rotation.md, token2json.js
v1.2.3-beta.4, 2026.12.24, 10.15.7, 1.4.321, build 20261224001
-home-page 的樣式和 All-Users-group 不變，C:\\Program Files\\Users 也是
12:30 開會，比例 16:9，編號 1234567890:ABC
""".strip().split("\n")


class SecretTest(unittest.TestCase):
    def test_keys_and_passwords_are_replaced_and_nothing_around_them(self):
        for name, text, secret in SECRETS:
            for before, after in (("", ""), ("見 ", "。"), ("設定是", "，記得換掉"), ("`", "`"), ("(", ")"), ("first\n", "\nlast")):
                with self.subTest(name, before=before):
                    self.assertEqual(mask_text(before + text % secret + after), before + text % MASKED + after)

    def test_a_key_that_touches_chinese_text_is_found(self):
        for name, text, secret in SECRETS:
            if text == "%s":
                with self.subTest(name):
                    self.assertEqual(mask_text("金鑰%s是舊的" % secret), "金鑰%s是舊的" % MASKED)

    def test_private_key_blocks(self):
        lines = "\n".join([BODY[:64]] * 3)
        for name, text, want in (
            ("whole", "a\n%s\n%s\n%s\nb", "a\n%s\nb"),
            ("in JSON", '{"key": "%s\\n%s\\n%s\\n"}', '{"key": "%s\\n"}'),
        ):
            with self.subTest(name):
                self.assertEqual(mask_text(text % (PEM, lines.replace("\n", "\\n") if name == "in JSON" else lines, PEM_END)),
                                 want % MASKED)
        self.assertEqual(mask_text("%s\n%s\n\n之後的文字 stays here" % (PEM, lines)), "%s之後的文字 stays here" % MASKED)  # cut off
        self.assertEqual(mask_text("%s\nProc-Type: 4,ENCRYPTED\n\n%s\n%s" % (PEM, lines, PEM_END)), MASKED)

    def test_ordinary_text_stays_as_it_is(self):
        for text in ORDINARY:
            with self.subTest(text):
                self.assertEqual(mask_text(text), text)

    def test_hashes_keep_their_own_mark(self):
        self.assertEqual(mask_text("fix: reset the password (0a1b2c3d)"), "fix: reset the password ([hash])")

    def test_home_folders_in_other_ways_of_writing(self):
        for text, want in (("~/.claude/projects/-Users-alice-Documents-app/x", "~/.claude/projects/~-Documents-app/x"),
                           ("file:%2FUsers%2Falice%2Fx.md", "file:~%2Fx.md"), ("open C:\\Users\\alice\\x.md", "open ~\\x.md"),
                           ("(-Users-alice)", "(~)")):
            self.assertEqual(mask_text(text), want)

    def test_long_texts_are_quick(self):
        for name, text in (("letters", "a" * 100000), ("words", "password " * 12000), ("dots", "a.b-" * 25000),
                           ("begin", (PEM + "\n") * 2000 + "x" * 60000),
                           ("names", "token=" * 16000), ("sentences", "password is " * 8000), ("one value", "password=" + "x" * 99000), ("colons", "https://a:" * 10000)):
            with self.subTest(name):
                start = time.perf_counter()
                mask_text(text)
                self.assertLess(time.perf_counter() - start, 1)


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
                 "orca_session_id:abc-1", "task_9f8e", "a+b@users.example.com", "ghp_abcdefghijklmnop1234", "Acorn：", "password=dummyPass0",
                 "redis://:dummyPass0@localhost", "Bearer " + BODY[:20], PEM + "\n" + BODY + "\n" + PEM_END]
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
