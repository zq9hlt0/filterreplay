"""The few read-only git calls the replay needs."""

import subprocess
from typing import NamedTuple


class GitError(RuntimeError):
    pass


class Commit(NamedTuple):
    sha: str
    subject: str
    files: tuple


def run(repo, *args, check=True):
    try:
        result = subprocess.run(["git", "-C", repo, *args], capture_output=True)
    except OSError as error:
        raise GitError(f"cannot run git: {error}") from None
    if result.returncode:
        if not check:
            return None
        raise GitError(result.stderr.decode(errors="replace").strip() or "git failed")
    return result.stdout.decode(errors="surrogateescape")


def root(repo):
    return run(repo, "rev-parse", "--show-toplevel").rstrip("\n")


def resolve(repo, rev):
    return run(repo, "rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}").strip()


def files_at(repo, sha, directory):
    out = run(repo, "ls-tree", "-r", "-z", "--full-tree", "--name-only", sha, "--", directory)
    return [p for p in out.split("\0") if p]


def read_at(repo, sha, path):
    """File contents at a commit, or None if it is not there."""
    return run(repo, "show", f"{sha}:{path}", check=False)


def history(repo, rev, limit):
    """First-parent commits, newest first, each with what it changed against that parent."""
    sha = resolve(repo, rev)
    lines = run(repo, "rev-list", "--first-parent", "--parents", f"--max-count={limit}",
                sha).splitlines()
    shallow = run(repo, "rev-parse", "--is-shallow-repository").strip() == "true"
    commits, cut = [], False
    for line in lines:
        commit, *parents = line.split()
        if not parents and shallow:
            cut = True  # its real parent is not here, so its diff would be every file
            break
        pair = [parents[0], commit] if parents else ["--root", commit]
        out = run(repo, "diff-tree", "-r", "-z", "--no-commit-id", "--name-only",
                  "--no-renames", *pair)
        subject = run(repo, "log", "-1", "--format=%s", commit).rstrip("\n")
        commits.append(Commit(commit, subject, tuple(p for p in out.split("\0") if p)))
    return commits, cut
