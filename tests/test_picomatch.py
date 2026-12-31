import json
import os
import unittest

from filterreplay.globs import PatternError
from filterreplay.picomatch import Glob

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "picomatch.json")


class PicomatchTests(unittest.TestCase):
    def test_agrees_with_the_library(self):
        with open(FIXTURE, encoding="utf-8") as handle:
            data = json.load(handle)
        for pattern, matched in data["results"].items():
            glob = Glob(pattern)
            self.assertEqual([p for p in data["paths"] if glob.accepts(p)], matched, pattern)

    def test_what_is_not_compared_is_rejected(self):
        for pattern in ("", "!", "!!a", "a**", "**.js", "a/(b|c)", "+(a)", "a|b", "a\\*", "src/",
                        "a//b", "/a", "../a", "a/./b", "{a}", "{a,}", "{1..3}", "{a/x,b}",
                        "{a*,b}", "{a,{b,c}}",
                        "{a,.}/x", "notepad++.xml", "c++*", "a$$", "{a+,b}+", "[!a]", "[^a]", "{a,b}+", "[ab]+", '"a"'):
            with self.assertRaises(PatternError, msg=pattern):
                Glob(pattern)


if __name__ == "__main__":
    unittest.main()
