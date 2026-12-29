"""Compare two versions of each workflow over the same commits."""

LARGE_DIFF = 3000  # GitHub only filters on this many changed files


def compare(old, new, commits, branch=None):
    """old and new map event names to Triggers. Returns one row per event.

    Every commit is treated as a push to, or a pull request against, branch.
    One whose message asks to skip runs neither push nor pull_request.
    """
    rows = []
    for event in sorted(set(old) | set(new)):
        before = after = 0
        skipped, added = [], []
        had = event in old and old[event].allows(branch)
        has = event in new and new[event].allows(branch)
        for commit in commits:
            if commit.skip and event != "pull_request_target":
                continue
            was = had and old[event].runs(commit.files)
            now = has and new[event].runs(commit.files)
            before += was
            after += now
            if was and not now:
                skipped.append(commit)
            elif now and not was:
                added.append(commit)
        rows.append({"event": event, "before": before, "after": after,
                     "newly_skipped": skipped, "newly_run": added})
    return rows


def dead_patterns(triggers, paths):
    """Patterns matching none of the given paths, often a typo.

    A pattern naming a directory is the usual case: filters match whole file
    paths, so the row also carries the pattern that covers the files inside.
    """
    dead = []
    for event, trigger in sorted(triggers.items()):
        for pattern in trigger.patterns:
            if not any(pattern.matches(p) for p in paths):
                row = {"event": event, "pattern": pattern.text}
                name = pattern.text.removeprefix("!").rstrip("/")
                if (not any(c in name for c in "*?+[\\")
                        and any(p.startswith(name + "/") for p in paths)):
                    bang = "!" if pattern.negated else ""
                    row["suggestion"] = f"{bang}{name}/**"
                dead.append(row)
    return dead
