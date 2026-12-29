"""What GitHub Actions really did with these filters.

Each name in FILTERS was a workflow with that push filter. Each row of PUSHES
is one push to a public repository: the files it changed, and the workflows
GitHub ran for it.
"""

import unittest

from filterreplay.globs import Pattern
from filterreplay.workflow import Trigger

FILTERS = {
    "q1": ("paths", ["page.jsx?"]),
    "q2": ("paths", ["ab+c"]),
    "q3": ("paths", ["v[0-9].txt"]),
    "q4": ("paths", ["sub/**", "!sub/**/*.md", "sub/keep.md"]),
    "q5": ("paths", ["[ab]x"]),
    "q6": ("paths", ["f[a-c0-2]z"]),
    "q7": ("paths", ["*.jsx?"]),
    "q8": ("paths", ["n[0-9]+.log"]),
    "q9": ("paths", ["[0-9]?y"]),
    "q10": ("paths", ["k.?m"]),
    "q11": ("paths", ["m/?n"]),
    "q12": ("paths-ignore", ["ig?[0-9].txt"]),
    "q13": ("paths", ["r\\?s"]),
    "q14": ("paths", ["**/t[0-9]?.md"]),
}

PUSHES = [
    ("page.js", "q1 q7 q12"),
    ("page.jsx", "q1 q7 q12"),
    ("page.jsxx", "q12"),
    ("page.j", "q12"),
    ("ac", "q12"),
    ("abc", "q2 q12"),
    ("abbbc", "q2 q12"),
    ("v1.txt", "q3 q12"),
    ("va.txt", "q12"),
    ("v12.txt", "q12"),
    ("sub/a.txt", "q4 q12"),
    ("sub/a.md", "q12"),
    ("sub/keep.md", "q4 q12"),
    ("ax", "q5 q12"),
    ("bx", "q5 q12"),
    ("cx", "q12"),
    ("abx", "q12"),
    ("faz", "q6 q12"),
    ("f1z", "q6 q12"),
    ("fdz", "q12"),
    ("a.js", "q7 q12"),
    ("a.jsx", "q7 q12"),
    ("n1.log", "q8 q12"),
    ("n123.log", "q8 q12"),
    ("n.log", "q12"),
    ("y", "q9 q12"),
    ("1y", "q9 q12"),
    ("11y", "q12"),
    ("km", "q10 q12"),
    ("k.m", "q10 q12"),
    ("kxm", "q12"),
    ("mn", "q11 q12"),
    ("m/n", "q11 q12"),
    ("i1.txt", ""),
    ("ig1.txt", ""),
    ("ig1.md", "q12"),
    ("r?s", "q12 q13"),
    ("rs", "q12"),
    ("t1.md", "q12 q14"),
    ("d/t.md", "q12 q14"),
    ("d/t12.md", "q12"),
    ("sub/b.md sub/b.txt", "q4 q12"),
    ("ig2.txt other", "q12"),
]


class RealRunTests(unittest.TestCase):
    def test_replay_agrees_with_github(self):
        triggers = {name: Trigger(kind, tuple(map(Pattern, patterns)))
                    for name, (kind, patterns) in FILTERS.items()}
        for files, ran in PUSHES:
            with self.subTest(files=files):
                self.assertEqual(
                    {n for n, t in triggers.items() if t.runs(files.split())},
                    set(ran.split()))


if __name__ == "__main__":
    unittest.main()
