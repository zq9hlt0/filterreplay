import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest

from filterreplay.cli import main

WF = ".github/workflows/ci.yml"


def workflow(body=""):
    return f"name: ci\non:\n  push:\n    branches: [main]\n{body}jobs: {{}}\n"


class CliTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo = directory.name
        self.git("init", "-q", "-b", "main")
        self.commit("add ci", {WF: workflow()})
        self.commit("code", {"src/app.py": "1"})
        self.commit("docs", {"docs/a.md": "1"})
        self.commit("config", {"setup.cfg": "1"})

    def git(self, *args):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        subprocess.run(["git", "-C", self.repo, *args], check=True, env=env,
                       capture_output=True)

    def write(self, path, text):
        full = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as handle:
            handle.write(text)

    def commit(self, message, files):
        for path, text in files.items():
            self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["-C", self.repo, *args])
        return code, out.getvalue(), err.getvalue()

    def report(self, *args):
        code, out, err = self.run_cli(*args, "--json")
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def subjects(self, row, key="newly_skipped"):
        return [c["subject"] for c in row[key]]

    def test_adding_paths_lists_what_would_be_skipped(self):
        self.write(WF, workflow("    paths: ['src/**', 'tets/**']\n"))
        report = self.report()
        [item] = report["workflows"]
        [row] = item["events"]
        self.assertEqual((report["commits"], row["before"], row["after"]), (4, 4, 1))
        self.assertEqual(self.subjects(row), ["config", "docs", "add ci"])
        self.assertEqual(item["dead_patterns"], [{"event": "push", "pattern": "tets/**"}])
        self.assertEqual(self.run_cli("--fail-on-skip")[0], 1)
        self.assertIn("newly skipped: 3", self.run_cli()[1])

    def test_skip_instructions_count_for_push_and_pull_request_only(self):
        self.commit("release [skip ci]", {"setup.cfg": "2"})
        self.git("commit", "-q", "--allow-empty", "--cleanup=verbatim",
                 "-m", "empty\n\n\nReviewed-by: t\nskip-checks: true\n")
        self.write("tool.py", "1")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "body only", "-m", "details [no ci]")
        triggers = "".join(f"  {e}:\n    paths: ['src/**']\n"
                           for e in ("push", "pull_request", "pull_request_target"))
        self.write(WF, "on:\n" + triggers)
        self.commit("trigger", {})
        self.write(WF, "on: [push, pull_request, pull_request_target]\n")
        report = self.report()
        rows = {r["event"]: r for r in report["workflows"][0]["events"]}
        for event in ("push", "pull_request"):
            self.assertEqual(self.subjects(rows[event], "newly_run"),
                             ["trigger", "config", "docs", "add ci"], event)
            self.assertEqual(rows[event]["after"], 5, event)
        self.assertEqual(rows["pull_request_target"]["after"], 8)
        self.assertIn("body only", self.subjects(rows["pull_request_target"], "newly_run"))
        self.assertIn("3 commit(s) ask GitHub to skip CI", " ".join(report["notes"]))
        self.assertEqual([c["subject"] for c in report["skipped_by_message"]],
                         ["body only", "empty", "release [skip ci]"])
        newest = report["skipped_by_message"][0]["sha"][:10]
        text = self.run_cli()[1]
        self.assertIn(f"skip CI by message: 3\n  {newest} body only\n", text)
        text = self.run_cli("--show", "1")[1]
        self.assertIn(f"  {newest} body only\n  ... 2 more (--show, or --json)", text)
        self.write(WF, "on:\n  pull_request_target:\n    paths: ['src/**']\n")
        self.commit("target only", {})
        self.write(WF, "on: [pull_request_target]\n")
        self.assertEqual(self.report()["skipped_by_message"], [])
        self.assertNotIn("skip CI by message", self.run_cli()[1])

    def test_paths_ignore_and_removing_it(self):
        self.write(WF, workflow("    paths-ignore: ['docs/**']\n"))
        [row] = self.report()["workflows"][0]["events"]
        self.assertEqual(self.subjects(row), ["docs"])
        self.commit("filter", {})
        self.write(WF, workflow())
        [row] = self.report()["workflows"][0]["events"]
        self.assertEqual(self.subjects(row, "newly_run"), ["docs"])
        self.assertEqual(row["newly_skipped"], [])

    def test_later_pattern_wins(self):
        self.write(WF, workflow("    paths: ['**', '!docs/**', 'docs/a.md']\n"))
        self.assertEqual(self.report()["workflows"][0]["events"][0]["newly_skipped"], [])
        self.write(WF, workflow("    paths: ['docs/a.md', '**', '!docs/**']\n"))
        [row] = self.report()["workflows"][0]["events"]
        self.assertEqual(self.subjects(row), ["docs"])

    def test_two_refs_and_new_and_deleted_workflows(self):
        self.commit("narrow", {WF: workflow("    paths: ['src/**']\n"),
                               ".github/workflows/new.yaml": "on: [pull_request]\n"})
        report = self.report("--old", "HEAD~1", "--new", "HEAD")
        rows = {w["file"]: w["events"][0] for w in report["workflows"]}
        self.assertEqual((rows[WF]["before"], rows[WF]["after"]), (4, 1))
        self.assertEqual(rows[".github/workflows/new.yaml"]["after"], 4)
        os.remove(os.path.join(self.repo, WF))
        [item] = self.report()["workflows"]
        self.assertEqual(item["events"][0]["after"], 0)

    def renamed_to_test_yml(self):
        body = "    paths: ['src/**']\n"
        os.rename(os.path.join(self.repo, WF), os.path.join(self.repo, ".github/workflows/test.yml"))
        self.write(".github/workflows/test.yml", workflow(body))

    def check_rename(self, *args):
        [item] = self.report(*args)["workflows"]
        self.assertEqual((item["file"], item["renamed_from"]), (".github/workflows/test.yml", WF))
        [row] = item["events"]
        self.assertEqual((row["before"], row["after"], row["newly_run"]), (4, 1, []))
        self.assertEqual(self.subjects(row), ["config", "docs", "add ci"])

    def test_renamed_workflow_is_compared_with_its_old_self(self):
        self.renamed_to_test_yml()
        self.check_rename()  # not staged
        for name in (WF, ".github/workflows/test.yml"):
            self.check_rename(name)
        self.assertIn(f"test.yml (renamed from {WF})", self.run_cli()[1])
        status = subprocess.run(["git", "-C", self.repo, "status", "--porcelain"],
                                capture_output=True, text=True, check=True).stdout
        self.assertEqual(sorted(status.split()[::2]), ["??", "D"])  # index untouched
        self.git("add", "-A")
        self.check_rename()
        self.git("commit", "-q", "-m", "rename")
        self.check_rename("--old", "HEAD~1", "--new", "HEAD", "--history", "HEAD~1")

    def test_rename_with_the_same_text_changes_no_runs(self):
        self.git("mv", WF, ".github/workflows/test.yml")
        [item] = self.report()["workflows"]
        [row] = item["events"]
        self.assertEqual((item["renamed_from"], row["before"], row["after"]), (WF, 4, 4))

    def test_unrelated_removal_and_addition_are_not_paired(self):
        os.remove(os.path.join(self.repo, WF))
        self.write(".github/workflows/other.yml",
                   "on:\n  pull_request:\n    types: [opened]\nenv: {A: b}\n")
        report = self.report()
        self.assertEqual([w.get("renamed_from") for w in report["workflows"]], [None, None])
        self.assertTrue(any("git sees no rename" in n for n in report["notes"]))

    def test_merge_is_diffed_against_first_parent(self):
        self.git("checkout", "-q", "-b", "side")
        self.commit("side docs", {"docs/b.md": "1"})
        self.commit("side code", {"src/b.py": "1"})
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "merge side", "side")
        self.write(WF, workflow("    paths: ['src/**']\n"))
        report = self.report("-n", "1")
        self.assertEqual(report["workflows"][0]["events"][0]["after"], 1)

    def test_unchanged_and_errors(self):
        self.assertIn("no workflow files differ", self.run_cli()[1])
        self.assertEqual(self.report(WF)["workflows"][0]["events"][0]["after"], 4)
        for body, expect in (
            ("    paths: [a]\n    paths-ignore: [b]\n", "both"),
            ("    paths: ['!a']\n", "without '!'"),
            ("    paths: a\n", "list"),
            ("    paths: []\n", "list"),
            ("    paths: ['?']\n", "no character before"),
            ("    paths: [a]\n    paths: [b]\n", "twice"),
        ):
            self.write(WF, workflow(body))
            code, out, err = self.run_cli()
            self.assertEqual((code, out), (2, ""), body)
            self.assertIn(expect, err)
        self.assertEqual(self.run_cli("nope.yml")[0], 2)
        self.assertEqual(self.run_cli("--old", "nope")[0], 2)
        self.assertEqual(self.run_cli("-n", "0")[0], 2)

    def test_tag_only_push_and_odd_names(self):
        self.commit("bad \x1b[31m subject", {"sp ace/é\n.txt": "1"})
        self.write(WF, "on:\n  push:\n    tags: ['v*']\n  workflow_dispatch:\n")
        code, out, err = self.run_cli()
        self.assertEqual(code, 0, err)
        self.assertIn("only runs for tags", out)
        self.assertNotIn("\x1b", out)
        self.assertIn("é\\x0a.txt", out)

    def test_null_event_config_is_the_same_as_none(self):
        for spelling in ("~", "null", "Null", "NULL", ""):
            self.write(WF, f"on:\n  push:\n    paths: [src/**]\n  pull_request: {spelling}\njobs: {{}}\n")
            code, out, err = self.run_cli()
            self.assertEqual(code, 0, err)
            self.assertIn("pull_request: ran 0 -> ", out, spelling)

    def test_directory_pattern_gets_a_suggestion(self):
        self.write(WF, workflow("    paths: [src, 'docs/', '!docs', nope, 'sr*/x', setup.cfg]\n"))
        rows = self.report()["workflows"][0]["dead_patterns"]
        self.assertEqual([(r["pattern"], r.get("suggestion")) for r in rows],
                         [("src", "src/**"), ("docs/", "docs/**"), ("!docs", "!docs/**"),
                          ("nope", None), ("sr*/x", None)])
        out = self.run_cli()[1]
        self.assertIn("'src' (that is a directory; 'src/**' covers its files)", out)

    def filtered(self, body, *args):
        self.write(WF, f"on:\n  push:\n{body}  pull_request:\njobs: {{}}\n")
        report = self.report(*args)
        rows = {r["event"]: r["after"] for r in report["workflows"][0]["events"]}
        return rows["push"], report

    def test_branch_filters_decide_whether_anything_runs(self):
        for body, branch, runs in [
            ("    branches: [main]\n", "main", 4),
            ("    branches: [main]\n", "dev", 0),
            ("    branches: main\n", "main", 4),
            ("    branches: ['releases/**', '!releases/**-alpha']\n", "releases/10", 4),
            ("    branches: ['releases/**', '!releases/**-alpha']\n", "releases/b/3-alpha", 0),
            ("    branches: ['releases/*']\n", "releases/a/b", 0),
            ("    branches-ignore: [canary]\n", "canary", 0),
            ("    branches-ignore: [canary]\n", "main", 4),
            ("    branches: [main]\n    paths: [src/**]\n", "main", 1),
        ]:
            self.assertEqual(self.filtered(body, "--branch", branch)[0], runs, (body, branch))

    def test_narrowing_branches_lists_skipped_runs(self):
        self.write(WF, "on:\n  push:\n    branches: [develop]\njobs: {}\n")
        row = self.report()["workflows"][0]["events"][0]
        self.assertEqual((row["before"], row["after"], len(row["newly_skipped"])), (4, 0, 4))

    def test_default_branch_is_used_from_a_feature_branch(self):
        self.git("checkout", "-q", "-b", "feature/x")
        runs, report = self.filtered("    branches: [main]\n")
        self.assertEqual((runs, report["branch"]), (4, "main"))
        self.git("update-ref", "refs/remotes/origin/trunk", "HEAD")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
        self.assertEqual(self.filtered("    branches: [main]\n")[1]["branch"], "trunk")
        for history, branch in (("feature/x", "feature/x"), ("origin/trunk", "trunk"), ("HEAD", "trunk")):
            self.assertEqual(self.filtered("    branches: [main]\n", "--history", history)[1]["branch"], branch)

    def test_unknown_branch_leaves_filters_out_and_says_so(self):
        self.git("branch", "-m", "main", "work")
        runs, report = self.filtered("    branches: [main]\n")
        self.assertEqual((runs, report["branch"]), (4, None))
        self.assertIn("pass --branch", " ".join(report["notes"]))

    def test_never_running_on_the_branch_is_noted(self):
        self.write(WF, "on:\n  push:\n    branches: [release]\n    paths: [src/**]\njobs: {}\n")
        self.git("commit", "-qam", "release only")
        notes = " ".join(self.report(WF)["notes"])
        self.assertIn("never runs on 'main'", notes)

    def test_bad_branch_filters_are_errors(self):
        for body in ("    branches: ['!x']\n", "    branches-ignore: ['!x']\n",
                     "    branches: [a]\n    branches-ignore: [b]\n"):
            self.write(WF, f"on:\n  push:\n{body}jobs: {{}}\n")
            self.assertEqual(self.run_cli()[0], 2, body)

    def test_empty_branch_filter_is_noted_not_fatal(self):
        for key in ("branches", "branches-ignore"):
            for value in ("~", "null", "", "[]"):
                runs, report = self.filtered(f"    {key}: {value}\n", "--branch", "dev")
                self.assertEqual(runs, 4, (key, value))
                self.assertIn(f"{key} is empty", " ".join(report["notes"]))

    def test_branch_option_drops_a_remote_prefix(self):
        self.git("remote", "add", "up", "https://example.invalid/r.git")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        for given in ("origin/main", "refs/remotes/origin/main", "up/main", "refs/heads/main", "main"):
            runs, report = self.filtered("    branches: [main]\n", "--branch", given)
            self.assertEqual((runs, report["branch"]), (4, "main"), given)
        self.git("branch", "up/x")
        for given in ("up/x", "releases/10"):
            self.assertEqual(self.filtered("    branches: [main]\n", "--branch", given)[1]["branch"], given)

    def test_shallow_clone_drops_the_cut_commit(self):
        with tempfile.TemporaryDirectory() as clone:
            subprocess.run(["git", "clone", "-q", "--depth", "2", f"file://{self.repo}", clone],
                           check=True, capture_output=True)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main(["-C", clone, WF, "--json"])
            report = json.loads(out.getvalue())
        self.assertEqual(report["commits"], 1)
        self.assertIn("shallow", " ".join(report["notes"]))


if __name__ == "__main__":
    unittest.main()
