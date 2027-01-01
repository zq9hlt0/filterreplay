import argparse
import json
import os
import sys

from . import __version__, git, pathsfilter
from .replay import LARGE_DIFF, compare, dead_patterns
from .workflow import WorkflowError, parse

WORKFLOWS = ".github/workflows"


def parser():
    p = argparse.ArgumentParser(
        prog="filterreplay",
        description="Replay a change to GitHub Actions paths filters over past commits.",
    )
    p.add_argument("workflows", nargs="*",
                   help="workflow files, relative to the repository root (default: all that changed)")
    p.add_argument("-C", dest="repo", default=".", help="repository (default: .)")
    p.add_argument("--old", default="HEAD", help="ref with the current filters (default HEAD)")
    p.add_argument("--new", help="ref with the proposed filters (default: the working tree)")
    p.add_argument("--history", default=None, metavar="REV",
                   help="replay the commits ending here (default: --old)")
    p.add_argument("--branch", help="branch the commits are replayed on, for 'branches' filters "
                   "(default: the --history branch, else the remote's default branch)")
    p.add_argument("-n", "--commits", type=int, default=200, help="how many (default 200)")
    p.add_argument("--show", type=int, default=10, help="commits listed per group (default 10)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--fail-on-skip", action="store_true",
                   help="exit 1 if any run would be newly skipped")
    p.add_argument("--version", action="version", version=__version__)
    return p


def working_file(repo, path):
    full = os.path.join(repo, path)
    try:
        with open(full, encoding="utf-8-sig", errors="surrogateescape") as handle:
            return handle.read()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise WorkflowError(f"cannot read {path}: {error}") from None


def is_workflow(path):
    return os.path.dirname(path) == WORKFLOWS and path.endswith((".yml", ".yaml"))


