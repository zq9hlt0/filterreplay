"""The few read-only git calls the replay needs."""

import subprocess
from typing import NamedTuple

from .skip import asks_to_skip


class GitError(RuntimeError):
    pass


class Commit(NamedTuple):
    sha: str
    subject: str
    files: tuple
    skip: bool = False  # the message asks GitHub not to run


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


def _branch_of(repo, rev):
    """The branch name a revision is, or None for a commit, tag or HEAD~2."""
    full = (run(repo, "rev-parse", "--symbolic-full-name", "--end-of-options", rev,
                check=False) or "").split()
    for name in full:
        if name.startswith("refs/heads/"):
            return name[len("refs/heads/"):]
        if name.startswith("refs/remotes/") and not name.endswith("/HEAD"):
            return name.split("/", 3)[3]
    return None


def branch_name(repo, text):
    """A --branch value as GitHub names the branch: no refs/ or remote prefix."""
    for prefix in ("refs/heads/", "refs/remotes/"):
        if text.startswith(prefix):
            text = text[len(prefix):]
            if prefix == "refs/heads/":
                return text
    if run(repo, "rev-parse", "-q", "--verify", f"refs/heads/{text}", check=False):
        return text  # a local branch that merely looks like remote/branch
    for remote in sorted(run(repo, "remote").split(), key=len, reverse=True):
        if text.startswith(remote + "/"):
            return text[len(remote) + 1:]
    if run(repo, "rev-parse", "-q", "--verify", f"refs/remotes/{text}", check=False):
        return text.split("/", 1)[1]
    return text


def target_branch(repo, history=None):
    """The branch the replayed commits are taken to be on, or None if unclear.

    A branch named as the history wins. Otherwise it is the remote's default
    branch, not the checked out one: filters are usually edited on a feature
    branch and matter on the branch it merges into.
    """
    if history and history != "HEAD":
        name = _branch_of(repo, history)
        if name:
            return name
    head = run(repo, "symbolic-ref", "-q", "refs/remotes/origin/HEAD", check=False)
    if head:
        return head.strip().split("/", 3)[3]
    local = [name for name in ("main", "master")
             if run(repo, "rev-parse", "-q", "--verify", f"refs/heads/{name}", check=False)]
    return local[0] if len(local) == 1 else None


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
        subject, message = run(repo, "log", "-1", "--format=%s%x00%B", commit).split("\0", 1)
        commits.append(Commit(commit, subject, tuple(p for p in out.split("\0") if p),
                              asks_to_skip(message)))
    return commits, cut
