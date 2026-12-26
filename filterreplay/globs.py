"""GitHub Actions filter patterns, as in the workflow syntax "cheat sheet".

Anything the documentation does not define is rejected, never guessed.
"""

import re


class PatternError(ValueError):
    pass


_CLASS = re.compile(r"(?:[a-z]-[a-z]|[A-Z]-[A-Z]|[0-9]-[0-9]|[A-Za-z0-9])+\Z")


def translate(pattern):
    """Regex source for one pattern without its leading '!'."""
    if not pattern:
        raise PatternError("empty pattern")
    out = []
    repeatable = False  # may '?' or '+' follow?
    i = 0
    while i < len(pattern):
        char = pattern[i]
        if pattern.startswith("**", i):
            segment_start = i == 0 or pattern[i - 1] == "/"
            if segment_start and pattern.startswith("/", i + 2):
                out.append("(?:.*/)?")  # '**/x' also matches 'x'
                i += 3
            else:
                out.append(".*")
                i += 2
            repeatable = False
            continue
        if char == "*":
            out.append("[^/]*")
            repeatable = False
        elif char in "?+":
            if not repeatable:
                raise PatternError(f"{pattern!r}: {char!r} has no character before it")
            out[-1] += char
            repeatable = False
        elif char == "[":
            end = pattern.find("]", i + 1)
            body = pattern[i + 1:end]
            if end < 0 or not _CLASS.match(body):
                raise PatternError(f"{pattern!r}: only letters, digits and ranges go in [ ]")
            out.append(f"[{body}]")
            repeatable = True
            i = end
        elif char == "\\":
            if i + 1 == len(pattern):
                raise PatternError(f"{pattern!r}: ends with a backslash")
            i += 1
            out.append(re.escape(pattern[i]))
            repeatable = True
        else:
            out.append(re.escape(char))
            repeatable = True
        i += 1
    return "".join(out)


class Pattern:
    def __init__(self, text):
        self.text = text
        self.negated = text.startswith("!")
        try:
            self.regex = re.compile(translate(text[1:] if self.negated else text), re.DOTALL)
        except re.error as error:
            raise PatternError(f"{text!r}: {error}") from None

    def matches(self, path):
        return self.regex.fullmatch(path) is not None
