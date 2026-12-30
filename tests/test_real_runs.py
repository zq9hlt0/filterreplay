"""What GitHub Actions really did with these filters.

Each name in FILTERS was a workflow with that push filter. Each row of PUSHES
is one push to a public repository: the files it changed, and the workflows
GitHub ran for it.

The branch filter tables further down come from pushes to new branches and from
pull requests opened in the same repository.
"""

import json
import unittest

from filterreplay.globs import Pattern
from filterreplay.skip import asks_to_skip
from filterreplay.workflow import Trigger, parse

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


# Branch filters. Each name was a workflow with these filters.
PUSH_FILTERS = {
    "b1": {"branches": ["probe/*"]},
    "b2": {"branches": ["probe/**"]},
    "b3": {"branches": ["probe/v[0-9]"]},
    "b4": {"branches": ["probe/ab+c"]},
    "b5": {"branches": ["probe/rel?"]},
    "b6": {"branches": ["probe/**", "!probe/**-alpha", "probe/keep-alpha"]},
    "b7": {"branches-ignore": ["probe/v*", "probe/x/**"]},
    "b8": {"branches": ["**/leaf"]},
    "b9": {"branches": ["probe/**"], "paths": ["a.txt"]},
    "b10": {"branches-ignore": ["probe/a*"], "paths-ignore": ["a.txt"]},
}

# One push of one commit to a new branch: branch, changed file, what ran.
PUSH_RUNS = [
    ("probe/v1", "a.txt", "b1 b2 b3 b6 b9"),
    ("probe/v12", "b.txt", "b1 b2 b6 b10"),
    ("probe/abc", "a.txt", "b1 b2 b4 b6 b7 b9"),
    ("probe/abbbc", "b.txt", "b1 b2 b4 b6 b7"),
    ("probe/ac", "a.txt", "b1 b2 b6 b7 b9"),
    ("probe/re", "b.txt", "b1 b2 b5 b6 b7 b10"),
    ("probe/rel", "a.txt", "b1 b2 b5 b6 b7 b9"),
    ("probe/rell", "b.txt", "b1 b2 b6 b7 b10"),
    ("probe/rc-alpha", "a.txt", "b1 b2 b7 b9"),
    ("probe/keep-alpha", "b.txt", "b1 b2 b6 b7 b10"),
    ("probe/x/y", "a.txt", "b2 b6 b9"),
    ("probe/x/leaf", "b.txt", "b2 b6 b8 b10"),
    ("probe/leaf", "a.txt", "b1 b2 b6 b7 b8 b9"),
    ("probeother", "b.txt", "b7 b10"),
]

PULL_REQUEST_FILTERS = {
    "p1": {"paths": ["page.jsx?"]},
    "p2": {"paths": ["v[0-9].txt", "ab+c"]},
    "p3": {"paths": ["sub/**", "!sub/**/*.md", "sub/keep.md"]},
    "p4": {"paths-ignore": ["ig?[0-9].txt"]},
    "p5": {"branches": ["pr-base/**", "!pr-base/**-alpha"]},
    "p6": {"branches-ignore": ["pr-base/v*"]},
    "p7": {"branches": ["pr-head/**"]},
    "p8": {"branches": ["pr-base/v[0-9]+"], "paths": ["**.md"]},
}

# Base branch, every file the pull request changed, what ran for its head.
PULL_REQUEST_RUNS = [
    ("pr-base/main", "page.js", "p1 p4 p5 p6"),
    ("pr-base/main", "abbbc", "p2 p4 p5 p6"),
    ("pr-base/main", "sub/a.md", "p4 p5 p6"),
    ("pr-base/main", "ig1.txt", "p5 p6"),
    ("pr-base/v12", "v1.txt notes.md", "p2 p4 p5 p8"),
    ("pr-base/x-alpha", "sub/keep.md", "p3 p4 p6"),
    ("pr-base/main", "page.jsx", "p1 p4 p5 p6"),
    ("pr-base/main", "page.jsx other", "p1 p4 p5 p6"),
]


