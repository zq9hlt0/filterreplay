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

    def test_filters_inside_local_composite_actions_are_replayed(self):
        outer, inner = ".github/actions/outer/action.yml", ".github/actions/inner/action.yaml"

        def composite(step):
            return f"runs:\n  using: composite\n  steps:\n{step}"

        def filtered(pattern):
            return composite("    - uses: dorny/paths-filter@v4\n      id: f\n      with:\n"
                             f"        filters: |\n          src:\n            - '{pattern}'\n")

        text = ("on: [push]\njobs:\n  changes:\n    steps:\n"
                "      - uses: ./.github/actions/outer\n")
        self.install(text, {outer: composite("    - uses: ./.github/actions/inner/\n"),
                            inner: filtered("src/**")})
        self.assertEqual(self.report()["workflows"], [])
        self.write(inner, filtered("srcc/**"))
        [item] = self.report("--history", "HEAD~1")["workflows"]
        [row], [dead] = item["filters"], item["dead_filter_patterns"]
        self.assertEqual((row["before"], row["after"]), (1, 0))
        self.assertEqual(self.subjects(row), ["code"])
        self.assertEqual((row["action"], dead["pattern"]), ("./.github/actions/inner", "srcc/**"))
        code, out, _ = self.run_cli("--history", "HEAD~1", "--fail-on-skip")
        self.assertEqual(code, 1)
        self.assertIn("filter src (job changes, ./.github/actions/inner): true 1 -> 0", out)
        self.assertIn("newly false: 1", out)
        self.assertIn("'srcc/**' in ./.github/actions/inner", out)

        # each side is read at its own ref
        self.git("commit", "-qam", "typo")
        [item] = self.report("--old", "HEAD~1", "--new", "HEAD")["workflows"]
        self.assertEqual((item["filters"][0]["before"], item["filters"][0]["after"]), (1, 0))

        # naming the calling step does not make it another step
        self.write(WF, text + "        id: outer\n")
        self.write(inner, filtered("src/**"))
        [row] = self.report()["workflows"][0]["filters"]
        self.assertGreater(row["after"], row["before"])

    def given(self, value="", default="src: src/**", step="${{ inputs.filters }}"):
        """A caller and a local action that takes its filters as an input."""
        action = (f"inputs:\n  Filters:\n    default: '{default}'\nruns:\n  using: composite\n"
                  "  steps:\n    - uses: dorny/paths-filter@v4\n      with:\n"
                  f"        filters: {step}\n")
        call = "on: [push]\njobs:\n  c:\n    steps:\n      - uses: ./a\n"
        if value:
            call += f"        with:\n          filters: \"{value}\"\n"
        return {WF: call, "a/action.yml": action}

    def change(self, before, after):
        for path, text in before.items():
            self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "before")
        for path, text in after.items():
            self.write(path, text)

    def test_a_changed_input_or_default_lists_commits_that_turn_false(self):
        for before, after in (
            (self.given("src: src/**"), self.given("src: srcc/**")),
            (self.given(), self.given(default="src: srcc/**")),
            (self.given(), self.given("src: srcc/**")),  # passing beats the default
            (self.given("src", step="\"src: ${{inputs.FILTERS}}/**\""),
             self.given("srcc", step="\"src: ${{inputs.FILTERS}}/**\"")),
        ):
            self.change(before, after)
            [row] = self.rows("--history", "HEAD").values()
            self.assertEqual((row["before"], row["after"]), (1, 0), after)
            self.assertEqual(self.subjects(row), ["code"])
            self.assertEqual(self.run_cli("--fail-on-skip")[0], 1)
            self.git("checkout", "-q", ".")

    def test_inputs_are_passed_through_nested_actions(self):
        def files(pattern):
            built = self.given("${{ inputs.paths }}")
            outer = (f"inputs:\n  paths:\n    default: '{pattern}'\nruns:\n  using: composite\n"
                     "  steps:\n" + built[WF].split("steps:\n")[1])
            return {WF: "on: [push]\njobs:\n  c:\n    steps:\n      - uses: ./outer\n",
                    "outer/action.yml": outer, "a/action.yml": built["a/action.yml"]}

        self.change(files("src: src/**"), files("src: srcc/**"))
        [row] = self.rows().values()
        self.assertGreater(row["before"], row["after"])

    def test_an_input_set_by_another_expression_is_not_replayed(self):
        self.change(self.given("src: src/**"), self.given("src: ${{ env.DIR }}"))
        code, out, _ = self.run_cli()
        self.assertEqual(code, 2, out)
        self.assertIn("expressions cannot be replayed", out)
        self.change(self.given(default="${{ github.ref }}"),
                    self.given(default="${{ github.sha }}"))
        self.assertEqual(self.run_cli()[0], 2)
        self.change(self.given(step="${{ inputs.filters || 'a' }}"),
                    self.given("src: b", step="${{ inputs.filters || 'a' }}"))
        self.assertEqual(self.run_cli()[0], 2)

    CALLED = ".github/workflows/changes.yml"

    def reusable(self, value="src: src/**", default="src: src/**", on="workflow_call",
                 step="${{ inputs.filters }}", passed=True):
        """A caller and a reusable workflow that takes its filters as an input."""
        called = (f"on:\n  {on}:\n    inputs:\n      filters:\n        type: string\n"
                  f"        default: '{default}'\njobs:\n  detect:\n    steps:\n"
                  "      - uses: dorny/paths-filter@v4\n        with:\n"
                  f"          filters: {step}\n")
        call = f"on: [push]\njobs:\n  ci:\n    uses: ./{self.CALLED}\n"
        if passed:
            call += f"    with:\n      filters: \"{value}\"\n"
        return {WF: call, self.CALLED: called}

    def test_filters_passed_to_a_reusable_workflow_are_replayed(self):
        for before, after in (
            (self.reusable(), self.reusable("src: srcc/**")),
            (self.reusable(passed=False), self.reusable(default="src: srcc/**", passed=False)),
        ):
            self.change(before, after)
            report = self.report("--history", "HEAD")
            [row] = [r for w in report["workflows"] for r in w.get("filters", ())]
            self.assertEqual((row["before"], row["after"]), (1, 0))
            self.assertEqual((row["job"], row["action"]), ("ci/detect", "./" + self.CALLED))
            self.assertEqual(report["errors"], [])
            code, out, _ = self.run_cli("--fail-on-skip")
            self.assertEqual(code, 1, out)
            self.assertIn("newly false: 1", out)
            self.git("checkout", "-q", ".")

    def test_reusable_workflows_nest_and_can_use_local_actions(self):
        def files(pattern):
            built = self.reusable("${{ inputs.paths }}")
            middle = ("on:\n  workflow_call:\n    inputs:\n      paths:\n        type: string\n"
                      "jobs:\n" + built[WF].split("jobs:\n")[1])
            built[self.CALLED] = built[self.CALLED].replace(
                "dorny/paths-filter@v4", "./a").replace("filters: ${{", "f: ${{")
            action = ("inputs:\n  f:\n    default: ''\nruns:\n  using: composite\n  steps:\n"
                      "    - uses: dorny/paths-filter@v4\n      with:\n        filters: ${{ inputs.f }}\n")
            top = ("on: [push]\njobs:\n  top:\n    uses: ./.github/workflows/middle.yml\n"
                   f"    with:\n      paths: '{pattern}'\n")
            return {WF: top, ".github/workflows/middle.yml": middle,
                    self.CALLED: built[self.CALLED], "a/action.yml": action}

        self.change(files("src: src/**"), files("src: srcc/**"))
        report = self.report()
        [row] = [r for w in report["workflows"] for r in w.get("filters", ())]
        self.assertEqual((row["job"], row["action"]), ("top/ci/detect", "./a"))
        self.assertGreater(row["before"], row["after"])
        report = self.report(WF, self.CALLED, ".github/workflows/middle.yml")
        self.assertEqual(len([r for w in report["workflows"] for r in w.get("filters", ())]), 1)

    def test_what_a_reusable_workflow_cannot_be_given_is_reported(self):
        for before, after in (
            (self.reusable(), self.reusable("src: ${{ vars.DIR }}")),
            (self.reusable(step="${{ inputs['filters'] }}"),
             self.reusable("src: srcc/**", step="${{ inputs['filters'] }}")),
            (self.reusable(step="${{ env.F }}"),
             self.reusable("src: srcc/**", step="${{ env.F }}")),
        ):
            self.change(before, after)
            code, out, _ = self.run_cli()
            self.assertEqual(code, 2, out)
            self.assertIn("expressions cannot be replayed", out)
            self.git("checkout", "-q", ".")
        os.remove(os.path.join(self.repo, self.CALLED))
        self.write(WF, self.reusable()[WF])
        code, out, _ = self.run_cli()
        self.assertEqual(code, 2, out)
        self.assertIn("called workflow is not in the repository", out)

    def test_a_reusable_workflow_named_alone_is_still_checked(self):
        self.install(self.reusable()[WF], {self.CALLED: self.reusable()[self.CALLED]})
        notes = " ".join(self.report(self.CALLED)["notes"])
        self.assertIn("unchanged and not replayed", notes)

    def test_moving_a_local_action_keeps_its_filters(self):
        action = ("runs:\n  using: composite\n  steps:\n    - uses: dorny/paths-filter@v4\n"
                  "      with:\n        filters: 'src: src/**'\n")
        call = "on: [push]\njobs:\n  c:\n    steps:\n      - uses: ./a\n"
        self.install(call, {"a/action.yml": action})
        self.write("b/action.yml", action)
        os.remove(os.path.join(self.repo, "a/action.yml"))
        self.write(WF, call.replace("./a", "./b"))
        code, out, _ = self.run_cli("--history", "HEAD~1", "--fail-on-skip")
        self.assertEqual(code, 0, out)
        self.assertNotIn("newly false", out)

    def test_a_local_action_that_cannot_be_opened_is_reported(self):
        call = "on: [push]\njobs:\n  c:\n    steps:\n      - uses: ./tools/gone\n"
        self.write(WF, call)
        code, out, _ = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn("jobs.c uses ./tools/gone (new): no action.yml or action.yaml", out)
        self.install(call)
        report = self.report(WF)
        self.assertEqual(report["errors"], [])
        self.assertTrue(any("uses ./tools/gone is unchanged" in n for n in report["notes"]))
        loop = "runs:\n  using: composite\n  steps:\n    - uses: ./tools/gone\n"
        self.write("tools/gone/action.yml", loop)
        code, out, _ = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn("nest in a loop", out)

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
