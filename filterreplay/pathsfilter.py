"""Read and apply the `filters` of dorny/paths-filter steps."""

import re
from typing import NamedTuple

import yaml

from .globs import PatternError
from .picomatch import Glob
from .workflow import WorkflowError, _Loader

ACTION = "dorny/paths-filter@"
MAX_DEPTH = 10  # how deep GitHub lets composite actions and called workflows nest
INPUT = re.compile(r"\$\{\{\s*inputs\.([A-Za-z_][\w-]*)\s*\}\}", re.IGNORECASE)
QUANTIFIERS = ("some", "every", "some-with-excludes")
STATUSES = ("added", "copied", "deleted", "modified", "renamed", "unmerged")


class Step(NamedTuple):
    job: str
    label: str
    source: str  # the filters YAML, inline or read from its file
    quantifier: str
    problem: str = ""  # why the step cannot be replayed
    position: object = 0  # where the step sits in its job, whatever the ids are
    action: str = ""  # the local composite action or called workflow the step is in
    unopened: bool = False  # a local action or workflow that could not be read
    through: tuple = ()  # the called workflows that lead to the step

    def same(self, other):
        return other is not None and (self.source, self.quantifier, self.problem) == (
            other.source, other.quantifier, other.problem)


class Rule(NamedTuple):
    statuses: tuple  # empty: any change
    globs: tuple


def _load(text, where):
    try:
        return yaml.load(text, Loader=_Loader)
    except (yaml.YAMLError, WorkflowError, RecursionError) as error:
        raise WorkflowError(f"{where}: not valid YAML: {error}") from None


def _source(inputs, read):
    """(filters YAML, quantifier) of a step's inputs."""
    source = inputs.get("filters") if isinstance(inputs, dict) else None
    if not isinstance(source, str) or not source.strip():
        raise WorkflowError("no 'filters' input")
    quantifier = str(inputs.get("predicate-quantifier") or "some").strip()
    directory = str(inputs.get("working-directory") or "").strip()
    source = source.strip()  # as the action reads an input
    if "${{" in source + quantifier + directory:
        raise WorkflowError("${{ }} expressions cannot be replayed")
    if quantifier not in QUANTIFIERS:
        raise WorkflowError(f"unknown predicate-quantifier {quantifier!r}")
    # the action's own test: one line without ':' names a file
    if "\n" not in source and ":" not in source:
        parts = [p for p in f"{directory}/{source}".split("/") if p not in ("", ".")]
        path = "/".join(parts)
        if ".." in parts:
            raise WorkflowError(f"filter file {path!r}: '..' is not followed")
        content = read(path)
        if content is None:
            raise WorkflowError(f"filter file {path!r} is not there")
        source = content.lstrip("\ufeff")
    return source, quantifier


def steps(text, name, read):
    """{(job, id or position): Step} for one workflow, including the steps of the
    local composite actions and reusable workflows it uses. read(path) gives a
    repository file at the same ref as the workflow, or None."""
    if text is None or (ACTION not in text.lower() and "./" not in text):
        return {}
    try:
        data = _load(text, name)
    except WorkflowError:
        return {}  # parse() reports it for a workflow that is replayed
    jobs = data.get("jobs") if isinstance(data, dict) else None
    found = {}
    for job, body in (jobs.items() if isinstance(jobs, dict) else ()):
        _job(found, str(job), body, read)
    return found


def _local(uses):
    """(parts, './path') of a 'uses' that points into this repository, or None."""
    uses = str(uses).strip()
    if not uses.startswith("./") or "${{" in uses:
        return None
    parts = [p for p in uses.split("/") if p not in ("", ".")]
    return parts, "./" + "/".join(parts)


def _job(found, job, body, read, action="", seen=(), given="", inputs=None):
    """Add the paths-filter steps of one job: its own, or those of the local
    reusable workflow it calls. The arguments after read are as for _collect,
    with seen listing the workflows already entered."""
    if not isinstance(body, dict):
        return
    local = _local(body.get("uses", ""))
    if local is None:
        _collect(found, job, body.get("steps"), read, action=action, given=given, inputs=inputs)
        return
    parts, path = local
    try:
        jobs, declared = _called(parts, path, read, seen)
    except WorkflowError as error:
        found[(job, "")] = Step(job, path, "", "", str(error), 0, path, True)
        return
    given += repr((body.get("with"), declared))
    values = _inputs(declared, body.get("with"), inputs or {})
    before = set(found)
    for inner, called in jobs.items():
        _job(found, f"{job}/{inner}", called, read, path, (*seen, path), given, values)
    for key in found.keys() - before:
        found[key] = found[key]._replace(through=(path, *found[key].through))


