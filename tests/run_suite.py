#!/usr/bin/env python3
"""Run the whole test suite in parallel, longest shard first.

Run: python3.12 tests/run_suite.py [--stage S | --fast] [--only PATTERN] [-j N] [--list]
     python3.12 tests/run_suite.py release --verdict PATH [--tag vX.Y.Z]

It finds the same files as CI (.github/workflows/ci.yml), runs each file as its own
shard, and splits the slowest files (hooks/tests/test_gate.py,
skills/verify/tests/test_verify.py and tests/test_end_to_end.py) dynamically into
TestCase classes or round-robin method chunks. Shards run side by side. Stage `unit`
is the test files; `--fast` (or `--stage fast`) skips the heavy >20s integration
files for a <60s TDD loop; the other stages are the ablations, the adversarial audit,
the link check and the gate diff against the pinned base. Each shard prints one line
with its seconds. Failed shards print the tail of their output, then one summary line.
Exit code 0 means every shard passed, 1 means not.

The `release` stage is not part of `all`. It runs stage `all`, checks that the five
manifests, CITATION.cff and the newest CHANGELOG heading agree on one version and that
the tag is `v` plus that version, and writes a JSON verdict. No person or agent types
the verdict: quote the file in the release notes.

Wall times per shard go to tests/.suite_timings.json (ignored by git) and order the
next run. Under a Python older than 3.12 it starts itself again under a newer one.
"""

import sys

MIN_PYTHON = (3, 12)
PYTHON_CANDIDATES = ("python3.12", "python3.13", "python3.14")


def relaunch_under_newer_python():
    import os
    import shutil
    import subprocess

    for name in PYTHON_CANDIDATES:
        path = shutil.which(name)
        if not path:
            continue
        probe = subprocess.call([path, "-c", "import sys; sys.exit(sys.version_info < %r)" % (MIN_PYTHON,)])
        if probe == 0:
            os.execv(path, [path] + sys.argv)
    sys.stderr.write(
        "run_suite.py needs Python %d.%d or newer, and none of %s is on PATH.\n"
        % (MIN_PYTHON + (", ".join(PYTHON_CANDIDATES),))
    )
    sys.exit(1)


if sys.version_info < MIN_PYTHON:
    relaunch_under_newer_python()

