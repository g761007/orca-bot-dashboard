"""Colours come from static/tokens.css and from nowhere else, so both themes stay complete."""
import os
import re
import unittest

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
COLOUR_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|oklch|oklab|lab|lch)\(|\b(?:white|black)\b(?!-)")


def read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


class TokenTest(unittest.TestCase):
    def test_no_colour_outside_the_token_file(self):
        found = COLOUR_RE.findall(read("style.css") + read("settings.css"))
        for name in sorted(os.listdir(STATIC)):
            if name.endswith((".js", ".html")):
                found += ["%s: %s" % (name, m) for m in re.findall(
                    r"""(?:fill|stroke|color|background)[=:]\s*["']?(#[0-9a-fA-F]{3,8}|white|black|rgb)""", read(name))]
        self.assertEqual(found, [])

    def test_every_token_in_use_exists_and_every_token_is_used(self):
        tokens = read("tokens.css")
        defined = set(re.findall(r"(--[\w-]+)\s*:", tokens))
        files = [n for n in os.listdir(STATIC) if n.endswith((".js", ".css", ".html"))]
        everything = "".join(read(n) for n in files)
        used = set(re.findall(r"var\((--[\w-]*\w)", everything)) - {"--face"}  # --face-${n} in faces.js
        own = set(re.findall(r"(--[\w-]+)\s*:", everything)) | set(re.findall(r'setProperty\("(--[\w-]+)"', everything))
        self.assertEqual(used - own, set())
        faces = {t for t in defined if t.startswith("--face-") and t[7:].isdigit()}
        self.assertEqual(defined - used - faces, set())
        self.assertEqual(len(faces), 12)


if __name__ == "__main__":
    unittest.main()