def build(args):
    if args.commits < 1:
        raise WorkflowError("--commits must be at least 1")
    repo = git.root(args.repo)
    old_sha = git.resolve(repo, args.old)
    new_sha = git.resolve(repo, args.new) if args.new else None

    def read_new(path):
        return git.read_at(repo, new_sha, path) if new_sha else working_file(repo, path)

    def read_old(path):
        return git.read_at(repo, old_sha, path)

    names = args.workflows
    explicit = bool(names)
    if not explicit:
        found = set(git.files_at(repo, old_sha, WORKFLOWS))
        if new_sha:
            found |= set(git.files_at(repo, new_sha, WORKFLOWS))
        else:
            directory = os.path.join(repo, WORKFLOWS)
            if os.path.isdir(directory):
                found |= {f"{WORKFLOWS}/{n}" for n in os.listdir(directory)}
        names = sorted(p for p in found if is_workflow(p))

    renamed = {new: old for new, old in git.renames(repo, old_sha, new_sha, WORKFLOWS).items()
               if is_workflow(new) and is_workflow(old)}
    moved_to = {old: new for new, old in renamed.items()}

    pairs, removed, added = [], [], []
    # a renamed workflow is compared once, under its new name, with its old self
    for name in dict.fromkeys(moved_to.get(n, n) for n in names):
        origin = renamed.get(name, name)
        before, after = git.read_at(repo, old_sha, origin), read_new(name)
        if before is None and after is None:
            raise WorkflowError(f"{name}: not found (give the path from the repository root)")
        if before is not None:
            before = before.lstrip("\ufeff")
        if after is not None:
            after = after.lstrip("\ufeff")
        # a filter file can change while the workflow that names it does not
        old_steps = pathsfilter.steps(before, f"{origin} (old)", read_old)
        new_steps = pathsfilter.steps(after, f"{name} (new)", read_new)
        old_steps = pathsfilter.align(old_steps, new_steps)
        if (explicit or before != after or origin != name or old_steps.keys() != new_steps.keys()
                or not all(s.same(new_steps[k]) for k, s in old_steps.items())):
            pairs.append((name, before, after, old_steps, new_steps))
            if before is None:
                added.append(name)
            elif after is None:
                removed.append(name)

    report = {"commits": 0, "workflows": [], "skipped_by_message": [], "notes": [],
              "errors": []}
    # a workflow that only runs when called gets its inputs from the caller, so
    # its steps are replayed there and not a second time on their own
    called = {path for pair in pairs for s in pair[4].values() for path in s.through}
    for i, (name, before, after, old_steps, new_steps) in enumerate(pairs):
        if "./" + name in called and pathsfilter.only_called(after):
            pairs[i] = (name, before, after, {}, {})
            report["notes"].append(
                f"{name}: paths-filter steps are replayed through the workflows that call it")
    if not pairs:
        report["notes"].append("no workflow files differ; name one to replay it anyway")
        return report
    if removed and added:
        report["notes"].append(
            f"{', '.join(removed)} removed and {', '.join(added)} added; git sees no rename, "
            "so each is counted on its own")

    commits, cut = git.history(repo, args.history or old_sha, args.commits)
    report["commits"] = len(commits)
    if cut:
        report["notes"].append("shallow clone: history stops early; fetch more to widen it")
    if not commits:
        raise WorkflowError("no commits with a known parent to replay")
    large = sum(len(c.files) > LARGE_DIFF for c in commits)
    if large:
        report["notes"].append(
            f"{large} commit(s) change over {LARGE_DIFF} files; GitHub may decide those differently")

    head_files = git.run(repo, "ls-tree", "-r", "-z", "--full-tree", "--name-only",
                         new_sha or old_sha).split("\0")
    if not new_sha:
        head_files += git.run(repo, "ls-files", "-z", "--others", "--cached",
                              "--exclude-standard").split("\0")
    seen = {f for f in head_files if f}
    for commit in commits:
        seen.update(commit.files)

    branch = git.branch_name(repo, args.branch) if args.branch else \
        git.target_branch(repo, args.history)
    filtered = False

    for name, before, after, old_steps, new_steps in pairs:
        origin = renamed.get(name, name)
        old, old_notes = parse(before, f"{origin} (old)") if before is not None else ({}, [])
        new, new_notes = parse(after, f"{name} (new)") if after is not None else ({}, [])
        for note in old_notes + new_notes:
            plain = note.replace(f"{origin} (old)", name).replace(" (new)", "")
            if plain not in report["notes"]:
                report["notes"].append(plain)
        rows = compare(old, new, commits, branch)
        for event in sorted(set(old) | set(new)):
            triggers = [t[event] for t in (old, new) if event in t]
            if not any(t.branches for t in triggers):
                continue
            filtered = True
            if branch is not None and not any(t.allows(branch) for t in triggers):
                report["notes"].append(
                    f"{name}: on.{event} never runs on {branch!r}, before or after; see --branch")
        for row in rows:
            for key in ("newly_skipped", "newly_run"):
                row[key] = [{"sha": c.sha, "subject": c.subject, "files": list(c.files)}
                            for c in row[key]]
        report["workflows"].append({
            "file": name, "events": rows, "dead_patterns": dead_patterns(new, seen),
        })
        if old_steps or new_steps:
            # a message asking to skip CI stops the job too, except on pull_request_target
            replayed = [c for c in commits
                        if not c.skip or "pull_request_target" in set(old) | set(new)]
            old_filters, new_filters, errors, unread = pathsfilter.load(old_steps, new_steps)
            report["errors"] += [f"{name}: {error}" for error in errors]
            report["notes"] += [f"{name}: {note}" for note in unread]
            filter_rows = pathsfilter.compare(old_filters, new_filters, replayed)
            for row in filter_rows:
                for key in ("newly_skipped", "newly_run"):
                    row[key] = [{"sha": c.sha, "subject": c.subject, "files": list(c.files)}
                                for c in row[key]]
            dead, filter_notes = pathsfilter.checks(new_filters, seen)
            report["workflows"][-1].update(filters=filter_rows, dead_filter_patterns=dead)
            report["notes"] += [f"{name}: {note}" for note in filter_notes]
            stepped = any(not s.unopened for s in [*old_steps.values(), *new_steps.values()])
            if stepped and any(t.kind != "any" for t in [*old.values(), *new.values()]):
                report["notes"].append(
                    f"{name}: on: path filters and paths-filter steps are replayed separately")
        if origin != name:
            report["workflows"][-1]["renamed_from"] = origin
    if any(row["event"] != "pull_request_target"
           for w in report["workflows"] for row in w["events"]) \
            or any("filters" in w and not w["events"] for w in report["workflows"]):
        report["skipped_by_message"] = [{"sha": c.sha, "subject": c.subject}
                                        for c in commits if c.skip]
    if report["skipped_by_message"]:
        report["notes"].append(
            f"{len(report['skipped_by_message'])} commit(s) ask GitHub to skip CI in their "
            "message; counted as not run for push and pull_request, before and after")
    report["branch"] = branch
    if filtered:
        report["notes"].append(
            f"branch filters were applied as if every commit were on {branch!r} (--branch)"
            if branch is not None else
            "branch filters are not applied: the branch is unclear, pass --branch NAME")
    return report


