"""Commit messages that stop GitHub from running push and pull_request workflows."""

import re

MARKERS = ("[skip ci]", "[ci skip]", "[no ci]", "[skip actions]", "[actions skip]")
_TRAILER = re.compile(r"[A-Za-z0-9-]+:")


def asks_to_skip(message):
    """True if the message has a skip marker or ends in a skip-checks trailer.

    Markers count anywhere and are case sensitive. The trailer must be the last
    line, in a block of trailers that follows two empty lines.
    """
    if any(marker in message for marker in MARKERS):
        return True
    lines = message.rstrip("\n").split("\n")
    if lines[-1] not in ("skip-checks: true", "skip-checks:true"):
        return False
    start = len(lines) - 1
    while start and _TRAILER.match(lines[start - 1]):
        start -= 1
    return start >= 2 and lines[start - 2:start] == ["", ""]
