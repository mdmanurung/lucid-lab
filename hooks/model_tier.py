#!/usr/bin/env python3
"""Optional model-tier routing config (.lucid-lab/models.json) for Antigravity tools and workflows.

Schema: lucid-lab.models.v1 (schema_version: 1). Kept separate from .lucid-lab/gate.json
to match .lucid-lab/tools.json and preserve the ratified 25-key gate.json surface.

Usage:
  hooks/llpy hooks/model_tier.py --root DIR [--role R] [--workflow W] [--explicit T] [--json]
"""

import argparse
import json
import os
import sys

sys.dont_write_bytecode = True

SCHEMA = "lucid-lab.models.v1"
SCHEMA_VERSION = 1
STATE_DIR = ".lucid-lab"
FILENAME = "models.json"
VALID_TIERS = ("flash_lite", "flash", "pro", "inherit")
DEFAULT_ROLES = {
    "verifier": "flash",
    "reader": "flash",
    "harvester": "flash",
    "runner": "inherit",
    "judge": "pro",
    "lineage-scanner": "flash",
    "retro-audit": "flash",
    "trajectory-audit": "flash_lite",
    "reviewer": "pro",
    "arena-worker": "inherit",
    "ticket-worker": "inherit",
}
DEFAULT_WORKFLOWS = {
    "arena.runner": "inherit",
    "arena.harvester": "flash",
    "arena.judge": "pro",
    "lineage_scan": "flash",
    "sliced_review.primary": "inherit",
    "sliced_review.lighter": "flash",
    "retro.classify": "flash",
    "retro.synthesize": "inherit",
    "verify.triage": "flash",
}


def default_models_doc():
    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "default_tier": "inherit",
        "auto_route_swarm": False,
        "tiers": {tier: {"swarm_model": None} for tier in VALID_TIERS},
        "roles": dict(DEFAULT_ROLES),
        "workflows": dict(DEFAULT_WORKFLOWS),
    }


def models_path(root):
    return os.path.join(root, STATE_DIR, FILENAME)


def load_models_doc(root):
    """Return (models_doc, error_message_or_none). Missing/malformed files fail open cleanly."""
    if not root:
        return default_models_doc(), None
    path = models_path(root)
    if not os.path.isfile(path) or os.path.islink(path):
        return default_models_doc(), None
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as exc:
        return default_models_doc(), "could not read {}: {}".format(FILENAME, exc)
    if not isinstance(raw, dict):
        return default_models_doc(), "{} must be a JSON object".format(FILENAME)

    doc = default_models_doc()
    errors = []

    raw_default = raw.get("default_tier")
    if raw_default is not None:
        if raw_default in VALID_TIERS:
            doc["default_tier"] = raw_default
        else:
            errors.append("invalid default_tier {!r}".format(raw_default))

    raw_auto = raw.get("auto_route_swarm")
    if isinstance(raw_auto, bool):
        doc["auto_route_swarm"] = raw_auto
    elif raw_auto is not None:
        errors.append("auto_route_swarm must be a boolean")

    raw_tiers = raw.get("tiers")
    if isinstance(raw_tiers, dict):
        for tier in VALID_TIERS:
            entry = raw_tiers.get(tier)
            if entry is None:
                continue
            if not isinstance(entry, dict):
                errors.append("tiers.{} must be an object".format(tier))
                continue
            mapped = entry.get("swarm_model")
            if mapped is None or (isinstance(mapped, str) and mapped.strip()):
                doc["tiers"][tier] = {"swarm_model": mapped.strip() if isinstance(mapped, str) else None}
            else:
                errors.append("tiers.{}.swarm_model must be a non-empty string or null".format(tier))
    elif raw_tiers is not None:
        errors.append("tiers must be an object")

    for section in ("roles", "workflows"):
        raw_map = raw.get(section)
        if raw_map is None:
            continue
        if not isinstance(raw_map, dict):
            errors.append("{} must be an object".format(section))
            continue
        for key, value in raw_map.items():
            if not isinstance(key, str) or not key:
                continue
            if value in VALID_TIERS:
                doc[section][key] = value
            else:
                errors.append("invalid tier {!r} for {}.{}".format(value, section, key))

    return doc, "; ".join(errors) if errors else None


def resolve_tier(models_doc, role=None, workflow=None, explicit=None, fallback=None):
    """Return (tier, source). Precedence: explicit > role > workflow (+ prefix) > default_tier > fallback."""
    doc = models_doc if isinstance(models_doc, dict) else default_models_doc()
    if explicit in VALID_TIERS:
        return explicit, "explicit"
    roles = doc.get("roles") if isinstance(doc.get("roles"), dict) else {}
    if role and roles.get(role) in VALID_TIERS:
        return roles[role], "roles.{}".format(role)
    workflows = doc.get("workflows") if isinstance(doc.get("workflows"), dict) else {}
    if workflow:
        if workflows.get(workflow) in VALID_TIERS:
            return workflows[workflow], "workflows.{}".format(workflow)
        if "." in workflow:
            prefix = workflow.split(".", 1)[0]
            if workflows.get(prefix) in VALID_TIERS:
                return workflows[prefix], "workflows.{}".format(prefix)
    raw_default = doc.get("default_tier")
    if raw_default in VALID_TIERS:
        return raw_default, "default_tier"
    if fallback in VALID_TIERS:
        return fallback, "fallback"
    return "inherit", "default"


def resolve_swarm_model(models_doc, tier):
    """Return pinned host model string for `tier`, or None when unset."""
    doc = models_doc if isinstance(models_doc, dict) else default_models_doc()
    tiers = doc.get("tiers") if isinstance(doc.get("tiers"), dict) else {}
    entry = tiers.get(tier) if isinstance(tiers.get(tier), dict) else {}
    mapped = entry.get("swarm_model")
    if isinstance(mapped, str) and mapped.strip():
        return mapped.strip()
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description="Resolve lucid-lab model tier from .lucid-lab/models.json.")
    parser.add_argument("--root", default=".", help="Repository root containing .lucid-lab/models.json")
    parser.add_argument("--role", default=None, help="Worker role name")
    parser.add_argument("--workflow", default=None, help="Workflow task key (supports dotted prefix fallback)")
    parser.add_argument("--explicit", default=None, help="Explicit tier override")
    parser.add_argument("--fallback", default=None, help="Caller fallback tier if config omits default_tier")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parsed = parser.parse_args(argv)

    models_doc, error = load_models_doc(parsed.root)
    tier, source = resolve_tier(
        models_doc,
        role=parsed.role,
        workflow=parsed.workflow,
        explicit=parsed.explicit,
        fallback=parsed.fallback,
    )
    swarm_model = resolve_swarm_model(models_doc, tier)
    result = {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "tier": tier,
        "swarm_model": swarm_model,
        "auto_route_swarm": bool(models_doc.get("auto_route_swarm")),
        "source": source,
    }
    if error:
        result["warning"] = error
    if parsed.json:
        print(json.dumps(result))
    else:
        print(tier)
    return 0


if __name__ == "__main__":
    sys.exit(main())
