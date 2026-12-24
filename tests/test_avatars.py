"""The owner's pictures of bots: only real pictures, only from avatars/, whatever a bot is called."""
import http.client
import json
import os
import tempfile
import threading
import unittest
import urllib.parse
from http.server import ThreadingHTTPServer
from unicodedata import normalize

from dashboard import avatars, server, store

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 40
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 40
WEBP = b"RIFF\x24\0\0\0WEBPVP8 " + b"\0" * 40
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'

NAMES = ["Nova", "小幫手", "Bot 1", "a&b=c#d?e%2Ff+g", "..", ".", "../secret", "/etc/hosts", "x/y", "x\\y",
         "%2e%2e%2fsecret", "Nova.png", ".hidden", "nul\0byte", "-rf", "é", "🤖", "<b>\"'", "Link", "Folder", "Pipe",
         "Vector", "Page", "Empty", "Huge", "Wrong", "secret", "N" * 5000]


class AvatarTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = cls.tmp.name
        db = os.path.join(root, "t.sqlite3")
        conn = store.connect(db)
        for n in NAMES:
            store.upsert_bot(conn, n, 1)
        conn.commit()
        conn.close()
        cls.folder = os.path.join(root, "avatars")
        os.makedirs(os.path.join(cls.folder, "x"))
        cls.write("../secret.png", PNG)  # beside the folder, where projects.ini is
        cls.write("x/y.png", PNG)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(
            db, lambda *_: None, projects_path=os.path.join(root, "projects.ini")))
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    @classmethod
    def write(cls, name, content):
        path = os.path.join(cls.folder, name)
        with open(path, "wb") as f:
            f.write(content)
        return path

    def put(self, name, content):
        self.addCleanup(os.remove, self.write(name, content))

    def request(self, path):
        conn = http.client.HTTPConnection(*self.httpd.server_address, timeout=5)
        try:
            conn.request("GET", path)
            res = conn.getresponse()
            return res.status, res.headers, res.read()
        finally:
            conn.close()

    def get(self, name):
        return self.request("/api/avatar?" + urllib.parse.urlencode({"name": name}))

    def listed(self):
        return json.loads(self.request("/api/view")[2])["pictures"]

    def test_all_three_types_with_a_type_taken_from_the_bytes(self):
        for file, content, ctype in (("Nova.png", PNG, "image/png"), ("Nova.jpg", JPEG, "image/jpeg"),
                                     ("Nova.JPEG", JPEG, "image/jpeg"), ("Nova.webp", WEBP, "image/webp"),
                                     ("Nova.png", WEBP, "image/webp")):
            with self.subTest(file=file, ctype=ctype):
                path = self.write(file, content)
                status, headers, body = self.get("Nova")
                listed = self.listed()
                os.remove(path)
                self.assertEqual((status, headers["Content-Type"], body), (200, ctype, content))
                self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
                self.assertEqual(listed, ["Nova"])

    def test_any_name_a_file_can_have_works(self):
        for name in ("小幫手", "Bot 1", "a&b=c#d?e%2Ff+g", "x\\y", "%2e%2e%2fsecret", "Nova.png", ".hidden", "-rf", "🤖",
                     "<b>\"'"):
            with self.subTest(name=name):
                self.put(name + ".png", PNG)
                self.assertEqual(self.get(name)[0], 200)
                self.assertIn(name, self.listed())

    def test_a_name_never_reaches_another_file(self):
        self.put("Nova.png", PNG)
        # All of these are known bots, and secret.png and x/y.png do exist.
        for name in ("..", ".", "../secret", "/etc/hosts", "x/y", "nul\0byte", "secret", "N" * 5000):
            with self.subTest(name=name[:20]):
                self.assertEqual(self.get(name)[0], 404)
        self.assertEqual(self.listed(), ["Nova"])
        for path in ("/api/avatar", "/api/avatar?name=", "/api/avatar?name=%FF%FE", "/api/avatar/Nova",
                     "/api/avatar/..%2Fsecret.png", "/avatars/Nova.png", "/static/../avatars/Nova.png",
                     "/../avatars/Nova.png", "/%2e%2e/avatars/Nova.png"):
            with self.subTest(path=path):
                self.assertEqual(self.request(path)[0], 404)

    def test_only_known_bots_and_only_the_exact_name(self):
        self.put("Nova.png", PNG)
        self.put("Stranger.png", PNG)
        for name in ("Stranger", "nova", "NOVA", "Nova ", "Nov", "Nova.png"):
            with self.subTest(name=name):
                self.assertEqual(self.get(name)[0], 404)
        self.assertEqual(self.listed(), ["Nova"])

    def test_an_accent_matches_in_both_ways_of_writing_it(self):
        self.put(normalize("NFD", "é") + ".png", PNG)
        self.assertEqual(self.get(normalize("NFC", "é"))[0], 200)

    def test_links_folders_and_pipes_are_refused(self):
        os.symlink(os.path.join(self.tmp.name, "secret.png"), os.path.join(self.folder, "Link.png"))
        os.mkdir(os.path.join(self.folder, "Folder.png"))
        os.mkfifo(os.path.join(self.folder, "Pipe.png"))
        try:
            for name in ("Link", "Folder", "Pipe"):  # a pipe without a writer must not block either
                self.assertEqual(self.get(name)[0], 404, name)
            self.assertEqual(self.listed(), [])
        finally:
            os.remove(os.path.join(self.folder, "Link.png"))
            os.rmdir(os.path.join(self.folder, "Folder.png"))
            os.remove(os.path.join(self.folder, "Pipe.png"))

    def test_a_folder_that_is_a_link_is_refused(self):
        self.put("Nova.png", PNG)
        with tempfile.TemporaryDirectory() as tmp:
            link = os.path.join(tmp, "avatars")
            os.symlink(self.folder, link)
            self.assertIsNone(avatars.load(link, "Nova"))
            self.assertEqual(avatars.available(link, ["Nova"]), [])
            self.assertIsNone(avatars.load(os.path.join(tmp, "missing"), "Nova"))

    def test_other_content_is_refused_whatever_the_file_is_called(self):
        for name, content in (("Vector.png", SVG), ("Page.jpg", b"<!doctype html><script>alert(1)</script>"),
                              ("Empty.webp", b""), ("Wrong.gif", b"GIF89a" + b"\0" * 40), ("Wrong.svg", SVG),
                              ("Wrong.png.txt", PNG)):
            self.put(name, content)
        for name in ("Vector", "Page", "Empty", "Wrong"):
            self.assertEqual(self.get(name)[0], 404, name)
        self.assertEqual(self.listed(), [])

    def test_size_limit(self):
        self.put("Huge.png", PNG.ljust(avatars.MAX_BYTES, b"\0"))
        self.assertEqual(len(self.get("Huge")[2]), avatars.MAX_BYTES)
        self.write("Huge.png", PNG.ljust(avatars.MAX_BYTES + 1, b"\0"))
        self.assertEqual(self.get("Huge")[0], 404)
        self.assertEqual(self.listed(), [])

    def test_a_usable_file_wins_over_a_broken_one_with_the_same_name(self):
        self.put("Nova.jpg", SVG)
        self.put("Nova.webp", WEBP)
        self.assertEqual(self.get("Nova")[1]["Content-Type"], "image/webp")


if __name__ == "__main__":
    unittest.main()