def clean(text):
    """Keep control characters from commit text and file names off the terminal."""
    return "".join(c if c.isprintable() else f"\\x{ord(c) & 0xffff:02x}" for c in text)


def listed(row, labels, show):
    lines = []
    for key, label in zip(("newly_skipped", "newly_run"), labels):
        commits = row[key]
        if not commits:
            continue
        lines.append(f"    {label}: {len(commits)}")
        for c in commits[:show]:
            lines.append(f"      {c['sha'][:10]} {clean(c['subject'])[:70]}")
            names = ", ".join(clean(f) for f in c["files"][:4])
            more = len(c["files"]) - 4
            lines.append(f"        {names}" + (f" (+{more} more)" if more > 0 else ""))
        if len(commits) > show:
            lines.append(f"      ... {len(commits) - show} more (--show, or --json)")
    return lines


def place(row):
    where = f"job {clean(row['job'])}"
    return f"{where}, {clean(row['action'])}" if "action" in row else where


def suggestion(dead):
    if "suggestion" not in dead:
        return ""
    return f" (that is a directory; {clean(dead['suggestion'])!r} covers its files)"


def render(report, show):
    lines = [f"replayed {report['commits']} commits"] if report["commits"] else []
    for workflow in report["workflows"]:
        title = clean(workflow["file"])
        if "renamed_from" in workflow:
            title += f" (renamed from {clean(workflow['renamed_from'])})"
        lines += ["", title]
        if not workflow["events"] and not workflow.get("filters"):
            lines.append("  no push or pull_request trigger")
        for row in workflow["events"]:
            lines.append(f"  {row['event']}: ran {row['before']} -> {row['after']}")
            lines += listed(row, ("newly skipped", "newly run"), show)
        for row in workflow.get("filters", ()):
            lines.append(f"  filter {clean(row['filter'])} ({place(row)}): "
                         f"true {row['before']} -> {row['after']}")
            lines += listed(row, ("newly false", "newly true"), show)
        for dead in workflow["dead_patterns"]:
            lines.append(f"  matches nothing: {dead['event']} pattern "
                         f"{clean(dead['pattern'])!r}{suggestion(dead)}")
        for dead in workflow.get("dead_filter_patterns", ()):
            lines.append(f"  matches nothing: filter {clean(dead['filter'])} pattern "
                         f"{clean(dead['pattern'])!r}"
                         f"{' in ' + clean(dead['action']) if 'action' in dead else ''}"
                         f"{suggestion(dead)}")
    if report["errors"]:
        lines += ["", "not replayed:", *(f"  {clean(e)}" for e in report["errors"])]
    skipping = report["skipped_by_message"]
    if skipping:
        lines += ["", f"skip CI by message: {len(skipping)}"]
        for c in skipping[:show]:
            lines.append(f"  {c['sha'][:10]} {clean(c['subject'])[:70]}")
        if len(skipping) > show:
            lines.append(f"  ... {len(skipping) - show} more (--show, or --json)")
    if report["notes"]:
        lines.append("")
        lines += [f"note: {clean(n)}" for n in report["notes"]]
    return "\n".join(lines).lstrip("\n")


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        report = build(args)
    except (WorkflowError, git.GitError) as error:
        print(f"filterreplay: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(render(report, max(0, args.show)))
    skipped = any(row["newly_skipped"] for w in report["workflows"]
                  for row in [*w["events"], *w.get("filters", ())])
    if report["errors"]:
        return 2
    return 1 if args.fail_on_skip and skipped else 0
