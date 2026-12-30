#!/usr/bin/env python3
"""Build and verify a sha256-locked study manifest JSON for Study C and Track R.

Usage:
  study_manifest.py build --out MANIFEST.json [--colleague NAME] [--study-c-seed INT]
                          [--seed SEED ...] [--model-id MODEL ...] [--pin PATH ...]
                          [--git-sha SHA] [--allow-pending]
  study_manifest.py verify MANIFEST.json [--base-dir DIR] [--allow-pending]

Pins scenario files, protocol/rubric files, seeds, model IDs, and git SHA into a
tamper-evident sha256-locked manifest. Refuses to pin sealed answer keys
(`answer_keys.json`). Emits explicit validation errors for pending user fields:
  - C-13: independent scenario colleague (`colleague`, placeholder `TODO-C-13`)
  - C-14: Study C randomization seed (`study_c_seed`, placeholder `TODO-C-14`)
  - UD-57: Track R randomization seeds (`seeds`, placeholder `TODO-UD-57`)
  - UD-58: pinned model IDs (`model_ids`, placeholder `TODO-UD-58`)

Stdlib only, offline, deterministic.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
SCHEMA = "mx-eval-study-manifest/1"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
GIT_SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")
FORBIDDEN_BASENAMES = frozenset({"answer_keys.json", "truth.json"})

DEFAULT_PINNED_FILES = (
    "tests/eval/scenarios.json",
    "tests/eval/rubric.json",
    "tests/eval/score.py",
    "tests/eval/records.py",
    "tests/eval/protocol/human/protocol.md",
)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def canonical_manifest_hash(manifest):
    """Compute sha256 over the manifest payload excluding `manifest_sha256`."""
    payload = dict((k, v) for k, v in manifest.items() if k != "manifest_sha256")
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256_bytes(raw)


def _is_pending_token(value, token):
    if value is None:
        return True
    if isinstance(value, str):
        stripped = value.strip()
        return not stripped or stripped == token or stripped.upper().startswith("TODO-")
    return False


def _detect_git_sha(base_dir):
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=base_dir,
            stderr=subprocess.DEVNULL,
            universal_newlines=True,
        ).strip()
        if GIT_SHA_RE.match(out):
            return out
    except (OSError, subprocess.SubprocessError):
        pass
    return "TODO-GIT-SHA"


def _normalize_relpath(relpath):
    norm = os.path.normpath(relpath).replace(os.sep, "/")
    if os.path.isabs(relpath) or norm.startswith("../") or norm == "..":
        raise ValueError("pinned path must be relative to base_dir without '..': %r" % (relpath,))
    if os.path.basename(norm) in FORBIDDEN_BASENAMES:
        raise ValueError("refusing to pin sealed/forbidden file: %r" % (relpath,))
    return norm


def build_manifest(
    base_dir=REPO_ROOT,
    *,
    pinned_paths=DEFAULT_PINNED_FILES,
    colleague="TODO-C-13",
    study_c_seed="TODO-C-14",
    seeds=("TODO-UD-57",),
    model_ids=("TODO-UD-58",),
    git_sha=None,
):
    """Build a sha256-locked study manifest dict from disk."""
    pinned_files = {}
    for rel in sorted(set(pinned_paths)):
        norm = _normalize_relpath(rel)
        full = os.path.join(base_dir, norm)
        if not os.path.isfile(full):
            raise FileNotFoundError("pinned file not found: %s" % full)
        pinned_files[norm] = sha256_file(full)

    scenarios_rel = "tests/eval/scenarios.json"
    if scenarios_rel in pinned_files:
        scenarios_sha = pinned_files[scenarios_rel]
    else:
        scenarios_path = os.path.join(base_dir, scenarios_rel)
        if not os.path.isfile(scenarios_path):
            raise FileNotFoundError("scenarios file not found: %s" % scenarios_path)
        scenarios_sha = sha256_file(scenarios_path)

    manifest = {
        "schema": SCHEMA,
        "git_sha": git_sha if git_sha is not None else _detect_git_sha(base_dir),
        "scenarios_sha256": scenarios_sha,
        "pinned_files": pinned_files,
        "colleague": colleague,
        "study_c_seed": study_c_seed,
        "seeds": list(seeds),
        "model_ids": list(model_ids),
    }
    manifest["manifest_sha256"] = canonical_manifest_hash(manifest)
    return manifest


def validate_manifest(manifest, *, allow_pending=False):
    """Return a list of validation errors (empty list means valid)."""
    errors = []
    if not isinstance(manifest, dict):
        return ["manifest must be a JSON object"]

    required = (
        "schema",
        "git_sha",
        "scenarios_sha256",
        "pinned_files",
        "colleague",
        "study_c_seed",
        "seeds",
        "model_ids",
        "manifest_sha256",
    )
    for k in sorted(set(manifest) - set(required)):
        errors.append("unknown manifest field %r" % (k,))
    for k in required:
        if k not in manifest:
            errors.append("missing manifest field %r" % (k,))
    if errors:
        return errors

    if manifest["schema"] != SCHEMA:
        errors.append("schema must be %r, got %r" % (SCHEMA, manifest["schema"]))

    git_sha = manifest["git_sha"]
    if not isinstance(git_sha, str) or not GIT_SHA_RE.match(git_sha):
        errors.append("git_sha must be a 7-40 char lowercase hex git SHA, got %r" % (git_sha,))

    sc_sha = manifest["scenarios_sha256"]
    if not isinstance(sc_sha, str) or not SHA256_RE.match(sc_sha):
        errors.append("scenarios_sha256 must be a 64-char lowercase sha256, got %r" % (sc_sha,))

    pinned = manifest["pinned_files"]
    if not isinstance(pinned, dict) or not pinned:
        errors.append("pinned_files must be a non-empty object mapping relative path to sha256")
    else:
        for rel, digest in sorted(pinned.items()):
            try:
                norm = _normalize_relpath(rel)
            except ValueError as exc:
                errors.append("pinned_files[%r]: %s" % (rel, exc))
                continue
            if norm != rel:
                errors.append("pinned_files[%r]: path must be normalized (%r)" % (rel, norm))
            if not isinstance(digest, str) or not SHA256_RE.match(digest):
                errors.append("pinned_files[%r]: digest must be a 64-char lowercase sha256" % (rel,))

    # Pending user fields: C-13, C-14, UD-57, UD-58
    colleague = manifest["colleague"]
    if _is_pending_token(colleague, "TODO-C-13"):
        if not allow_pending:
            errors.append(
                "C-13 pending: 'colleague' must name the independent scenario author (got %r)"
                % (colleague,)
            )
    elif not isinstance(colleague, str) or not colleague.strip():
        errors.append("C-13 invalid: 'colleague' must be a non-empty string")

    study_c_seed = manifest["study_c_seed"]
    if isinstance(study_c_seed, bool):
        errors.append("C-14 invalid: 'study_c_seed' must be an integer, not bool")
    elif _is_pending_token(study_c_seed, "TODO-C-14"):
        if not allow_pending:
            errors.append(
                "C-14 pending: 'study_c_seed' must be a user-supplied integer seed (got %r)"
                % (study_c_seed,)
            )
    elif not isinstance(study_c_seed, int):
        errors.append("C-14 invalid: 'study_c_seed' must be an integer, got %r" % (study_c_seed,))

    seeds = manifest["seeds"]
    if not isinstance(seeds, list) or not seeds:
        errors.append("UD-57 invalid: 'seeds' must be a non-empty list of integer seeds")
    else:
        for idx, s in enumerate(seeds):
            if isinstance(s, bool):
                errors.append("UD-57 invalid: seeds[%d] must be an integer, not bool" % idx)
            elif _is_pending_token(s, "TODO-UD-57"):
                if not allow_pending:
                    errors.append(
                        "UD-57 pending: seeds[%d] must be a user-supplied integer seed (got %r)"
                        % (idx, s)
                    )
            elif not isinstance(s, int):
                errors.append("UD-57 invalid: seeds[%d] must be an integer, got %r" % (idx, s))

    model_ids = manifest["model_ids"]
    if not isinstance(model_ids, list) or not model_ids:
        errors.append("UD-58 invalid: 'model_ids' must be a non-empty list of pinned model IDs")
    else:
        for idx, m in enumerate(model_ids):
            if _is_pending_token(m, "TODO-UD-58"):
                if not allow_pending:
                    errors.append(
                        "UD-58 pending: model_ids[%d] must be a user-supplied pinned model ID (got %r)"
                        % (idx, m)
                    )
            elif not isinstance(m, str) or not m.strip():
                errors.append("UD-58 invalid: model_ids[%d] must be a non-empty string" % idx)

    # Self-hash lock check
    mhash = manifest["manifest_sha256"]
    expected = canonical_manifest_hash(manifest)
    if not isinstance(mhash, str) or not SHA256_RE.match(mhash):
        errors.append("manifest_sha256 must be a 64-char lowercase sha256, got %r" % (mhash,))
    elif mhash != expected:
        errors.append(
            "manifest_sha256 mismatch: expected %s, got %s (manifest was modified after locking)"
            % (expected, mhash)
        )

    return errors


def verify_manifest(manifest, base_dir=REPO_ROOT, *, allow_pending=False):
    """Validate manifest schema/pending fields, self-hash, and every pinned file hash on disk."""
    errors = validate_manifest(manifest, allow_pending=allow_pending)
    if not isinstance(manifest, dict) or not isinstance(manifest.get("pinned_files"), dict):
        return errors

    for rel, expected_digest in sorted(manifest["pinned_files"].items()):
        try:
            norm = _normalize_relpath(rel)
        except ValueError:
            continue
        full = os.path.join(base_dir, norm)
        if not os.path.isfile(full):
            errors.append("pinned file missing on disk: %s" % rel)
            continue
        actual = sha256_file(full)
        if actual != expected_digest:
            errors.append(
                "pinned file hash mismatch for %s: expected %s, got %s"
                % (rel, expected_digest, actual)
            )

    scenarios_path = os.path.join(base_dir, "tests/eval/scenarios.json")
    if os.path.isfile(scenarios_path) and isinstance(manifest.get("scenarios_sha256"), str):
        actual_sc = sha256_file(scenarios_path)
        if actual_sc != manifest["scenarios_sha256"]:
            errors.append(
                "scenarios_sha256 mismatch: expected %s, got %s"
                % (manifest["scenarios_sha256"], actual_sc)
            )
    return errors


def _parse_seed_arg(raw):
    try:
        return int(raw)
    except ValueError:
        return raw


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build and verify sha256-locked study manifests.")
    sub = parser.add_subparsers(dest="cmd")

    p_build = sub.add_parser("build", help="Build a sha256-locked study manifest JSON.")
    p_build.add_argument("--out", required=True, help="Output path for manifest JSON.")
    p_build.add_argument("--base-dir", default=REPO_ROOT, help="Repository root directory.")
    p_build.add_argument("--colleague", default="TODO-C-13", help="C-13 independent scenario colleague.")
    p_build.add_argument("--study-c-seed", default="TODO-C-14", help="C-14 Study C integer seed.")
    p_build.add_argument("--seed", action="append", dest="seeds", help="UD-57 Track R integer seed (repeatable).")
    p_build.add_argument("--model-id", action="append", dest="model_ids", help="UD-58 pinned model ID (repeatable).")
    p_build.add_argument("--pin", action="append", dest="pins", help="Additional relative file path to pin.")
    p_build.add_argument("--git-sha", default=None, help="Explicit git commit SHA.")
    p_build.add_argument("--allow-pending", action="store_true", help="Allow TODO-* pending fields when building.")

    p_verify = sub.add_parser("verify", help="Verify a sha256-locked study manifest JSON.")
    p_verify.add_argument("manifest", help="Path to manifest JSON.")
    p_verify.add_argument("--base-dir", default=REPO_ROOT, help="Repository root directory.")
    p_verify.add_argument("--allow-pending", action="store_true", help="Allow TODO-* pending fields during verification.")

    args = parser.parse_args(argv)
    if args.cmd == "build":
        pins = list(DEFAULT_PINNED_FILES) + (args.pins or [])
        seeds = [_parse_seed_arg(s) for s in args.seeds] if args.seeds else ["TODO-UD-57"]
        model_ids = args.model_ids if args.model_ids else ["TODO-UD-58"]
        manifest = build_manifest(
            base_dir=args.base_dir,
            pinned_paths=pins,
            colleague=args.colleague,
            study_c_seed=_parse_seed_arg(args.study_c_seed),
            seeds=seeds,
            model_ids=model_ids,
            git_sha=args.git_sha,
        )
        errors = validate_manifest(manifest, allow_pending=args.allow_pending)
        if errors:
            print("REFUSED: %d manifest validation error(s)" % len(errors))
            for err in errors:
                print("  - " + err)
            return 2
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(manifest, handle, indent=2, sort_keys=True)
            handle.write("\n")
        print("Wrote %s (manifest_sha256=%s)" % (args.out, manifest["manifest_sha256"]))
        return 0

    if args.cmd == "verify":
        try:
            with open(args.manifest, encoding="utf-8") as handle:
                manifest = json.load(handle)
        except (OSError, ValueError) as exc:
            print("REFUSED: cannot read manifest: %s" % exc)
            return 2
        errors = verify_manifest(manifest, base_dir=args.base_dir, allow_pending=args.allow_pending)
        if errors:
            print("REFUSED: %d manifest verification error(s)" % len(errors))
            for err in errors:
                print("  - " + err)
            return 2
        print("ok (manifest_sha256=%s)" % manifest["manifest_sha256"])
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