def _called(parts, path, read, seen):
    """(jobs, input defaults) of a local reusable workflow."""
    if ".." in parts:
        raise WorkflowError("'..' is not followed")
    if path in seen or len(seen) >= MAX_DEPTH:
        raise WorkflowError("called workflows form a loop or nest too deeply")
    text = read("/".join(parts))
    if text is None:
        raise WorkflowError("the called workflow is not in the repository")
    data = _load(text.lstrip("\ufeff"), path)
    events = _events(data)
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if "workflow_call" not in events or not isinstance(jobs, dict):
        raise WorkflowError("not a reusable workflow: it needs on.workflow_call and jobs")
    call = events["workflow_call"]
    declared = call.get("inputs") if isinstance(call, dict) else None
    defaults = {}
    for name, spec in (declared.items() if isinstance(declared, dict) else ()):
        spec = spec if isinstance(spec, dict) else {}
        # what GitHub gives an input that has no default and is not passed in
        empty = {"boolean": "false", "number": "0"}.get(str(spec.get("type")), "")
        defaults[str(name).lower()] = spec.get("default", empty)
    return jobs, defaults


def _events(data):
    """The 'on' of a parsed workflow as {event: its settings}."""
    on = data.get("on") if isinstance(data, dict) else None
    if isinstance(on, str):
        on = [on]
    if isinstance(on, list):
        return {str(event): "" for event in on}
    return on if isinstance(on, dict) else {}


def only_called(text):
    """Whether a workflow runs only when another one calls it."""
    if text is None or "workflow_call" not in text:
        return False
    try:
        return set(_events(_load(text, "workflow"))) == {"workflow_call"}
    except WorkflowError:
        return False


def _fill(value, inputs):
    """value with every ${{ inputs.name }} whose text is known put in."""
    if not isinstance(value, str):
        return value
    return INPUT.sub(lambda m: inputs.get(m[1].lower(), m[0]), value)


def _inputs(declared, passed, outer):
    """{name: text} of an action's inputs as one call sets them. An input set
    from any other expression is left out, so it is never filled in."""
    passed = {str(k).lower(): v for k, v in passed.items()} if isinstance(passed, dict) else {}
    known = {}
    for name, default in declared.items():
        value = _fill(passed.get(name, default), outer)
        if isinstance(value, str) and "${{" not in value:
            known[name] = value
    return known


def _collect(found, job, listed, read, keys=(), places=(), action="", seen=(), given="",
             inputs=None):
    """Add the paths-filter steps among `listed` to found. keys and places say how
    a composite action was reached, by step ids and by the order of the calls.
    given holds what the callers pass in and the actions' input defaults, and
    inputs what is known of the inputs of the action being read."""
    inputs = inputs or {}
    position, uses_so_far = 0, {}
    for step in listed if isinstance(listed, list) else ():
        if not isinstance(step, dict):
            continue
        uses = str(step.get("uses", "")).strip()
        if uses.lower().startswith(ACTION):
            position += 1
            own = str(step.get("id") or position)
            label = str(step.get("id") or step.get("name") or f"step {position}")
            key = (job, "/".join([*keys, own]))
            place = (*places, position) if places else position
            if action:
                label = f"{action} {label}"
            settings = step.get("with")
            if isinstance(settings, dict):
                settings = {k: _fill(v, inputs) for k, v in settings.items()}
            try:
                source, quantifier = _source(settings, read)
                found[key] = Step(job, label, source, quantifier, position=place, action=action)
            except WorkflowError as error:
                written = repr(step.get("with"))  # so that an edit still shows as one
                if "${{" in written:  # and so does one to what is passed in
                    written += given
                found[key] = Step(job, label, written, "", str(error), place, action)
        elif _local(uses):
            parts, path = _local(uses)
            nth = uses_so_far[path] = uses_so_far.get(path, 0) + 1
            own = str(step.get("id") or f"{path}#{nth}")
            # by order, not path, so that moving the action keeps its steps the same
            place = (*places, ("uses", sum(uses_so_far.values())))
            try:
                inner, declared = _composite(parts, path, read, seen)
            except WorkflowError as error:
                key = (job, "/".join([*keys, own]))
                found[key] = Step(job, path, "", "", str(error), place, path, True)
                continue
            _collect(found, job, inner, read, (*keys, own), place, path, (*seen, path),
                     given + repr((step.get("with"), declared)),
                     _inputs(declared, step.get("with"), inputs))


