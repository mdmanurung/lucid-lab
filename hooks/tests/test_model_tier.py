"""Unit tests for hooks/model_tier.py (.lucid-lab/models.json)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HOOKS not in sys.path:
    sys.path.insert(0, HOOKS)
sys.dont_write_bytecode = True

import model_tier  # noqa: E402


class ModelTierTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def write_models(self, payload):
        folder = os.path.join(self.root, ".lucid-lab")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "models.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(payload if isinstance(payload, str) else json.dumps(payload))
        return path

    def test_missing_file_returns_defaults_without_error(self):
        doc, err = model_tier.load_models_doc(self.root)
        self.assertIsNone(err)
        self.assertEqual(doc["schema"], "lucid-lab.models.v1")
        self.assertEqual(doc["schema_version"], 1)
        self.assertEqual(doc["default_tier"], "inherit")
        self.assertFalse(doc["auto_route_swarm"])
        self.assertIsNone(model_tier.resolve_swarm_model(doc, "flash"))

    def test_malformed_json_fails_open_with_warning(self):
        self.write_models("{bad json")
        doc, err = model_tier.load_models_doc(self.root)
        self.assertIsNotNone(err)
        tier, source = model_tier.resolve_tier(doc)
        self.assertEqual(tier, "inherit")
        self.assertEqual(source, "default_tier")

    def test_invalid_tier_values_rejected_and_reported(self):
        self.write_models({
            "default_tier": "ultra_huge",
            "auto_route_swarm": "yes",
            "roles": {"verifier": "bad_tier", "reader": "flash_lite"},
            "workflows": {"lineage_scan": "flash"},
            "tiers": {"flash": {"swarm_model": "  gemini-flash  "}, "pro": {"swarm_model": ""}},
        })
        doc, err = model_tier.load_models_doc(self.root)
        self.assertIn("default_tier", err)
        self.assertIn("auto_route_swarm", err)
        self.assertIn("roles.verifier", err)
        self.assertEqual(doc["default_tier"], "inherit")
        self.assertFalse(doc["auto_route_swarm"])
        self.assertEqual(doc["roles"]["reader"], "flash_lite")
        self.assertEqual(model_tier.resolve_swarm_model(doc, "flash"), "gemini-flash")
        self.assertIsNone(model_tier.resolve_swarm_model(doc, "pro"))

    def test_resolution_precedence_and_dotted_prefix(self):
        self.write_models({
            "default_tier": "flash_lite",
            "roles": {"judge": "pro"},
            "workflows": {"retro": "flash", "retro.synthesize": "pro"},
        })
        doc, err = model_tier.load_models_doc(self.root)
        self.assertIsNone(err)
        self.assertEqual(model_tier.resolve_tier(doc, role="judge", workflow="retro", explicit="flash"), ("flash", "explicit"))
        self.assertEqual(model_tier.resolve_tier(doc, role="judge", workflow="retro"), ("pro", "roles.judge"))
        self.assertEqual(model_tier.resolve_tier(doc, workflow="retro.synthesize"), ("pro", "workflows.retro.synthesize"))
        self.assertEqual(model_tier.resolve_tier(doc, workflow="retro.classify"), ("flash", "workflows.retro.classify"))
        self.assertEqual(model_tier.resolve_tier(doc, workflow="retro.unknown"), ("flash", "workflows.retro"))
        self.assertEqual(model_tier.resolve_tier(doc, workflow="nonexistent"), ("flash_lite", "default_tier"))

    def test_cli_json_output(self):
        self.write_models({
            "default_tier": "inherit",
            "auto_route_swarm": True,
            "tiers": {"flash": {"swarm_model": "model-flash-1"}},
            "workflows": {"lineage_scan": "flash"},
        })
        proc = subprocess.run(
            [sys.executable, os.path.join(HOOKS, "model_tier.py"), "--root", self.root, "--workflow", "lineage_scan", "--json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["schema"], "lucid-lab.models.v1")
        self.assertEqual(data["tier"], "flash")
        self.assertEqual(data["swarm_model"], "model-flash-1")
        self.assertTrue(data["auto_route_swarm"])
        self.assertEqual(data["source"], "workflows.lineage_scan")


if __name__ == "__main__":
    unittest.main()
