# Changelog

## Unreleased

- Follow local reusable workflows and fill their inputs from the caller. A changed filter passed to one was not reported at all.
- Read `dorny/paths-filter` steps inside local composite actions, which were skipped without a word, filling in action inputs from literal `with:` values and defaults.

## 0.2.0

- Replay `dorny/paths-filter` step outputs on past commits, including inline filters and changes to a separate filter file. Report filters that turn false or true; `--fail-on-skip` also catches newly false outputs. Unsupported patterns are reported as not replayed.
- Compare a renamed workflow with its old path when Git detects the rename, including moves in the working tree.
- Apply `branches` and `branches-ignore`. Count skip-CI commit messages for `push` and `pull_request`, and handle ordered `!` rules in `paths-ignore`.
- Suggest a recursive pattern when a path pattern names a directory rather than its files.

## 0.1.0

Initial replay for GitHub Actions workflow path filters.
