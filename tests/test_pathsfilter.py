import os
import unittest

from tests.test_cli import WF, CliTests

FILTERS = ".github/filters.yml"


def jobs(filters, extra=""):
    block = "".join(f"            {line}\n" for line in filters.splitlines())
    return ("on: [push]\njobs:\n  changes:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - uses: dorny/paths-filter@v4\n        id: filter\n        with:\n"
            f"{extra}          filters: |\n{block}")


class PathsFilterTests(CliTests):
    """Inherits the four commits: add ci, code, docs, config."""

    def rows(self, *args):
        [item] = self.report(*args)["workflows"]
        return {row["filter"]: row for row in item["filters"]}

    def install(self, text, files=()):
        self.commit("filters", {WF: text, **dict(files)})

    def test_narrowing_a_filter_lists_commits_that_turn_false(self):
        self.install(jobs("app:\n  - '**'\nsrc:\n  - 'src/**'"))
        self.write(WF, jobs("app:\n  - 'src/**'\nsrc:\n  - 'src/**'"))
        rows = self.rows("--history", "HEAD~1")
        self.assertEqual((rows["app"]["before"], rows["app"]["after"]), (4, 1))
        self.assertEqual(self.subjects(rows["app"]), ["config", "docs", "add ci"])
        self.assertEqual((rows["src"]["before"], rows["src"]["after"]), (1, 1))
        code, out, _ = self.run_cli("--history", "HEAD~1", "--fail-on-skip")
        self.assertEqual(code, 1)
        self.assertIn("filter app (job changes): true 4 -> 1", out)
        self.assertIn("newly false: 3", out)

    def test_added_and_removed_filters(self):
        self.install(jobs("old:\n  - 'src/**'"))
        self.write(WF, jobs("new:\n  - 'docs/**'"))
        rows = self.rows("--history", "HEAD~1")
        self.assertEqual((rows["old"]["before"], rows["old"]["after"]), (1, 0))
        self.assertEqual((rows["new"]["before"], rows["new"]["after"]), (0, 1))

    def test_a_filter_file_change_counts_with_an_unchanged_workflow(self):
        text = ("on: [push]\njobs:\n  c:\n    steps:\n      - uses: dorny/paths-filter@v4\n"
                f"        with:\n          filters: {FILTERS}\n")
        self.install(text, {FILTERS: "src:\n  - 'src/**'\n"})
        self.assertEqual(self.report()["workflows"], [])
        self.write(FILTERS, "src:\n  - 'docs/**'\n")
        rows = self.rows("--history", "HEAD~1")
        self.assertEqual(self.subjects(rows["src"]), ["code"])
        self.assertEqual(self.subjects(rows["src"], "newly_run"), ["docs"])
        os.remove(os.path.join(self.repo, FILTERS))
        code, out, _ = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn("is not there", out)

    def test_change_types_anchors_and_quantifiers(self):
        self.install(jobs("shared: &shared\n  - 'common/**'\nsrc:\n  - *shared\n"
                          "  - added|deleted: 'src/**'"))
        self.commit("edit", {"src/app.py": "2"})
        self.commit("shared", {"common/a": "1"})
        rows = self.rows(WF)
        self.assertEqual(self.subjects(rows["src"], "newly_run"), [])
        self.assertEqual(rows["src"]["after"], 2)  # "code" added it, "shared"; "edit" modified it
        self.write(WF, jobs("src:\n  - '**'\n  - '!docs/**'",
                            "          predicate-quantifier: every\n"))
        self.assertEqual(self.rows()["src"]["after"], 6)  # all but "docs"
        self.write(WF, jobs("src:\n  - '!docs/**'\n  - 'src/**'",
                            "          predicate-quantifier: some-with-excludes\n"))
        self.assertEqual(self.rows()["src"]["after"], 2)

    def test_negation_under_some_and_dead_patterns_are_flagged(self):
        self.write(WF, jobs("app:\n  - 'src'\n  - '!docs/**'"))
        report = self.report()
        [item] = report["workflows"]
        # "add ci", "code" and "config"; "docs" only touches the excluded folder
        self.assertEqual(item["filters"][0]["after"], 3)
        self.assertEqual(item["dead_filter_patterns"],
                         [{"job": "changes", "filter": "app", "pattern": "src",
                           "suggestion": "src/**"}])
        self.assertTrue(any("matches every file it does not name" in n for n in report["notes"]))

    def test_an_id_added_to_a_step_keeps_it_the_same_step(self):
        text = jobs("src:\n  - 'src/**'")
        self.install(text.replace("        id: filter\n", ""))
        self.write(WF, text)
        [row] = self.report()["workflows"][0]["filters"]
        self.assertEqual((row["before"], row["after"]), (1, 1))

    def test_skip_message_commits_are_left_out(self):
        self.install(jobs("app:\n  - '**'"))
        self.commit("quiet [skip ci]", {"setup.cfg": "2"})
        self.assertEqual(self.rows(WF)["app"]["before"], 5)

    def test_what_cannot_be_replayed_is_an_error(self):
        for text, message in (
            (jobs("app:\n  - 'a**'"), "whole path segment"),
            (jobs("app:\n  - changed: 'a'"), "unknown change type"),
            (jobs("app:\n  - '${{ env.X }}'"), "expressions"),
            (jobs("app: 'a'", "          predicate-quantifier: most\n"), "predicate-quantifier"),
            (jobs("- 'a'\n- 'b'"), "must be a mapping"),
            (jobs("../outside.yml"), "is not followed"),
            (jobs("app:\n  - added|: 'a'"), "unknown change type"),
            (jobs("app:\n  - 1: 'a'"), "unknown change type"),
        ):
            self.write(WF, text)
            code, out, _ = self.run_cli()
            self.assertEqual(code, 2, text)
            self.assertIn(message, out)

    def test_an_unchanged_unreadable_step_does_not_stop_the_rest(self):
        text = jobs("app:\n  - '${{ env.X }}'")
        self.install(text)
        other = ".github/workflows/other.yml"
        self.commit("other", {other: "on:\n  push:\n    paths: ['src/**']\njobs: {}\n"})
        self.write(other, "on:\n  push:\n    paths: ['docs/**']\njobs: {}\n")
        report = self.report()
        self.assertEqual([w["file"] for w in report["workflows"]], [other])
        self.write(WF, "# edited\n" + text)
        report = self.report()
        self.assertEqual(report["errors"], [])
        self.assertTrue(any("unchanged and not replayed" in n for n in report["notes"]))

    def test_one_unreadable_filter_does_not_hide_the_others(self):
        self.install(jobs("odd:\n  - '!(a)/**'\nsrc:\n  - 'src/**'"))
        self.write(WF, jobs("odd:\n  - '!(a)/**'\nsrc:\n  - 'docs/**'"))
        report = self.report()
        self.assertEqual([r["filter"] for r in report["workflows"][0]["filters"]], ["src"])
        self.assertEqual(report["errors"], [])
        self.assertTrue(any("extglobs" in n for n in report["notes"]))
        self.write(WF, jobs("odd:\n  - '!(b)/**'\nsrc:\n  - 'docs/**'"))
        code, out, _ = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn("not replayed:", out)
        self.assertIn("filter src", out)


del CliTests  # its own tests run from test_cli

if __name__ == "__main__":
    unittest.main()
