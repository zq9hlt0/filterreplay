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
- A workflow that git sees as renamed (`git diff -M`, unstaged moves included)
  is compared with its old self and listed once, as `renamed from`
  (`renamed_from` in `--json`). If it changed too much for git to pair the two,
  they are counted as one removed and one added, and a note says so.
- `paths`: runs if any changed file is included; the last matching pattern wins.
  `paths-ignore`: runs unless every changed file matches. A commit with no file
  changes does not run a filtered event.
- A `!` pattern in `paths-ignore` takes matching files back out of the ignored
  set, and again the last matching pattern wins. GitHub does not document this;
  it is what real `push` and
  same-repository `pull_request` runs did.
- Patterns follow GitHub's filter pattern cheat sheet. Anything it leaves
  undefined (such as `[!a]` or `!` inside `branches-ignore`) is an error, not a guess.
- `push`, `pull_request` and `pull_request_target` are replayed separately.
- A commit whose message asks to
  [skip CI](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/skip-workflow-runs)
  counts as not run for `push` and `pull_request`, before and after, so it never
  shows as newly skipped. That means `[skip ci]`, `[ci skip]`, `[no ci]`,
  `[skip actions]` or `[actions skip]` anywhere in the message, or a
  `skip-checks: true` trailer after two empty lines. `pull_request_target`
  ignores these, as GitHub documents. These commits are listed under
  `skip CI by message` (`skipped_by_message` in `--json`).

## dorny/paths-filter steps

A job can also be switched off by a
[dorny/paths-filter](https://github.com/dorny/paths-filter) step, whose filters
decide what later `if:` conditions see. Those filters are replayed too, one by
one, and listed as `newly false` or `newly true`:

```
  filter src (job changes): true 41 -> 29
    newly false: 12
```

- Inline `filters:` and a filter file in the repository are read, each side at
  its own ref, so editing only the filter file shows up.
- Change types (`added`, `modified`, `deleted`), YAML anchors and the
  `some`, `every` and `some-with-excludes` quantifiers follow the action's v4.
- Patterns are picomatch's, with `dot: true`. Only `*`, `?`, `**`, simple `[a-z]`
  classes, `{a,b}` and a leading `!` are read; those were compared with the
  library. Anything else (extglobs such as
  `!(a)`, for one) is an error: the filter is listed under `not replayed`
  (`errors` in `--json`) and the exit code is 2. A filter you did not change does
  not fail the run.
- It reports each filter's value, not which jobs or steps use it.
- The `on:` filters of the same workflow, including `branches`, are replayed
  separately and not combined with these.
- The action compares a pull request as a whole, or a push against its `base`
  input, which defaults differently by branch. Here it is commit by commit.
- `working-directory` is read as a folder of this repository.
- Steps inside local composite actions (`uses: ./path`, nested ones too) are
  read from `action.yml` or `action.yaml`, each side at its own ref. A local
  action that is not in the repository is reported.
- `${{ inputs.name }}` in those steps is filled in with the caller's `with:`
  value, or the input's default, each side at its own ref. A value that comes
  from any other expression (`${{ env.X }}`, `matrix`, `inputs.a || 'b'`) is
  not replayed. Inputs of a workflow replayed on its own
  (`workflow_dispatch`, `workflow_call`) are not filled in. A step that reaches an input another
  way, such as `inputs['x']` or through `env:`, is not replayed; if what the
  caller passes changes, that is reported as an error.
- Local reusable workflows (`jobs.<id>.uses: ./.github/workflows/x.yml`, nested
  ones too) are followed the same way: `inputs` are filled from the job's
  `with:` or the `workflow_call` default, and rows are listed under the caller
  as `job <caller>/<called>`. A workflow that only has `workflow_call` is not
  replayed a second time on its own when a caller is replayed.
- Composite actions and reusable workflows from other repositories are not
  opened, so a change to what is passed to them is not seen.

## Where it can be wrong

- GitHub diffs a whole push, or a whole pull request. Several commits pushed
  together run at most once, and a pull request is judged on all its changes,
  not commit by commit.
- `types` and job-level `if:` are not evaluated.
- For a pull request GitHub reads the message of its head commit. The replay
  only has the commit that landed, whose message can differ after a squash or
  merge. A squash body that quotes `[skip ci]` from an earlier WIP commit is
  counted as skipped although GitHub may have run it. If a listed commit looks
  like ordinary work, check whether GitHub ran it.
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
- The five markers and both trailer spellings stopped real `push` runs. One
  marker and one trailer were also checked on a same-repository pull request.
  A trailer block with other trailers above `skip-checks` follows the
  documentation and was not tried.
- It tells you what would not run. Whether that is safe is your call.

## Tests

```
pip install -e . && python -m unittest
```

MIT license.
