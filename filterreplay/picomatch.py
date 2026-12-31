"""The part of picomatch that dorny/paths-filter patterns use, with dot: true.

tests/test_picomatch.py compares this with the real library. Syntax outside
the part compared there is rejected, never guessed.
"""

import re

from .globs import PatternError

_CLASS = re.compile(r"(?:[a-z]-[a-z]|[A-Z]-[A-Z]|[0-9]-[0-9]|[A-Za-z0-9_])+\Z")
_BRACE = re.compile(r"\{([^{}]*)\}")


def _expand(pattern):
    """'a/{b,c}' -> ['a/b', 'a/c']."""
    if re.search(r"[\]}]\+", pattern):
        raise PatternError("'+' after ']' or '}' repeats it; that is not supported")
    if re.search(r"\{[^}]*\{", pattern):
        raise PatternError("nested braces are not supported")
    match = _BRACE.search(pattern)
    if not match:
        if "{" in pattern or "}" in pattern:
            raise PatternError("unmatched brace")
        return [pattern]
    choices = match.group(1).split(",")
    if len(choices) < 2 or not all(choices) or ".." in match.group(1):
        raise PatternError("braces need two or more alternatives, as in {a,b}")
    if "/" in match.group(1) or "*" in match.group(1):
        raise PatternError("'/' and '*' are not supported inside braces; write separate patterns")
    out = []
    for choice in choices:
        out += _expand(pattern[:match.start()] + choice + pattern[match.end():])
        if len(out) > 256:
            raise PatternError("braces expand to too many patterns")
    return out


def _segment(text):
    out = []
    i = 0
    while i < len(text):
        char = text[i]
        if char == "*":
            if text.startswith("**", i):
                raise PatternError("'**' must be a whole path segment")
            out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
        elif char == "[":
            end = text.find("]", i + 1)
            body = text[i + 1:end]
            if end < 0 or not _CLASS.match(body):
                raise PatternError("only letters, digits, '_' and ranges go in [ ]")
            out.append(f"[{body}]")
            i = end
        elif char in "()|\\\"'`]!":
            raise PatternError(f"{char!r} is not supported here")
        else:
            out.append(re.escape(char))
        i += 1
    return "".join(out)


def _translate(pattern):
    # '++' is literal once there is a '/' (c++/**); without one picomatch can
    # read it as a repeat (notepad++.xml also matches notepad+.xml)
    if "$$" in pattern or ("++" in pattern and "/" not in pattern):
        raise PatternError("picomatch reads this '$$' or '++' as regex syntax; not supported")
    parts = pattern.split("/")
    if "." in parts or ".." in parts:
        raise PatternError("'.' and '..' segments are not supported")
    if "" in parts:
        raise PatternError("empty path segment (a leading, trailing or double '/')")
    # runs of '**' say the same as one
    parts = [p for i, p in enumerate(parts) if not (p == "**" and i and parts[i - 1] == "**")]
    if parts == ["**"]:
        return ".+"
    out = ""
    for i, part in enumerate(parts):
        first, last = i == 0, i == len(parts) - 1
        if part == "**":
            if first:
                out += "(?:[^/]+/)*"  # any leading folders, or none
            elif last:
                # 'a/**' also matches 'a', but '*/**' and 'a*/**' do not
                out += "/.+" if parts[i - 1].endswith("*") else "(?:/.*)?"
            else:
                out += "/(?:[^/]+/)*"
            continue
        if not first and parts[i - 1] != "**":
            out += "/"
        segment = _segment(part)
        if segment and part.strip("*") == "":
            segment = "[^/]+"
        out += segment
    return out


class Glob:
    """One pattern. matches() ignores a leading '!'; accepts() applies it."""

    def __init__(self, text):
        self.text = text
        self.negated = text.startswith("!")
        body = text[1:] if self.negated else text
        try:
            if re.search(r"[!?*+@]\(", text):
                raise PatternError("extglobs such as !(a) are not supported")
            if not body:
                raise PatternError("empty pattern")
            body = body.removeprefix("./")  # before braces: {a,.}/x is not x
            regex = "|".join(f"(?:{_translate(p)})" for p in _expand(body))
            # picomatch has a shortcut for these two, unless negated: 'a.' is left out
            if not self.negated and body in ("*.*", "**/*.*"):
                regex = ("(?:[^/]+/)*" if "/" in body else "") + r"[^/]*\.[^/]+"
            self.regex = re.compile(regex, re.DOTALL)
        except (PatternError, re.error) as error:
            raise PatternError(f"{text!r}: {error}") from None

    def matches(self, path):
        return self.regex.fullmatch(path) is not None

    def accepts(self, path):
        return self.matches(path) is not self.negated
