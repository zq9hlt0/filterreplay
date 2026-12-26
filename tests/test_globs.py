import unittest

from filterreplay.globs import Pattern, PatternError

# Pattern, paths it matches, paths it does not. Mirrors GitHub's cheat sheet.
TABLE = [
    ("*", ["README.md", ".env"], ["docs/a.md"]),
    ("**", ["a", "a/b/.c"], []),
    ("*.js", ["app.js"], ["src/app.js"]),
    ("**.js", ["app.js", "src/js/app.js"], ["app.jsx"]),
    ("docs/*", ["docs/README.md"], ["docs/a/b.md", "x/docs/a.md"]),
    ("docs/**", ["docs/README.md", "docs/a/b.md"], ["docs", "x/docs/a.md"]),
    ("docs/**/*.md", ["docs/README.md", "docs/a/b.md"], ["README.md", "docs/a.txt"]),
    ("**/docs/**", ["docs/hello.md", "dir/docs/my-file.txt"], ["mydocs/a"]),
    ("**/README.md", ["README.md", "js/README.md"], ["js/MYREADME.md"]),
    ("**/*src/**", ["a/src/app.js", "my-src/code/js/app.js"], ["a/source/x"]),
    ("**/*-post.md", ["my-post.md", "path/their-post.md"], ["post.md"]),
    ("**/migrate-*.sql", ["migrate-10.sql", "db/migrate-v1.0.sql"], ["migrate.sql"]),
    ("page.jsx?", ["page.js", "page.jsx"], ["page.jsxx"]),
    ("ab+c", ["abc", "abbbc"], ["ac"]),
    ("v[0-9].txt", ["v1.txt"], ["va.txt"]),
    (r"a\*b", ["a*b"], ["axb"]),
    ("a.b(c)|d", ["a.b(c)|d"], ["axb(c)|d"]),
]


class GlobTests(unittest.TestCase):
    def test_table(self):
        for text, yes, no in TABLE:
            pattern = Pattern(text)
            for path in yes:
                self.assertTrue(pattern.matches(path), (text, path))
            for path in no:
                self.assertFalse(pattern.matches(path), (text, path))

    def test_undefined_patterns_are_refused(self):
        for text in ("", "!", "?a", "+a", "a*?", "**+", "a??", "[!a]", "[", "[]", "[z-a]", "a\\"):
            with self.assertRaises(PatternError, msg=text):
                Pattern(text)


if __name__ == "__main__":
    unittest.main()
