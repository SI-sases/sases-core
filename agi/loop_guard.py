"""Cheap loop detection shared by local execution paths.

A loop is only reported when the *same* action repeats more than
``threshold`` times inside one window.  Detection is advisory: callers get a
structured verdict they can hand to the main AGI for re-planning instead of a
hard failure that wedges the run forever.
"""
from __future__ import annotations

import json

DEFAULT_THRESHOLD = 2


def action_key(step: dict) -> str:
    step = step or {}
    tool = str(step.get("tool") or "")
    args = step.get("args") or {}
    try:
        blob = json.dumps(args, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        blob = repr(args)
    return tool + ":" + blob


def check_steps(steps: list[dict], threshold: int = DEFAULT_THRESHOLD) -> dict | None:
    """Return a loop verdict when one action exceeds ``threshold`` repeats.

    ``threshold`` is clamped to >= 1 so a single legitimate call can never be
    flagged as a loop.
    """
    try:
        threshold = max(1, int(threshold))
    except (TypeError, ValueError):
        threshold = DEFAULT_THRESHOLD

    counts: dict[str, int] = {}
    for step in steps or []:
        key = action_key(step)
        counts[key] = counts.get(key, 0) + 1
        if counts[key] > threshold:
            return {
                "loop": True,
                "action_key": key,
                "count": counts[key],
                "threshold": threshold,
                "reason": "duplicate_action_suppressed",
                "recoverable": True,
                "next": "replan",
            }
    return None


def reset_after_replan(steps: list[dict], action_key_value: str) -> list[dict]:
    """Drop the repeated action so a re-planned run is not re-flagged."""
    return [s for s in (steps or []) if action_key(s) != action_key_value]
