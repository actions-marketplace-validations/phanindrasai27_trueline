"""A repository's settings for the gate, kept in the state directory next to the baseline.

The action's inputs are workflow YAML, and the workflow is not the corpus: changing what
gets indexed meant editing a file that has nothing to do with notes, and the setting was
then invisible to anyone reading the corpus. A config file fixes that. `.trueline/config.json`
is committed with the baseline, reviewed like code, and read by both the CLI and the
action, so a workflow can be three lines:

    - uses: phanindrasai27/trueline@v1

A flag on the command line still wins over the file, because the file is the default and
the flag is the exception. Anything the file cannot express stays a flag.
"""
from __future__ import annotations

import json
from pathlib import Path

NAME = "config.json"

# Every key a config file may set, with what it means and the type it must hold. The
# descriptions are used in the error for an unknown key: a typo in a config file is
# otherwise silently ignored, and a setting that is silently ignored is worse than one
# that is missing.
FIELDS: dict[str, tuple[str, type | tuple[type, ...]]] = {
    "folder": ("the folder to index, relative to the repository root", str),
    "exclude": ("case-sensitive glob patterns to skip, as a list of strings", list),
    "questions": ("how many questions `init` builds; 0 scales it with the corpus", int),
    "k": ("how many documents may answer one question", int),
    "tolerance": ("the aggregate guard: how much recall may drop before the gate fails",
                  (int, float)),
    "alpha": ("the paired test's significance", (int, float)),
    "latency_factor": ("fail when the median retrieval time grows by this factor; 0 only reports it",
                       (int, float)),
    "full": ("also gate the dense and hybrid arms", bool),
    "strict": ("fail on any question that regresses, however few", bool),
    "retriever": ("module:factory returning your own retriever", str),
}


def path_for(state: str | Path = ".trueline", explicit: str | None = None) -> Path:
    """Where the config is read from: --config, or the state directory's own file."""
    return Path(explicit) if explicit else Path(state) / NAME


def load(state: str | Path = ".trueline", explicit: str | None = None) -> dict:
    """Read the config, or return {} when there is none.

    A file named with --config must exist; the default location is optional, because most
    repositories will keep every setting in the workflow or on the command line.
    """
    path = path_for(state, explicit)
    if not path.exists():
        if explicit:
            raise SystemExit(f"no config file at {path}: --config names a file that has to "
                             f"exist. Drop the flag to use the defaults.")
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SystemExit(f"{path} is not readable as JSON ({exc}). Fix it, or delete it and "
                         f"pass the settings as flags.")
    if not isinstance(raw, dict):
        raise SystemExit(f"{path} must hold a JSON object of settings, not a "
                         f"{type(raw).__name__}. For example: {{\"folder\": \"notes\"}}.")
    unknown = sorted(set(raw) - set(FIELDS))
    if unknown:
        raise SystemExit(f"{path} sets {' and '.join(unknown)}, which this version does not read. "
                         f"It reads: {', '.join(sorted(FIELDS))}. Nothing was run, because a "
                         f"setting that is silently ignored is worse than one that is missing.")
    out: dict = {}
    for key, value in raw.items():
        meaning, want = FIELDS[key]
        if want is bool:
            ok = isinstance(value, bool)
        elif want is int:
            ok = isinstance(value, int) and not isinstance(value, bool)
        elif want is list:
            ok = isinstance(value, list) and all(isinstance(v, str) for v in value)
        else:
            ok = isinstance(value, want) and not isinstance(value, bool)
        if not ok:
            raise SystemExit(f"{path}: {key} is {json.dumps(value)}, but it must be "
                             f"{_type_name(want)} ({meaning}).")
        out[key] = value
    return out


def _type_name(want) -> str:
    if want is bool:
        return "true or false"
    if want is int:
        return "a whole number"
    if want is list:
        return "a list of strings"
    return "a number"


def apply(args, config: dict) -> None:
    """Fill the arguments the command line did not set from the config file."""
    for key, value in config.items():
        if getattr(args, key, None) is None:
            setattr(args, key, value)