def _composite(parts, path, read, seen):
    """(steps, input defaults) of a local composite action; no steps for any
    other kind."""
    if ".." in parts:
        raise WorkflowError("'..' is not followed")
    if path in seen or len(seen) >= MAX_DEPTH:
        raise WorkflowError("local actions nest in a loop or too deeply")
    for file in ("action.yml", "action.yaml"):
        text = read("/".join([*parts, file]))
        if text is not None:
            break
    else:
        raise WorkflowError("no action.yml or action.yaml in the repository")
    data = _load(text.lstrip("\ufeff"), file)
    runs = data.get("runs") if isinstance(data, dict) else None
    if not isinstance(runs, dict):
        raise WorkflowError(f"{file} has no 'runs' mapping")
    declared = data.get("inputs")
    # an input with no default that is not passed in is empty
    defaults = {str(k).lower(): v.get("default", "") if isinstance(v, dict) else ""
                for k, v in declared.items()} if isinstance(declared, dict) else {}
    composite = str(runs.get("using")).lower() == "composite"
    return (runs.get("steps") if composite else []), defaults


def align(old, new):
    """old with the key of its new self: adding, removing or renaming a step's id
    leaves it the same step, at the same position in its job."""
    free = {(step.job, step.position): key for key, step in new.items() if key not in old}
    return {key if key in new else free.pop((step.job, step.position), key): step
            for key, step in old.items()}


def _rules(item, where, depth=0):
    if depth > 20:
        raise WorkflowError(f"{where}: lists are nested too deeply")
    if isinstance(item, list):
        return [rule for part in item for rule in _rules(part, where, depth + 1)]
    if isinstance(item, str):
        pairs = [("", item)]
    elif isinstance(item, dict):
        pairs = list(item.items())
    else:
        raise WorkflowError(f"{where}: expected a pattern, a list or a mapping")
    rules = []
    for key, patterns in pairs:
        statuses = tuple(s.strip().lower() for s in str(key).split("|")) if key != "" else ()
        if set(statuses) - set(STATUSES):
            raise WorkflowError(f"{where}: unknown change type in {key!r}")
        if isinstance(patterns, str):
            patterns = [patterns]
        if not isinstance(patterns, list) or not all(isinstance(p, str) for p in patterns):
            raise WorkflowError(f"{where}: {key!r} needs a pattern or a list of patterns")
        try:
            rules.append(Rule(statuses, tuple(Glob(p) for p in patterns)))
        except PatternError as error:
            raise WorkflowError(f"{where}: {error}") from None
    return rules


def filters(step):
    """{filter name: its entry in the YAML} of one step."""
    if step.problem:
        raise WorkflowError(step.problem)
    data = _load(step.source, "filters")
    if not isinstance(data, dict):
        raise WorkflowError("filters must be a mapping")
    if "<<" in data:
        raise WorkflowError("'<<' merge keys in filters are not supported")
    return data


