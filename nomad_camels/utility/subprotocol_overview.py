"""Passive overview of the steps stored in one subprotocol (.cprot) file.

Only the JSON of that single file is read. No step objects, devices, variables,
expressions or GUI classes are created or evaluated, and no other file is opened.
"""

import json
import os

MAX_BYTES = 5 * 1024 * 1024
MAX_STEP_LEVELS = 20
MAX_LINES = 200


def get_subprotocol_overview(prot_path, n_tabs=1):
    """Returns the indented lines "<type> '<name>'" of the active steps in the
    file `prot_path` (children included), or "" if it is not a readable file.

    Nested "Run Subprotocol" steps are listed by name but not followed. Depth
    and length are capped, so the output is bounded."""
    lines = []
    _render(_read_steps(prot_path), n_tabs, lines, 0)
    return "".join(lines)


def _read_steps(path):
    if not isinstance(path, str) or not path:
        return []
    try:
        if not os.path.isfile(path) or os.path.getsize(path) > MAX_BYTES:
            return []
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, RecursionError):
        return []
    steps = data.get("loop_steps") if isinstance(data, dict) else None
    return steps if isinstance(steps, list) else []


def _render(steps, n_tabs, lines, level):
    tabs = "\t" * n_tabs
    for step in steps:
        if len(lines) >= MAX_LINES:
            return
        if not isinstance(step, dict) or not step.get("is_active", True):
            continue
        entry = f"{step.get('step_type', '')} '{step.get('name', '')}'"
        lines.append(f"{tabs}{entry}\n")
        children = step.get("children")
        if isinstance(children, list) and level < MAX_STEP_LEVELS:
            _render(children, n_tabs + 1, lines, level + 1)
