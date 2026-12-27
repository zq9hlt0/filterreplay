"""Read the path filters of one workflow file."""

from dataclasses import dataclass

import yaml

from .globs import Pattern, PatternError

NULLS = ("", "~", "null", "Null", "NULL")  # YAML spellings of "nothing here"
EVENTS = ("push", "pull_request", "pull_request_target")


class WorkflowError(ValueError):
    pass


class _Loader(yaml.BaseLoader):
    """Every scalar stays a string, so 'on' is not read as true."""


def _mapping(loader, node):
    keys = [k.value for k, _ in node.value if isinstance(k, yaml.ScalarNode)]
    repeated = sorted({k for k in keys if keys.count(k) > 1})
    if repeated:
        raise WorkflowError(f"key appears twice: {', '.join(repeated)}")
    return loader.construct_mapping(node)


_Loader.add_constructor("tag:yaml.org,2002:map", _mapping)


@dataclass(frozen=True)
class Trigger:
    """What one event does with changed paths. kind is 'any', 'paths' or 'paths-ignore'."""

    kind: str
    patterns: tuple = ()

    def runs(self, files):
        if not files:
            return self.kind == "any"
        if self.kind == "any":
            return True
        if self.kind == "paths-ignore":
            return any(not any(p.matches(f) for p in self.patterns) for f in files)
        return any(self.includes(f) for f in files)

    def includes(self, path):
        """For 'paths': the last pattern that matches decides."""
        included = False
        for p in self.patterns:
            if p.matches(path):
                included = not p.negated
        return included


def _patterns(value, where):
    if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
        raise WorkflowError(f"{where} must be a non-empty list of patterns")
    try:
        return tuple(Pattern(v) for v in value)
    except PatternError as error:
        raise WorkflowError(f"{where}: {error}") from None


def parse(text, name):
    """Return ({event: Trigger}, notes) for the events that see changed files."""
    try:
        data = yaml.load(text, Loader=_Loader)
    except yaml.YAMLError as error:
        raise WorkflowError(f"{name}: not valid YAML: {error}") from None
    except WorkflowError as error:
        raise WorkflowError(f"{name}: {error}") from None
    if not isinstance(data, dict) or "on" not in data:
        raise WorkflowError(f"{name}: no 'on' key")
    on = data["on"]
    if isinstance(on, str):
        on = {on: ""}
    elif isinstance(on, list) and all(isinstance(e, str) for e in on):
        on = dict.fromkeys(on, "")
    if not isinstance(on, dict):
        raise WorkflowError(f"{name}: cannot read 'on'")

    triggers, notes = {}, []
    for event in EVENTS:
        if event not in on:
            continue
        config = on[event]
        if isinstance(config, str) and config in NULLS:
            config = {}
        where = f"{name}: on.{event}"
        if not isinstance(config, dict):
            raise WorkflowError(f"{where} must be a mapping")
        tag_only = event == "push" and {"tags", "tags-ignore"} & set(config) \
            and not {"branches", "branches-ignore"} & set(config)
        if tag_only:
            notes.append(f"{where} only runs for tags, so it is left out")
            continue
        for key in ("branches", "branches-ignore", "types"):
            if key in config:
                notes.append(f"{where}.{key} is not applied; every commit is assumed to pass it")
        if "paths" in config and "paths-ignore" in config:
            raise WorkflowError(f"{where} has both paths and paths-ignore")
        if "paths" in config:
            patterns = _patterns(config["paths"], f"{where}.paths")
            if all(p.negated for p in patterns):
                raise WorkflowError(f"{where}.paths needs a pattern without '!'")
            triggers[event] = Trigger("paths", patterns)
        elif "paths-ignore" in config:
            patterns = _patterns(config["paths-ignore"], f"{where}.paths-ignore")
            if any(p.negated for p in patterns):
                raise WorkflowError(f"{where}.paths-ignore: '!' is not defined there; use paths")
            triggers[event] = Trigger("paths-ignore", patterns)
        else:
            triggers[event] = Trigger("any")
    return triggers, notes