# One commit per push: its message, and whether the push workflow ran.
SKIP_RUNS = [
    ("Probe [skip ci]", False),
    ("Probe [ci skip]", False),
    ("Probe [no ci]", False),
    ("Probe [skip actions]", False),
    ("Probe [actions skip]", False),
    ("Probe body\n\nA body with [skip ci].", False),
    ("Probe [SKIP CI]", True),
    ("Probe [skip  ci]", True),
    ("Probe trailer\n\n\nskip-checks: true", False),
    ("Probe compact trailer\n\n\nskip-checks:true", False),
    ("Probe one blank line\n\nskip-checks: true", True),
    ("Probe trailer order\n\n\nskip-checks: true\nOther: value", True),
    ("Probe false trailer\n\n\nskip-checks: false", True),
    ("Probe trailer case\n\n\nSkip-Checks: True", True),
]


# '!' inside paths-ignore, which GitHub does not document. Each row of
# IGNORE_RUNS is one push, and of IGNORE_PR_RUNS one same-repository pull request.
IGNORE_NEGATIONS = {
    "n1": ["d/**", "!d/keep.txt"],
    "n2": ["!d/keep.txt", "d/**"],
    "n3": ["d/**", "!d/keep.txt", "d/k*"],
    "n4": ["!d/keep.txt"],
    "n5": ["d/**"],
}
IGNORE_RUNS = [
    ("d/keep.txt", "n1 n4"),
    ("d/other.txt", "n4"),
    ("e/x.txt", "n1 n2 n3 n4 n5"),
    ("d/keep.txt d/other.txt", "n1 n4"),
]
IGNORE_PR_RUNS = [
    ("d/keep.txt", "n1 n4"),
    ("d/other.txt", "n4"),
    ("e/x.txt", "n1 n2 n3 n4 n5"),
    ("d/keep.txt d/other.txt", "n1 n4"),
    ("d/keep.txt e/x.txt", "n1 n2 n3 n4 n5"),
]


class RealRunTests(unittest.TestCase):
    def test_negation_in_paths_ignore_agrees_with_github(self):
        for event, rows in (("push", IGNORE_RUNS), ("pull_request", IGNORE_PR_RUNS)):
            triggers = {
                name: parse(json.dumps({"on": {event: {"paths-ignore": patterns}}}),
                            name)[0][event]
                for name, patterns in IGNORE_NEGATIONS.items()}
            for files, ran in rows:
                with self.subTest(event=event, files=files):
                    self.assertEqual(
                        {n for n, t in triggers.items() if t.runs(files.split())},
                        set(ran.split()))

    def test_skip_messages_agree_with_github(self):
        for message, ran in SKIP_RUNS:
            with self.subTest(message=message):
                self.assertEqual(asks_to_skip(message + "\n"), not ran)

    def test_replay_agrees_with_github(self):
        triggers = {name: Trigger(kind, tuple(map(Pattern, patterns)))
                    for name, (kind, patterns) in FILTERS.items()}
        for files, ran in PUSHES:
            with self.subTest(files=files):
                self.assertEqual(
                    {n for n, t in triggers.items() if t.runs(files.split())},
                    set(ran.split()))

    def test_branch_filters_agree_with_github(self):
        for event, filters, rows in (("push", PUSH_FILTERS, PUSH_RUNS),
                                     ("pull_request", PULL_REQUEST_FILTERS,
                                      PULL_REQUEST_RUNS)):
            triggers = {name: parse(json.dumps({"on": {event: config}}), name)[0][event]
                        for name, config in filters.items()}
            for branch, files, ran in rows:
                with self.subTest(event=event, branch=branch, files=files):
                    self.assertEqual(
                        {n for n, t in triggers.items()
                         if t.allows(branch) and t.runs(files.split())},
                        set(ran.split()))


if __name__ == "__main__":
    unittest.main()
