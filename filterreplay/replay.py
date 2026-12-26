"""Compare two versions of each workflow over the same commits."""

LARGE_DIFF = 3000  # GitHub only filters on this many changed files


def compare(old, new, commits):
    """old and new map event names to Triggers. Returns one row per event."""
    rows = []
    for event in sorted(set(old) | set(new)):
        before = after = 0
        skipped, added = [], []
        for commit in commits:
            was = event in old and old[event].runs(commit.files)
            now = event in new and new[event].runs(commit.files)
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
    """Patterns matching none of the given paths, often a typo."""
    dead = []
    for event, trigger in sorted(triggers.items()):
        for pattern in trigger.patterns:
            if not any(pattern.matches(p) for p in paths):
                dead.append({"event": event, "pattern": pattern.text})
    return dead
