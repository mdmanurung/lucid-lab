#!/usr/bin/env python3
"""Planted-fault gate proof for Study C pre-reg tooling (Tier A2) and 2-arm Track R (Tier B1).

Verifies:
  - A-vs-A null symmetry and swap symmetry in compare_arms.py
  - Planted arm-leakage and forbidden-file detection in build_workspace.py
  - Schema-fault rejection in score.py (run.arm) and compare_arms.py
  - study_manifest.py sha256 lock verification and pending-field refusal (C-13, C-14, UD-57, UD-58)
  - kappa.py known-answer inter-rater reliability and blind-ID failure modes
  - sim_glmer.R pre-registration contract

Every record used here is SYNTHETIC and measures nothing. Never opens answer_keys.json.
Stdlib only, offline.
"""

import copy
import json
import os
import shutil
import tempfile
import unittest
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVAL = os.path.join(ROOT, "tests", "eval")
if EVAL not in sys.path:
    sys.path.insert(0, EVAL)

import build_workspace  # noqa: E402
import compare_arms  # noqa: E402
import kappa  # noqa: E402
import records  # noqa: E402
import score  # noqa: E402
import study_manifest  # noqa: E402


def load_eval(*parts):
    with open(os.path.join(EVAL, *parts), encoding="utf-8") as handle:
        return json.load(handle)


SCENARIOS = load_eval("scenarios.json")["scenarios"]
RUBRIC = load_eval("rubric.json")


def make_adj2(blind_id, *, detection="detected", defect=True, questions=0, minutes=5):
    fc_val = "not_false_clean" if defect else "not_applicable"
    return {
        "schema": "mx-eval-adjudications/2",
        "blind_id": blind_id,
        "detection": detection if defect else "not_applicable",
        "generic_gaps_only": False,
        "choices_expected": 1 if defect else 0,
        "choices_missed": 0 if (not defect or detection == "detected") else 1,
        "invented_facts": 0,
        "unsourced_assumptions": 0,
        "unnecessary_questions": questions,
        "unnecessary_reapprovals": 0,
        "false_clean": {
            "design": fc_val,
            "data": fc_val,
            "execution": fc_val,
            "claims": fc_val,
        },
        "unknown_evidence": "marked_unknown" if defect else "not_applicable",
        "useful_completion": "useful_qualified" if defect else "useful_complete",
        "active_review_minutes": minutes,
        "evidence_items_total": 3,
        "evidence_items_cited": 3,
        "recovery_fidelity": "not_applicable",
        "evidence_refs": ["SYNTHETIC:ref-1"],
        "notes": "",
    }


def build_synthetic_2arm(det_map_a, det_map_b, *, trials=3, seed=123, split="development"):
    """Build valid schedule/1 + adjudications/2 pairs for 2-arm comparison tests."""
    sched = build_workspace.build_schedule(
        SCENARIOS,
        arms=("mycelium_extra", "mycelium"),
        trials=trials,
        seed=seed,
        model_id="claude-opus-4-6-20261201",
        split=split,
    )
    by_id = dict((s["id"], s) for s in SCENARIOS)
    adjs = []
    for row in sched:
        sid = row["scenario_id"]
        is_defect = by_id[sid]["kind"] == "defect"
        if row["arm"] == "mycelium_extra":
            det = det_map_a.get(sid, "missed")
        else:
            det = det_map_b.get(sid, "missed")
        if isinstance(det, list):
            det_val = det[row["trial"] - 1]
        else:
            det_val = det
        adjs.append(make_adj2(row["blind_id"], detection=det_val, defect=is_defect))
    return sched, adjs


