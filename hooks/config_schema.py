"""Configuration schema, defaults, presets, and validation for `.lucid-lab/gate.json`.

Single source of truth shared by `hooks/gate.py` and `skills/init/scripts/gate_init.py`.
`hooks/gate.py` binds the same mutable `DEFAULTS` and `PRESETS` dict objects so in-process
callers (including `hooks/tests/gate_diff.py`) that adjust `gate.DEFAULTS[...]` mutate live
defaults. Stdlib-only and cheap to import: the hooks load it on every call.
"""

import json
import math
import os

STATE_DIR = ".lucid-lab"

# Every key gate.json reads, with the default the gate uses.
# null: unset (no limit / off).
DEFAULTS = {
    "gated_paths": ["analysis/**", "nbs/**"],
    "gated_commands": ["sbatch", "snakemake", "nextflow"],
    "approval_hours": 24,
    "pin_hash_mb": 200,
    "pin_seconds": 5,
    "scan_seconds": 5,
    "scan_mtime_filter": False,
    "planning_line": True,
    "where_mycelium": False,
    "pin_scripts": True,
    "card_lint": True,
    "card_coverage": True,
    "focus_notices": False,
    "confirm_writes": False,
    "lint_on_write": True,
    "lint_before_stop": False,
    "lint_before_run": False,
    "loops": "off",
    "companions": "warn",
    "on_error": "allow",
    "max_runs_per_approval": None,
    "checkpoint_steps": None,
    "dev_packages": [],
    "preset": "standard",
}

PRESETS = {
    "standard": {},
    "strict": {
        "on_error": "deny",
        "lint_before_run": "block",
        "lint_before_stop": True,
        "confirm_writes": True,
        "loops": "block",
        "companions": "block",
    },
    "minimal": {
        "pin_scripts": False,
        "card_lint": False,
        "card_coverage": False,
        "lint_on_write": False,
        "companions": "off",
    },
}


def _number(value):  # 0 is allowed: `approval_hours: 0` expires every approval, `pin_seconds: 0` skips hashing
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:  # a huge integer is finite but cannot be converted to a float
        return math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def _strings(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _whole(value, low):
    return isinstance(value, int) and not isinstance(value, bool) and value >= low


# Key -> (what the gate accepts, test) enforced at load_config time; an invalid value is replaced by
# its default and named in a notice, instead of aborting the hook.
CONFIG_CHECKS = (
    ("gated_paths", "a list of strings", _strings),
    ("gated_commands", "a list of strings", _strings),
    ("confirm_writes", "true or false", lambda v: isinstance(v, bool)),
    ("dev_packages", "a list of strings", _strings),
    ("approval_hours", "a number of 0 or more", _number),
    ("pin_hash_mb", "a number of 0 or more", _number),
    ("pin_seconds", "a number of 0 or more", _number),
    ("scan_seconds", "a number of 0 or more (used between 1 and 8)", _number),
    ("scan_mtime_filter", "true or false", lambda v: isinstance(v, bool)),
    ("planning_line", "true or false", lambda v: isinstance(v, bool)),
    ("where_mycelium", "true or false", lambda v: isinstance(v, bool)),
)

# Full gate.json key -> (what the gate accepts, test), shared with `init --diagnose` and `tests/test_config_keys.py`.
CONFIG_RULES = {
    "gated_paths": ("a list of strings", _strings),
    "gated_commands": ("a list of strings", _strings),
    "approval_hours": ("a number of 0 or more", lambda v: _number(v) and v >= 0),
    "pin_hash_mb": ("a number of 0 or more", lambda v: _number(v) and v >= 0),
    "pin_seconds": ("a number of 0 or more", lambda v: _number(v) and v >= 0),
    "scan_seconds": ("a number of 0 or more (used between 1 and 8)", lambda v: _number(v) and v >= 0),
    "scan_mtime_filter": ("true or false", lambda v: isinstance(v, bool)),
    "planning_line": ("true or false", lambda v: isinstance(v, bool)),
    "where_mycelium": ("true or false", lambda v: isinstance(v, bool)),
    "pin_scripts": ("true or false", lambda v: isinstance(v, bool)),
    "card_lint": ("true or false", lambda v: isinstance(v, bool)),
    "card_coverage": ("true or false", lambda v: isinstance(v, bool)),
    "focus_notices": ("true or false", lambda v: isinstance(v, bool)),
    "confirm_writes": ("true or false", lambda v: isinstance(v, bool)),
    "lint_on_write": ("true or false", lambda v: isinstance(v, bool)),
    "lint_before_stop": ("true or false", lambda v: isinstance(v, bool)),
    "lint_before_run": ('false, "warn" or "block"', lambda v: v is False or v in ("warn", "block")),
    "loops": ('"off", "warn" or "block"', lambda v: v in ("off", "warn", "block")),
    "companions": ('"off", "warn" or "block"', lambda v: v in ("off", "warn", "block")),
    "on_error": ('"allow" or "deny"', lambda v: v in ("allow", "deny")),
    "dev_packages": ("a list of strings", _strings),
    "max_runs_per_approval": ("a whole number of 1 or more (or null/unset)", lambda v: v is None or _whole(v, 1)),
    "checkpoint_steps": ("a whole number of 1 or more, or 0 for off (or null/unset)", lambda v: v is None or _whole(v, 0)),
    "preset": ('"standard", "strict" or "minimal"', lambda v: v in ("standard", "strict", "minimal")),
}


def effective_config(saved):
    """Merge DEFAULTS + PRESETS[preset] + saved (matching load_config precedence)."""
    config = dict(DEFAULTS)
    preset = saved.get("preset") if isinstance(saved, dict) else None
    config.update(PRESETS.get(preset, {}) if isinstance(preset, str) else {})
    if isinstance(saved, dict):
        config.update(saved)
    return config


def load_config(root):
    """The settings, with defaults and optional preset; `_notices` lists each invalid value found."""
    with open(os.path.join(root, STATE_DIR, "gate.json"), encoding="utf-8") as handle:
        config = dict(DEFAULTS)
        loaded = json.load(handle)
        if not isinstance(loaded, dict):
            raise ValueError("gate.json must be a JSON object")
        notices = []
        preset = loaded.get("preset", "standard")
        if preset in PRESETS:
            config.update(PRESETS[preset])
        else:
            notices.append('lucid-lab gate: "preset" in gate.json must be "standard", "strict" or "minimal"; '
                           'using "standard".')
            loaded = dict(loaded, preset="standard")
        config.update(loaded)
    for key, wants, ok in CONFIG_CHECKS:
        if not ok(config[key]):
            notices.append('lucid-lab gate: "{}" in gate.json must be {}; using the default ({}).'.format(
                key, wants, json.dumps(DEFAULTS[key])))
            config[key] = DEFAULTS[key]
    if config.get("on_error", "allow") not in ("allow", "deny"):
        notices.append('lucid-lab gate: "on_error" in gate.json must be "allow" or "deny"; allowing.')
    config["_notices"] = notices
    return config