def load(old_steps, new_steps):
    """(old, new, errors, notes). old and new map a key to (Step, {name: [Rule]}).
    A filter that cannot be read is left out of both; unchanged, it is only a note."""
    old, new, errors, notes = {}, {}, [], []
    for key in sorted(set(old_steps) | set(new_steps)):
        steps_ = (old_steps.get(key), new_steps.get(key))
        before, after = steps_
        step = after or before
        where = f"jobs.{step.job} {'uses' if step.unopened else 'paths-filter'} {step.label}"
        entries = []
        try:
            for side, label in zip(steps_, ("old", "new")):
                entries.append({} if side is None else filters(side))
        except WorkflowError as error:
            if before is not None and before.same(after):
                notes.append(f"{where} is unchanged and not replayed: {error}")
            else:
                errors.append(f"{where} ({label}): {error}")
            continue
        loaded, unread = [{}, {}], {}
        for name in dict.fromkeys([*entries[0], *entries[1]]):
            try:
                for i, label in enumerate(("old", "new")):
                    if name in entries[i]:
                        loaded[i][name] = _rules(entries[i][name], f"filter {name!r}")
            except WorkflowError as error:
                loaded[0].pop(name, None)
                loaded[1].pop(name, None)
                if (before is not None and after is not None
                        and before.quantifier == after.quantifier
                        and all(name in side for side in entries)
                        and repr(entries[0][name]) == repr(entries[1][name])):
                    unread[name] = error
                else:
                    errors.append(f"{where} ({label}): {error}")
        if unread:
            notes.append(f"{where}: {len(unread)} unchanged filter(s) not replayed "
                         f"({', '.join(map(str, unread))}); first reason: {next(iter(unread.values()))}")
        for side, into, named in zip(steps_, (old, new), loaded):
            if side is not None:
                into[key] = (side, named)
    return old, new, errors, notes


def matches(rules, quantifier, path, status):
    def applies(rule):
        return not rule.statuses or status in rule.statuses

    def accepted(rule):
        return applies(rule) and any(g.accepts(path) for g in rule.globs)

    if quantifier == "every":
        return all(accepted(rule) for rule in rules)
    if quantifier == "some":
        return any(accepted(rule) for rule in rules)
    included = False
    for rule in filter(applies, rules):
        if any(g.negated and g.matches(path) for g in rule.globs):
            return False
        included = included or any(not g.negated and g.matches(path) for g in rule.globs)
    return included


_LETTERS = {"A": "added", "M": "modified", "D": "deleted"}


def fires(rules, quantifier, commit):
    """Whether the filter's output would be 'true' for this commit."""
    return any(matches(rules, quantifier, path, _LETTERS.get(status))
               for path, status in zip(commit.files, commit.statuses))


def compare(old, new, commits):
    """old and new map keys from steps() to (Step, filters). One row per filter."""
    rows = []
    for key in sorted(set(old) | set(new)):
        before_step, before_filters = old.get(key, (None, {}))
        after_step, after_filters = new.get(key, (None, {}))
        step = after_step or before_step
        for name in dict.fromkeys([*before_filters, *after_filters]):
            row = {"job": step.job, "step": step.label, "filter": str(name),
                   "before": 0, "after": 0, "newly_skipped": [], "newly_run": []}
            if step.action:
                row["action"] = step.action
            for commit in commits:
                was = name in before_filters and fires(
                    before_filters[name], before_step.quantifier, commit)
                now = name in after_filters and fires(
                    after_filters[name], after_step.quantifier, commit)
                row["before"] += was
                row["after"] += now
                if was and not now:
                    row["newly_skipped"].append(commit)
                elif now and not was:
                    row["newly_run"].append(commit)
            rows.append(row)
    return rows


def checks(new, paths):
    """(patterns matching no file, notes) for the proposed filters."""
    dead, notes = [], []
    for step, named in (new[key] for key in sorted(new)):
        for name, rules in named.items():
            globs = [g for rule in rules for g in rule.globs]
            for glob in globs:
                if not any(glob.matches(p) for p in paths):
                    row = {"job": step.job, "filter": str(name), "pattern": glob.text}
                    if step.action:
                        row["action"] = step.action
                    folder = glob.text.removeprefix("!").rstrip("/")
                    if (not any(c in folder for c in "*?[{\\")
                            and any(p.startswith(folder + "/") for p in paths)):
                        row["suggestion"] = ("!" if glob.negated else "") + folder + "/**"
                    dead.append(row)
            if step.quantifier == "some" and len(globs) > 1 and any(g.negated for g in globs):
                notes.append(
                    f"filter {name!r}: with predicate-quantifier 'some', a '!' pattern matches "
                    "every file it does not name, whatever the other patterns say; see "
                    "'some-with-excludes' or 'every'")
    return dead, notes