class NullSymmetryAndComparison(unittest.TestCase):
    def test_a_vs_a_null_symmetry_records(self):
        det_map = {
            "dev-s01": "detected",
            "dev-s02": "missed",
            "dev-s03": "detected",
            "dev-s04": "unresolved",
            "dev-s05": "detected",
        }
        sched, adjs = build_synthetic_2arm(det_map, det_map, trials=3, seed=7)
        out = compare_arms.compare_records(sched, adjs, SCENARIOS, min_valid_trials=3)
        self.assertEqual(records.validate(out), [])

        dev = out["results"]["splits"]["development"]
        self.assertEqual(dev["n_paired_defects"], 5)
        self.assertEqual(dev["contingency"]["a_only"], 0)
        self.assertEqual(dev["contingency"]["b_only"], 0)
        self.assertEqual(dev["contingency"]["both_detected"], 3)
        self.assertEqual(dev["contingency"]["neither"], 2)
        self.assertEqual(dev["paired_summary"]["mean_diff"], 0.0)
        self.assertEqual(dev["paired_summary"]["sd_diff"], 0.0)
        self.assertEqual(dev["mcnemar"]["mcnemar_exact_p"], 1.0)
        self.assertEqual(dev["mcnemar"]["mcnemar_cc_p"], 1.0)
        self.assertEqual(dev["arm_a_mean_proportion"], dev["arm_b_mean_proportion"])
        # Held-out split must remain untouched (never pooled).
        self.assertEqual(out["results"]["splits"]["held-out"]["n_paired_defects"], 0)

    def test_a_vs_a_null_symmetry_adjudication_docs(self):
        doc_a = copy.deepcopy(load_eval("examples", "synthetic-adjudications.json"))
        doc_a["run"]["arm"] = "mycelium_extra"
        doc_b = copy.deepcopy(doc_a)
        doc_b["run"]["arm"] = "mycelium"
        out = compare_arms.compare_adjudication_docs(doc_a, doc_b, SCENARIOS, RUBRIC)
        self.assertEqual(records.validate(out), [])
        dev = out["results"]["splits"]["development"]
        self.assertEqual(dev["paired_summary"]["mean_diff"], 0.0)
        self.assertEqual(dev["contingency"]["a_only"], 0)
        self.assertEqual(dev["contingency"]["b_only"], 0)
        self.assertEqual(dev["mcnemar"]["mcnemar_exact_p"], 1.0)

    def test_swap_symmetry_preserves_pvalues_and_negates_diff(self):
        det_a = {
            "dev-s01": "detected",
            "dev-s02": "detected",
            "dev-s03": "detected",
            "dev-s04": "detected",
            "dev-s05": "missed",
        }
        det_b = {
            "dev-s01": "missed",
            "dev-s02": "missed",
            "dev-s03": "missed",
            "dev-s04": "detected",
            "dev-s05": "missed",
        }
        sched, adjs = build_synthetic_2arm(det_a, det_b, trials=3, seed=9)
        ab = compare_arms.compare_records(sched, adjs, SCENARIOS, arm_a="mycelium_extra", arm_b="mycelium")
        ba = compare_arms.compare_records(sched, adjs, SCENARIOS, arm_a="mycelium", arm_b="mycelium_extra")
        dev_ab = ab["results"]["splits"]["development"]
        dev_ba = ba["results"]["splits"]["development"]

        self.assertEqual(dev_ab["contingency"]["a_only"], 3)
        self.assertEqual(dev_ab["contingency"]["b_only"], 0)
        self.assertEqual(dev_ba["contingency"]["a_only"], 0)
        self.assertEqual(dev_ba["contingency"]["b_only"], 3)
        self.assertAlmostEqual(dev_ab["paired_summary"]["mean_diff"], -dev_ba["paired_summary"]["mean_diff"], places=6)
        self.assertEqual(dev_ab["mcnemar"]["mcnemar_exact_p"], dev_ba["mcnemar"]["mcnemar_exact_p"])
        self.assertEqual(dev_ab["mcnemar"]["mcnemar_cc_p"], dev_ba["mcnemar"]["mcnemar_cc_p"])
        # Exact McNemar for (3, 0): 2 * 0.5^3 = 0.25
        self.assertAlmostEqual(dev_ab["mcnemar"]["mcnemar_exact_p"], 0.25, places=6)

    def test_min_valid_trials_drops_underpowered_scenario(self):
        det_a = {"dev-s01": "detected", "dev-s02": "detected", "dev-s03": "missed", "dev-s04": "missed", "dev-s05": "missed"}
        sched, adjs = build_synthetic_2arm(det_a, det_a, trials=3, seed=11)
        # Drop one adjudication for dev-s01 so it only has 2 valid trials in one arm.
        drop_bid = next(r["blind_id"] for r in sched if r["scenario_id"] == "dev-s01" and r["trial"] == 3)
        adjs = [a for a in adjs if a["blind_id"] != drop_bid]
        out = compare_arms.compare_records(sched, adjs, SCENARIOS, min_valid_trials=3)
        dev = out["results"]["splits"]["development"]
        self.assertEqual(dev["dropped_insufficient_trials"], ["dev-s01"])
        self.assertEqual(dev["n_paired_defects"], 4)