import argparse  # noqa: E402
import concurrent.futures  # noqa: E402
import fnmatch  # noqa: E402
import glob  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# CI's discovery globs, in CI's order.
TEST_GLOBS = ("hooks/tests/test_*.py", "skills/*/tests/test_*.py", "tests/test_*.py")
# Files split dynamically via unittest.defaultTestLoader into per-class or method-chunked shards.
SPLIT_FILES = (
    "hooks/tests/test_gate.py",
    "skills/verify/tests/test_verify.py",
    "tests/test_end_to_end.py",
)
# Classes partitioned round-robin into k balanced method buckets (`ClassName.test_method ...`).
CHUNK_CLASSES = {
    "tests/test_end_to_end.py::Defects": 8,
    "skills/verify/tests/test_verify.py::VerifyTest": 4,
}
# Heavy >20s E2E/browser/Mycelium/fixture files skipped by `--fast` / `--stage fast`.
SLOW_INTEGRATION_FILES = frozenset((
    "tests/test_end_to_end.py",
    "skills/track-changes/tests/test_journal.py",
    "skills/track-changes/tests/test_track_changes.py",
    "tests/test_mycelium_integration.py",
    "tests/test_manuscript_native_grader.py",
    "tests/test_compat_fixtures.py",
    "hooks/tests/test_focus.py",
    "hooks/tests/test_loop_guard.py",
    "skills/data-contract-check/tests/test_data_contract_check.py",
    "skills/verify/tests/test_audit_fixes.py",
    "tests/test_manuscript_verify_e2e.py",
    "skills/verify/tests/test_crate.py",
))
NON_UNIT_SHARDS = frozenset(("ablate", "audit", "links", "gate-diff", "gate-diff-self-check"))
PUBLIC_EVAL_SCORE_CLASSES = ("Schema", "Totals", "Banner", "PerScenario", "GateProof")
RELEASE_RUNTIME_CHECK_NAMES = (
    "h5py-tests",
    "opencode-node",
    "mycelium-core",
    "skill-audit-ratchet",
    "sphinx-docs",
)
GATE_DIFF_BASE = "267d9e244d1f50abef2d024c9632c50df1911823"
STAGES = ("unit", "ablate", "audit", "links", "gate-diff")
_DISCOVER_CODE = (
    "import importlib.util, json, os, sys, unittest\n"
    "path = os.path.abspath(sys.argv[1])\n"
    "sys.path.insert(0, os.path.dirname(path))\n"
    "spec = importlib.util.spec_from_file_location('_ll_discover_mod', path)\n"
    "mod = importlib.util.module_from_spec(spec)\n"
    "spec.loader.exec_module(mod)\n"
    "suite = unittest.defaultTestLoader.loadTestsFromModule(mod)\n"
    "by_class = {}\n"
    "def walk(node):\n"
    "    if isinstance(node, unittest.TestSuite):\n"
    "        for child in node:\n"
    "            walk(child)\n"
    "    else:\n"
    "        name = type(node).__name__\n"
    "        method = getattr(node, '_testMethodName', None)\n"
    "        if name == 'ModuleImportFailure' or not method:\n"
    "            raise RuntimeError('discovery failed for %s: %s' % (path, name))\n"
    "        by_class.setdefault(name, []).append(method)\n"
    "walk(suite)\n"
    "print(json.dumps({cls: sorted(methods) for cls, methods in by_class.items()}))\n"
)
MANIFEST_VERSIONS = (
    (".claude-plugin/plugin.json", ("version",)),
    (".codex-plugin/plugin.json", ("version",)),
    (".claude-plugin/marketplace.json", ("metadata", "version")),
    ("opencode/package.json", ("version",)),
    ("plugin.json", ("version",)),
)
TAIL_LINES = 40
UNKNOWN_SECONDS = 30.0  # estimate for a shard never timed: start it early
TIMINGS = os.path.join("tests", ".suite_timings.json")


def test_files(root):
    found = []
    for pattern in TEST_GLOBS:
        found += sorted(glob.glob(os.path.join(root, pattern)))
    return [os.path.relpath(path, root).replace(os.sep, "/") for path in found]


