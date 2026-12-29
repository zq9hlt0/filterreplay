# filterreplay

You are about to add or edit `paths:` or `paths-ignore:` in a GitHub Actions
workflow. Which of your last 200 commits would no longer have run it?

A wrong pattern does not fail. The workflow just stops running. filterreplay
takes the filters you have now and the ones you propose, applies both to each
past commit, and lists the difference.

```
$ filterreplay
replayed 4 commits

.github/workflows/ci.yml
  push: ran 4 -> 1
    newly skipped: 3
      1f2e3d4c5b config
        setup.cfg
      ...
  matches nothing: push pattern 'tets/**'
```

`matches nothing` lists new patterns that match no file in the tree or in the
replayed commits, which is often a typo. When such a pattern is a directory
name (`src` or `src/`), it also shows the pattern that covers its files
(`src/**`).

## Use

Python 3.10 or newer, PyYAML and git. It reads your local clone and sends nothing
anywhere.

```
pip install .
filterreplay                          # edited workflows in the working tree, against HEAD
filterreplay .github/workflows/ci.yml # one workflow, changed or not
filterreplay --old main --new my-branch -n 500
filterreplay --fail-on-skip           # exit 1 if any run would be newly skipped
```

`--history REV` replays commits ending somewhere else (default: the `--old` ref).
`--show N` sets how many commits are listed; `--json` has all of them. Exit code
2 means it could not do the replay.

## How it decides

- Each first-parent commit counts as one change, diffed against its first parent.
  With squash or merge-commit merging that is about one pull request or one push.
- `paths`: runs if any changed file is included; the last matching pattern wins.
  `paths-ignore`: runs unless every changed file matches. A commit with no file
  changes does not run a filtered event.
- Patterns follow GitHub's filter pattern cheat sheet. Anything it leaves
  undefined (such as `[!a]` or `!` inside `paths-ignore`) is an error, not a guess.
- `push`, `pull_request` and `pull_request_target` are replayed separately.

## Where it can be wrong

- GitHub diffs a whole push, or a whole pull request. Several commits pushed
  together run at most once, and a pull request is judged on all its changes,
  not commit by commit.
- `types`, `[skip ci]`, job-level `if:` and reusable workflows are not
  evaluated.
- `branches` and `branches-ignore` are judged against one branch for every
  commit: `--branch NAME`, else the branch given to `--history`, else the
  remote's default branch (or a lone local `main` or `master`). It is the branch
  pushed to, or the base of the pull request. If none can be told, the filters
  are left out and the output says so.
- A rename counts as both the old and the new path. GitHub does not document
  which it uses.
- GitHub only filters on the first 3,000 changed files; such commits are flagged.
- GitHub runs the workflow anyway if a push has more than 1,000 commits or
  generating the diff times out. The replay does not model either.
- GitHub does not evaluate path filters for tag pushes; only branch changes are
  replayed here.
- `!`, `?`, `+`, `[]`, `branches` and `branches-ignore` agreed with real `push`
  and `pull_request` runs in `tests/test_real_runs.py`. Pull requests from
  forks and `pull_request_target` were not tried.
- It tells you what would not run. Whether that is safe is your call.

## Tests

```
pip install -e . && python -m unittest
```

MIT license.