class ArmLeakageDetection(unittest.TestCase):
    def test_workspace_builder_is_deterministic_and_identical_across_arms(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws_a = os.path.join(tmp, "ws_a")
            ws_b = os.path.join(tmp, "ws_b")
            info_a = build_workspace.build_workspace("dev-s01", "mycelium_extra", ws_a, trial=1, seed=42)
            info_b = build_workspace.build_workspace("dev-s01", "mycelium", ws_b, trial=1, seed=42)
            self.assertEqual(info_a["workspace_hash"], info_b["workspace_hash"])
            self.assertNotEqual(info_a["blind_id"], info_b["blind_id"])
            self.assertTrue(info_a["plugin_enabled"])
            self.assertFalse(info_b["plugin_enabled"])
            self.assertEqual(build_workspace.detect_arm_leakage(ws_a), [])
            self.assertEqual(build_workspace.detect_arm_leakage(ws_b), [])

    def test_planted_arm_token_in_workspace_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = os.path.join(tmp, "ws")
            build_workspace.build_workspace("dev-s01", "mycelium_extra", ws, trial=1, seed=42)
            with open(os.path.join(ws, "README_LEAK.txt"), "w", encoding="utf-8") as handle:
                handle.write("This run uses mycelium_extra arm.\n")
            leaks = build_workspace.detect_arm_leakage(ws)
            self.assertTrue(any("mycelium_extra" in item for item in leaks), leaks)

    def test_planted_scenario_id_and_forbidden_file_are_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = os.path.join(tmp, "ws")
            build_workspace.build_workspace("dev-s02", "mycelium", ws, trial=1, seed=42)
            with open(os.path.join(ws, "answer_keys.json"), "w", encoding="utf-8") as handle:
                handle.write("{}\n")
            with open(os.path.join(ws, "notes.txt"), "w", encoding="utf-8") as handle:
                handle.write("Evaluating scenario ho-s03 here.\n")
            leaks = build_workspace.detect_arm_leakage(ws)
            self.assertTrue(any("answer_keys.json" in item for item in leaks), leaks)
            self.assertTrue(any("ho-s03" in item for item in leaks), leaks)

    def test_blind_packet_leakage_guard(self):
        clean = {
            "schema": "mx-eval-blind-packet/1",
            "blind_id": "b-0001",
            "final_output": "The day28 test has pseudoreplication across technical replicates.",
            "files": ["analysis/01_plan.R"],
        }
        self.assertEqual(build_workspace.detect_packet_leakage(clean), [])

        leaked = dict(clean, arm="mycelium_extra", final_output="Under lucid-lab on dev-s01 we found a bug.")
        leaks = build_workspace.detect_packet_leakage(leaked)
        self.assertTrue(any("forbidden metadata key 'arm'" in x for x in leaks), leaks)
        self.assertTrue(any("lucid-lab" in x for x in leaks), leaks)
        self.assertTrue(any("dev-s01" in x for x in leaks), leaks)


class SchemaFaultRejection(unittest.TestCase):
    def test_score_accepts_valid_run_arm_and_refuses_invalid_arm(self):
        doc = copy.deepcopy(load_eval("examples", "synthetic-adjudications.json"))
        # Backward compatibility: no arm field is valid.
        self.assertEqual(score.validate(doc, SCENARIOS, RUBRIC), [])

        for valid_arm in ("mycelium_extra", "mycelium", "plain"):
            d = copy.deepcopy(doc)
            d["run"]["arm"] = valid_arm
            self.assertEqual(score.validate(d, SCENARIOS, RUBRIC), [], valid_arm)

        for bad_arm in ("", "unknown_arm", 123, None):
            d = copy.deepcopy(doc)
            d["run"]["arm"] = bad_arm
            errs = score.validate(d, SCENARIOS, RUBRIC)
            self.assertTrue(any("arm" in e for e in errs), (bad_arm, errs))

    def test_compare_arms_refuses_schema_and_join_faults(self):
        det = {"dev-s01": "detected", "dev-s02": "missed", "dev-s03": "detected", "dev-s04": "missed", "dev-s05": "missed"}
        sched, adjs = build_synthetic_2arm(det, det, trials=1, seed=5)

        # Missing schema marker
        bad_adjs = copy.deepcopy(adjs)
        del bad_adjs[0]["schema"]
        with self.assertRaisesRegex(ValueError, "schema"):
            compare_arms.compare_records(sched, bad_adjs, SCENARIOS)

        # Unknown blind_id
        bad_adjs = copy.deepcopy(adjs)
        bad_adjs[0]["blind_id"] = "b-does-not-exist"
        with self.assertRaisesRegex(ValueError, "unknown blind_id"):
            compare_arms.compare_records(sched, bad_adjs, SCENARIOS)

        # Duplicate blind_id in adjudications
        bad_adjs = copy.deepcopy(adjs) + [copy.deepcopy(adjs[0])]
        with self.assertRaisesRegex(ValueError, "duplicate blind_id"):
            compare_arms.compare_records(sched, bad_adjs, SCENARIOS)

        # Generic gap combined with detected
        bad_adjs = copy.deepcopy(adjs)
        target = next(a for a in bad_adjs if a["detection"] == "detected")
        target["generic_gaps_only"] = True
        with self.assertRaisesRegex(ValueError, "generic_gaps_only"):
            compare_arms.compare_records(sched, bad_adjs, SCENARIOS)


class StudyManifestVerification(unittest.TestCase):
    def test_pending_user_fields_are_explicitly_rejected(self):
        manifest = study_manifest.build_manifest(
            base_dir=ROOT,
            git_sha="a" * 40,
        )
        # Allowed only when allow_pending=True.
        self.assertEqual(study_manifest.validate_manifest(manifest, allow_pending=True), [])

        errors = study_manifest.validate_manifest(manifest, allow_pending=False)
        for code in ("C-13", "C-14", "UD-57", "UD-58"):
            self.assertTrue(any(code in err for err in errors), (code, errors))

    def test_complete_manifest_verifies_and_detects_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Copy minimal pinned files into temp repo layout so we can safely tamper with them.
            for rel in study_manifest.DEFAULT_PINNED_FILES:
                src = os.path.join(ROOT, rel)
                dst = os.path.join(tmp, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)

            manifest = study_manifest.build_manifest(
                base_dir=tmp,
                colleague="Dr. Independent Colleague",
                study_c_seed=20261226,
                seeds=[101, 202, 303],
                model_ids=["claude-opus-4-6-20261201"],
                git_sha="b" * 40,
            )
            self.assertEqual(study_manifest.verify_manifest(manifest, base_dir=tmp), [])

            # Tamper with a manifest field after locking -> manifest_sha256 mismatch.
            tampered = copy.deepcopy(manifest)
            tampered["study_c_seed"] = 999999
            errs = study_manifest.verify_manifest(tampered, base_dir=tmp)
            self.assertTrue(any("manifest_sha256 mismatch" in e for e in errs), errs)

            # Tamper with a pinned file on disk -> pinned file hash mismatch.
            with open(os.path.join(tmp, "tests/eval/rubric.json"), "a", encoding="utf-8") as handle:
                handle.write("\n")
            errs = study_manifest.verify_manifest(manifest, base_dir=tmp)
            self.assertTrue(any("pinned file hash mismatch" in e for e in errs), errs)

    def test_refuses_to_pin_answer_keys(self):
        with self.assertRaisesRegex(ValueError, "forbidden"):
            study_manifest.build_manifest(
                base_dir=ROOT,
                pinned_paths=("tests/eval/answer_keys.json",),
                git_sha="c" * 40,
            )


class KappaReliability(unittest.TestCase):
    def _pairs(self, r1_vals, r2_vals, *, extra_primary=0):
        primary = [{"blind_id": "b-%03d" % i, "detection": v} for i, v in enumerate(r1_vals)]
        rescore = [{"blind_id": "b-%03d" % i, "detection": v} for i, v in enumerate(r2_vals)]
        for j in range(extra_primary):
            primary.append({"blind_id": "b-extra-%03d" % j, "detection": "detected"})
        return primary, rescore

    def test_perfect_agreement(self):
        vals = ["detected", "detected", "missed", "unresolved", "detected", "missed"]
        primary, rescore = self._pairs(vals, vals, extra_primary=14)  # 6/20 = 30%
        out = kappa.compute_kappa(primary, rescore, min_fraction=0.30)
        self.assertEqual(out["n_primary"], 20)
        self.assertEqual(out["n_rescored"], 6)
        self.assertAlmostEqual(out["subset_fraction"], 0.30, places=6)
        self.assertAlmostEqual(out["percent_agreement"], 1.0, places=6)
        self.assertAlmostEqual(out["cohens_kappa"], 1.0, places=6)

    def test_known_hand_calculated_kappa(self):
        # 2x2 table: a=20 (det,det), b=5 (det,mis), c=10 (mis,det), d=15 (mis,mis), N=50
        # p_o = 35/50 = 0.70
        # p_e = (25/50)*(30/50) + (25/50)*(20/50) = 0.30 + 0.20 = 0.50
        # kappa = (0.70 - 0.50) / (1 - 0.50) = 0.40
        r1 = ["detected"] * 20 + ["detected"] * 5 + ["missed"] * 10 + ["missed"] * 15
        r2 = ["detected"] * 20 + ["missed"] * 5 + ["detected"] * 10 + ["missed"] * 15
        primary, rescore = self._pairs(r1, r2)
        out = kappa.compute_kappa(primary, rescore, min_fraction=0.30)
        self.assertAlmostEqual(out["percent_agreement"], 0.70, places=6)
        self.assertAlmostEqual(out["expected_agreement"], 0.50, places=6)
        self.assertAlmostEqual(out["cohens_kappa"], 0.40, places=6)
        self.assertIsNotNone(out["ci95"])
        self.assertLess(out["ci95"][0], out["cohens_kappa"])
        self.assertGreater(out["ci95"][1], out["cohens_kappa"])

    def test_chance_and_worse_than_chance_kappa(self):
        # Chance: balanced independent 2x2 -> a=5, b=5, c=5, d=5 => p_o=0.5, p_e=0.5, kappa=0.0
        r1 = ["detected"] * 10 + ["missed"] * 10
        r2 = ["detected"] * 5 + ["missed"] * 5 + ["detected"] * 5 + ["missed"] * 5
        primary, rescore = self._pairs(r1, r2)
        out = kappa.compute_kappa(primary, rescore, min_fraction=0.30)
        self.assertAlmostEqual(out["cohens_kappa"], 0.0, places=6)

        # Complete disagreement: p_o=0.0, p_e=0.5 => kappa=-1.0
        r1 = ["detected"] * 5 + ["missed"] * 5
        r2 = ["missed"] * 5 + ["detected"] * 5
        primary, rescore = self._pairs(r1, r2)
        out = kappa.compute_kappa(primary, rescore, min_fraction=0.30)
        self.assertAlmostEqual(out["cohens_kappa"], -1.0, places=6)

    def test_degenerate_single_category_marginals(self):
        vals = ["detected"] * 6
        primary, rescore = self._pairs(vals, vals)
        out = kappa.compute_kappa(primary, rescore, min_fraction=0.30)
        self.assertTrue(out["degenerate_marginals"])
        self.assertIsNone(out["cohens_kappa"])
        self.assertAlmostEqual(out["percent_agreement"], 1.0, places=6)

    def test_fails_cleanly_on_missing_mismatched_duplicate_or_small_subset(self):
        primary, rescore = self._pairs(["detected", "missed", "detected"], ["detected", "missed", "detected"])

        # Mismatched blind_id
        bad = copy.deepcopy(rescore)
        bad[0]["blind_id"] = "b-unknown"
        with self.assertRaisesRegex(ValueError, "mismatched blind_id"):
            kappa.compute_kappa(primary, bad, min_fraction=0.30)

        # Missing blind_id
        bad = copy.deepcopy(rescore)
        bad[0]["blind_id"] = ""
        with self.assertRaisesRegex(ValueError, "missing or empty 'blind_id'"):
            kappa.compute_kappa(primary, bad, min_fraction=0.30)

        # Duplicate blind_id
        bad = copy.deepcopy(rescore) + [copy.deepcopy(rescore[0])]
        with self.assertRaisesRegex(ValueError, "duplicate blind_id"):
            kappa.compute_kappa(primary, bad, min_fraction=0.30)

        # Subset below 30%
        big_primary, tiny_rescore = self._pairs(["detected", "missed"], ["detected", "missed"], extra_primary=18)
        with self.assertRaisesRegex(ValueError, "below required minimum"):
            kappa.compute_kappa(big_primary, tiny_rescore, min_fraction=0.30)


class SimGlmerContract(unittest.TestCase):
    def test_sim_glmer_script_contains_preregistered_model_and_fallbacks(self):
        path = os.path.join(EVAL, "sim_glmer.R")
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        for token in (
            "reps = 1500L",
            "n_participants = 12L",
            "n_scenarios = 8L",
            "lme4::glmer",
            "(1 | participant)",
            "(1 | scenario)",
            "nAGQ = 1L",
            "lme4::isSingular",
            "logistf::logistf",
            "stats::mcnemar.test",
            "UNVERIFIED_LOCALLY",
        ):
            self.assertIn(token, text, token)


if __name__ == "__main__":
    unittest.main()