def discover_test_methods(root, rel, python):
    """Discover {ClassName: [sorted test method names]} via unittest.defaultTestLoader in an isolated process.

    Returns {} if the file fails to import or contains no tests, so callers fall back to `[python, rel]`
    and broken files always fail visibly rather than disappearing.
    """
    path = os.path.join(root, rel)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    try:
        proc = subprocess.run(
            [python, "-c", _DISCOVER_CODE, path],
            cwd=root, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if proc.returncode != 0:
        return {}
    try:
        raw = proc.stdout.decode("utf-8", "replace").strip()
        if not raw:
            return {}
        data = json.loads(raw.splitlines()[-1])
        if not isinstance(data, dict):
            return {}
        found = {}
        for cls, methods in data.items():
            if isinstance(cls, str) and isinstance(methods, list):
                names = sorted(m for m in methods if isinstance(m, str) and m)
                if names:
                    found[cls] = names
        return found
    except (ValueError, TypeError):
        return {}


def unit_shards(root, python, exclude=()):
    shards = []
    excluded = set(exclude)
    for rel in test_files(root):
        if rel in excluded:
            continue
        if rel == "tests/test_eval_score.py":
            # Default runs and CI execute only the five public classes, never touching custodian Leakage keys.
            shards.append((rel, [python, rel] + list(PUBLIC_EVAL_SCORE_CLASSES)))
            continue
        if rel in SPLIT_FILES:
            by_class = discover_test_methods(root, rel, python)
            if by_class:
                for cls, methods in sorted(by_class.items()):
                    key = rel + "::" + cls
                    chunks = CHUNK_CLASSES.get(key, 1)
                    if chunks > 1 and len(methods) > 1:
                        k = min(chunks, len(methods))
                        for idx in range(k):
                            bucket = methods[idx::k]
                            shards.append((
                                "%s[%d/%d]" % (key, idx + 1, k),
                                [python, rel] + ["%s.%s" % (cls, m) for m in bucket],
                            ))
                    else:
                        shards.append((key, [python, rel, cls]))
                continue
        shards.append((rel, [python, rel]))
    return shards


def link_files(root):
    out = subprocess.run(
        ["git", "ls-files", "*.md"],
        cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if out.returncode != 0:
        return []
    return [line for line in out.stdout.decode("utf-8", "replace").splitlines() if line]


def stage_shards(stage, root, python, scratch):
    """Shards of one stage as (name, argv); a stage whose script is missing gives none."""
    def present(rel):
        return os.path.exists(os.path.join(root, rel))

    if stage == "unit":
        return unit_shards(root, python)
    if stage == "fast":
        return unit_shards(root, python, exclude=SLOW_INTEGRATION_FILES)
    if stage == "ablate" and present("tests/e2e/ablate.py"):
        return [("ablate", [python, "tests/e2e/ablate.py"])]
    if stage == "audit" and present("tests/adversarial_audit.py"):
        return [("audit", [python, "tests/adversarial_audit.py", "--output", os.path.join(scratch, "adversarial.json")])]
    if stage == "links" and present("tests/check_links.py"):
        files = link_files(root)
        return [("links", [python, "tests/check_links.py"] + files)] if files else []
    if stage == "gate-diff" and present("hooks/tests/gate_diff.py"):
        expect = "hooks/tests/gate_diff_expected.json"
        return [
            ("gate-diff", [python, "hooks/tests/gate_diff.py", "--base", GATE_DIFF_BASE, "--expect", expect]),
            ("gate-diff-self-check", [python, "hooks/tests/gate_diff.py", "--self-check"]),
        ]
    return []


def read_timings(root):
    try:
        with open(os.path.join(root, TIMINGS), encoding="utf-8") as handle:
            data = json.load(handle)
        return {key: float(value) for key, value in data.items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def write_timings(root, seen, live_names=None):
    path = os.path.join(root, TIMINGS)
    merged = read_timings(root)
    if live_names is not None:
        live = set(live_names)
        merged = {key: value for key, value in merged.items() if key in live}
    merged.update(seen)
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as handle:
            json.dump(merged, handle, indent=1, sort_keys=True)
            handle.write("\n")
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def run_shard(name, argv, root, timeout):
    start = time.time()
    # A loaded machine must not trip the hooks' watchdog in tests (hooks/gate_run.py limit()).
    env = dict(os.environ)
    env.setdefault("LUCID_LAB_TEST_HOOK_SCALE", "3")
    # Own process group, so a timeout can kill the grandchildren too.
    proc = subprocess.Popen(
        argv, cwd=root, env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
    )
    try:
        stdout, _ = proc.communicate(timeout=timeout)
        code, output = proc.returncode, stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        stdout, _ = proc.communicate()
        code = -1
        output = (stdout or b"").decode("utf-8", "replace") + "\nTIMEOUT after %ds\n" % timeout
    return {"name": name, "code": code, "seconds": time.time() - start, "output": output}


def git_output(root, *args):
    """First line of a git command's output under `root`, or None when it fails."""
    out = subprocess.run(["git"] + list(args), cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    lines = out.stdout.decode("utf-8", "replace").splitlines()
    return lines[0].strip() if out.returncode == 0 and lines else None


def release_versions(root):
    """The version each release file names, by file; a file that cannot be read gives None."""
    versions = {}
    for rel, keys in MANIFEST_VERSIONS:
        try:
            with open(os.path.join(root, rel), encoding="utf-8") as handle:
                value = json.load(handle)
            for key in keys:
                value = value[key]
            versions[rel] = value
        except (OSError, ValueError, KeyError, TypeError):
            versions[rel] = None
    patterns = (("CITATION.cff", r"^version:\s*\"?([^\s\"#]+)"), ("CHANGELOG.md", r"^## \[(\d[^\]]*)\]"))
    for rel, pattern in patterns:
        try:
            with open(os.path.join(root, rel), encoding="utf-8") as handle:
                found = re.search(pattern, handle.read(), re.M)
            versions[rel] = found.group(1) if found else None
        except OSError:
            versions[rel] = None
    return versions


def release_checks(root, tag=None):
    """Return (version, tag, checks) for the tree under `root`; it never runs the suite.

    A tag of None means ask git whether HEAD carries one.
    """
    versions = release_versions(root)
    files = [rel for rel, _ in MANIFEST_VERSIONS] + ["CITATION.cff"]
    counts = {}
    for rel in files:
        counts[versions[rel]] = counts.get(versions[rel], 0) + 1
    version = max(counts, key=counts.get)
    odd = [rel for rel in files if versions[rel] != version]
    if version is None or odd:
        detail = "files that differ from the others: " + ", ".join(odd) if odd else "no version found"
        checks = [{"name": "versions-agree", "status": "fail", "detail": detail}]
    else:
        checks = [{"name": "versions-agree", "status": "pass",
                   "detail": "%d files name %s" % (len(files), version)}]
    heading = versions["CHANGELOG.md"]
    ok = version is not None and heading == version
    checks.append({"name": "changelog-heading", "status": "pass" if ok else "fail",
                   "detail": "CHANGELOG.md newest release heading is %s" % heading if ok
                   else "CHANGELOG.md newest release heading is %s, not %s" % (heading, version)})
    if tag is None:
        tag = git_output(root, "describe", "--exact-match", "--tags", "HEAD")
    if tag is None:
        checks.append({"name": "tag", "status": "not_checked", "detail": "no tag given and HEAD has none"})
    else:
        ok = version is not None and tag == "v" + version
        checks.append({"name": "tag", "status": "pass" if ok else "fail",
                       "detail": "tag %s" % tag if ok else "tag %s is not v%s" % (tag, version)})
    return version, tag, checks


def _run_release_cmd(argv, root, timeout, env_extra=None):
    """Run one release check subprocess; return (returncode_or_None_on_oserror, combined_output)."""
    env = dict(os.environ)
    env.setdefault("LUCID_LAB_TEST_HOOK_SCALE", "3")
    if env_extra:
        env.update(env_extra)
    try:
        proc = subprocess.run(
            argv, cwd=root, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
        )
        return proc.returncode, proc.stdout.decode("utf-8", "replace")
    except OSError as exc:
        return None, str(exc)
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        return -1, out + "\nTIMEOUT after %ds" % timeout


def _tail_line(output):
    lines = [line.strip() for line in (output or "").splitlines() if line.strip()]
    return lines[-1][:200] if lines else "no output"


def run_release_runtime_checks(root, python, scratch, timeout=1800, *, which=None, find_spec=None, run_cmd=None):
    """Run the five explicit release-gate runtime checks; missing tools yield status='skipped' (never silent pass)."""
    which = which or shutil.which
    find_spec = find_spec or importlib.util.find_spec
    run_cmd = run_cmd or _run_release_cmd
    checks = []

    # 1. h5py-tests
    if find_spec("h5py") is None:
        checks.append({"name": "h5py-tests", "status": "skipped", "detail": "h5py not installed"})
    else:
        steps = (
            ("H5adTest/H5adLayerTest",
             [python, "skills/data-contract-check/tests/test_data_contract_check.py", "-v", "H5adTest", "H5adLayerTest"],
             {"LL_REQUIRE_H5PY": "1"}),
            ("adversarial_audit --h5ad-only",
             [python, "tests/adversarial_audit.py", "--h5ad-only", "--output", os.path.join(scratch, "adversarial-h5ad.json")],
             None),
        )
        failure = None
        for label, argv, env_extra in steps:
            code, out = run_cmd(argv, root, timeout, env_extra)
            if code != 0 or (label == "H5adTest/H5adLayerTest" and "h5py is not installed" in out):
                failure = "%s failed (exit %s): %s" % (label, code, _tail_line(out))
                break
        checks.append({
            "name": "h5py-tests",
            "status": "fail" if failure else "pass",
            "detail": failure or "H5adTest/H5adLayerTest and adversarial_audit --h5ad-only passed",
        })

    # 2. opencode-node
    node_bin = which("node")
    if not node_bin:
        checks.append({"name": "opencode-node", "status": "skipped", "detail": "node not installed"})
    else:
        steps = (
            ("opencode/tests/gate.test.js", [node_bin, "--test", "opencode/tests/gate.test.js"], {"LUCID_LAB_PYTHON": python}),
            ("test_track_changes.py", [python, "skills/track-changes/tests/test_track_changes.py"], {"LL_REQUIRE_NODE": "1"}),
            ("test_journal.py", [python, "skills/track-changes/tests/test_journal.py"], {"LL_REQUIRE_NODE": "1"}),
        )
        status, detail = "pass", "opencode gate.test.js and node-backed report viewer tests passed"
        for label, argv, env_extra in steps:
            code, out = run_cmd(argv, root, timeout, env_extra)
            if code is None:
                status, detail = "skipped", "%s unavailable: %s" % (label, _tail_line(out))
                break
            if code != 0:
                status, detail = "fail", "%s failed (exit %s): %s" % (label, code, _tail_line(out))
                break
        checks.append({"name": "opencode-node", "status": status, "detail": detail})

    # 3. mycelium-core (ignore knowledge_map while present until Wave 3 removes it)
    pytest_cmd = None
    if find_spec("pytest") is not None:
        pytest_cmd = [python, "-m", "pytest", "-q"]
        if find_spec("xdist") is not None:
            pytest_cmd += ["-n", "auto", "--dist", "worksteal"]
    else:
        pytest_bin = which("pytest")
        if pytest_bin:
            pytest_cmd = [pytest_bin, "-q"]
    bash_bin = which("bash")
    if not pytest_cmd:
        checks.append({"name": "mycelium-core", "status": "skipped", "detail": "pytest not installed"})
    elif not bash_bin:
        checks.append({"name": "mycelium-core", "status": "skipped", "detail": "bash not installed"})
    else:
        pytest_argv = list(pytest_cmd) + ["skills/core/scripts"]
        if os.path.isdir(os.path.join(root, "skills", "core", "scripts", "knowledge_map")):
            pytest_argv.append("--ignore=skills/core/scripts/knowledge_map")
        steps = (
            ("pytest skills/core/scripts", pytest_argv, None),
            ("test_stop_hook.sh", [bash_bin, "skills/core/hooks/test_stop_hook.sh"], None),
            ("test_hooks_stress.sh", [bash_bin, "skills/core/hooks/test_hooks_stress.sh"], None),
            ("test_integration_stress.sh", [bash_bin, "skills/core/tests/test_integration_stress.sh"], None),
        )
        status, detail = "pass", "mycelium-core pytest and shell hook suites passed"
        for label, argv, env_extra in steps:
            code, out = run_cmd(argv, root, timeout, env_extra)
            if code is None:
                status, detail = "skipped", "%s unavailable: %s" % (label, _tail_line(out))
                break
            if code != 0:
                status, detail = "fail", "%s failed (exit %s): %s" % (label, code, _tail_line(out))
                break
        checks.append({"name": "mycelium-core", "status": status, "detail": detail})

    # 4. skill-audit-ratchet
    code, out = run_cmd(
        [python, "tests/skill_audit.py", "--root", root, "--format", "json", "--enforce-ratchet"],
        root, timeout, None,
    )
    if code == 0:
        detail = "skill_audit ratchet passed"
        try:
            totals = json.loads(out)["totals"]
            detail = "sprawl=%d orphans=%d dups=%d over_cap=%d weak_lead=%d" % (
                totals["sprawl"], totals["orphan_references"], totals["duplicate_sentences"],
                totals["over_cap"], totals["weak_leading_word"],
            )
        except (ValueError, KeyError, TypeError):
            pass
        checks.append({"name": "skill-audit-ratchet", "status": "pass", "detail": detail})
    else:
        checks.append({
            "name": "skill-audit-ratchet",
            "status": "fail",
            "detail": "skill_audit --enforce-ratchet failed (exit %s): %s" % (code, _tail_line(out)),
        })

    # 5. sphinx-docs
    sphinx_cmd = [python, "-m", "sphinx"] if find_spec("sphinx") is not None else (
        [which("sphinx-build")] if which("sphinx-build") else None
    )
    if not sphinx_cmd:
        checks.append({"name": "sphinx-docs", "status": "skipped", "detail": "sphinx-build not installed"})
    else:
        code, out = run_cmd(
            sphinx_cmd + ["-b", "html", "-W", "--keep-going", "-c", "docs", ".", os.path.join(scratch, "sphinx-html")],
            root, timeout, None,
        )
        if code is None:
            checks.append({"name": "sphinx-docs", "status": "skipped", "detail": "sphinx-build unavailable: %s" % _tail_line(out)})
        elif code == 0:
            checks.append({"name": "sphinx-docs", "status": "pass", "detail": "sphinx html build (-W) passed"})
        else:
            checks.append({"name": "sphinx-docs", "status": "fail", "detail": "sphinx build failed (exit %s): %s" % (code, _tail_line(out))})

    return checks


def release_verdict(root, tag, suite, extra_checks=None):
    """The verdict dict. `suite` is {"passed": n, "failed": n} or the string "skipped"."""
    version, tag, checks = release_checks(root, tag)
    if extra_checks:
        checks = list(checks) + list(extra_checks)
    skipped_checks = [check["name"] for check in checks if check["status"] == "skipped"]
    suite_ok = isinstance(suite, dict) and suite["failed"] == 0 and suite["passed"] > 0
    passed = suite_ok and all(check["status"] == "pass" for check in checks)
    return {
        "schema_version": 1,
        "kind": "release-verdict",
        "written_by": "tests/run_suite.py",
        "commit": git_output(root, "rev-parse", "HEAD"),
        "version": version,
        "tag": tag,
        "checks": checks,
        "skipped_checks": skipped_checks,
        "suite": suite,
        "verdict": "pass" if passed else "fail",
    }


def execute(shards, root, jobs, timeout, live_names=None):
    """Run the shards side by side, print the report, and return (results, failed)."""
    start = time.time()
    results = []
    jobs = max(1, jobs)
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [pool.submit(run_shard, name, cmd, root, timeout) for name, cmd in shards]
        for future in concurrent.futures.as_completed(futures):
            result = future.result()
            results.append(result)
            print("%-4s %7.1fs  %s" % ("ok" if result["code"] == 0 else "FAIL", result["seconds"], result["name"]))
            sys.stdout.flush()

    failed = sorted((r for r in results if r["code"] != 0), key=lambda r: r["name"])
    for result in failed:
        tail = result["output"].rstrip("\n").splitlines()[-TAIL_LINES:]
        print("\n--- %s (exit %s), last %d lines ---" % (result["name"], result["code"], len(tail)))
        print("\n".join(tail))
    write_timings(root, {r["name"]: round(r["seconds"], 2) for r in results if r["code"] == 0},
                  live_names=live_names)  # a crash is not a real duration
    print("\n%d shards, %d passed, %d failed, %.1fs wall (-j %d)" % (
        len(results), len(results) - len(failed), len(failed), time.time() - start, jobs))
    return results, failed


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the test suite in parallel.")
    parser.add_argument("command", nargs="?", choices=("release",),
                        help="release: run stage all, check the version and tag, write --verdict")
    parser.add_argument("--verdict", metavar="PATH", help="release: where to write the verdict JSON")
    parser.add_argument("--tag", help="release: the tag to check (default: the tag on HEAD)")
    parser.add_argument("--skip-suite", action="store_true",
                        help="release: skip the suite; the verdict then says suite skipped and cannot pass")
    parser.add_argument("--stage", choices=STAGES + ("all", "fast"), default=None)
    parser.add_argument("--fast", action="store_true",
                        help="shorthand for --stage fast (skip heavy >20s E2E/browser/Mycelium integration files)")
    parser.add_argument("--only", action="append", default=[], metavar="PATTERN",
                        help="keep shards whose name contains PATTERN (or matches it as a glob); repeatable")
    parser.add_argument("--list", action="store_true", help="print the shards and stop")
    parser.add_argument("-j", "--jobs", type=int, default=min(4, os.cpu_count() or 1))
    parser.add_argument("--timeout", type=int, default=1800, help="seconds per shard")
    parser.add_argument("--root", default=REPO, help="repo root (the tests use a temporary one)")
    args = parser.parse_args(argv)
    root = os.path.abspath(args.root)
    if args.fast and args.stage not in (None, "fast"):
        parser.error("--fast cannot be combined with --stage " + args.stage)
    stage_name = "fast" if args.fast else (args.stage or "all")
    if args.command == "release":
        if not args.verdict:
            parser.error("release needs --verdict PATH")
        if args.fast or stage_name == "fast":
            parser.error("release runs the whole suite, so --fast / --stage fast is not allowed")
        if args.only:
            parser.error("release runs the whole suite, so --only is not allowed")

    scratch = tempfile.mkdtemp(prefix="run_suite_")
    try:
        stages = STAGES if stage_name == "all" or args.command == "release" else (stage_name,)
        shards = []
        for stage in stages:
            shards += stage_shards(stage, root, sys.executable, scratch)
        live_names = None
        if not args.only:
            if stage_name == "all" or args.command == "release":
                live_names = {name for name, _ in shards}
            elif stage_name == "unit":
                live_names = {name for name, _ in shards} | NON_UNIT_SHARDS
        if args.only:
            shards = [
                shard for shard in shards
                if any(pat in shard[0] or fnmatch.fnmatch(shard[0], pat) for pat in args.only)
            ]
        if not shards and not (args.command == "release" and args.skip_suite):
            print("No shards match.")
            return 1

        timings = read_timings(root)
        shards.sort(key=lambda shard: -timings.get(shard[0], UNKNOWN_SECONDS))
        if args.list:
            for name, _ in shards:
                known = timings.get(name)
                print("%-8s %s" % ("%.1fs" % known if known is not None else "-", name))
            print("%d shards" % len(shards))
            print("%-8s %s" % ("-", "release (not in all): run_suite.py release --verdict PATH [--tag vX.Y.Z]"))
            return 0

        if args.command == "release":
            suite = "skipped"
            if args.skip_suite:
                extra_checks = [
                    {"name": name, "status": "skipped", "detail": "skipped (--skip-suite)"}
                    for name in RELEASE_RUNTIME_CHECK_NAMES
                ]
            else:
                results, failed = execute(shards, root, args.jobs, args.timeout, live_names=live_names)
                suite = {"passed": len(results) - len(failed), "failed": len(failed)}
                extra_checks = run_release_runtime_checks(root, sys.executable, scratch, timeout=args.timeout)
            verdict = release_verdict(root, args.tag, suite, extra_checks=extra_checks)
            with open(args.verdict, "w", encoding="utf-8") as handle:
                json.dump(verdict, handle, indent=1)
                handle.write("\n")
            for check in verdict["checks"]:
                print("%-20s %-12s %s" % (check["name"], check["status"], check["detail"]))
            if verdict["skipped_checks"]:
                print("skipped checks: " + ", ".join(verdict["skipped_checks"]))
            print("release verdict: %s (written to %s)" % (verdict["verdict"], args.verdict))
            return 0 if verdict["verdict"] == "pass" else 1

        results, failed = execute(shards, root, args.jobs, args.timeout, live_names=live_names)
        return 1 if failed else 0
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
