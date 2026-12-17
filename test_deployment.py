"""Verify requests and decisions through the public CLI."""
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parent
SAMPLE = ROOT / "demo.example.json"

class RehearsalTests(unittest.TestCase):
    def call(self, path=SAMPLE, *args):
        return subprocess.run(
            [sys.executable, "-B", str(ROOT / "deployment.py"), str(path), *args],
            text=True, capture_output=True, timeout=10,
        )

    def custom(self, **changes):
        plan = json.loads(SAMPLE.read_text())
        plan.update(changes)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.json"
            path.write_text(json.dumps(plan))
            return self.call(path, "--json")

    def test_rollback_confirms_front_door_is_blue(self):
        result = self.call(SAMPLE, "--json")
        out = json.loads(result.stdout)
        self.assertEqual((result.returncode, out["outcome"], out["active"]), (1, "rolled_back", "blue"))
        events = {event["step"]: event for event in out["events"] if "status" in event}
        self.assertEqual(events["green through front door"]["version"], "1.1.0")
        self.assertEqual(events["green after observation"]["status"], 503)
        self.assertEqual(events["verify rollback"]["version"], "1.0.0")

    def test_promote(self):
        result = self.custom(green_post_cutover_ready=True)
        out = json.loads(result.stdout)
        self.assertEqual((result.returncode, out["outcome"], out["active"]), (0, "promoted", "green"))
        self.assertEqual([e["color"] for e in out["events"] if e["step"] == "switch"], ["green"])

    def test_preflight_blocks_all_switches(self):
        result = self.custom(green_ready=False)
        out = json.loads(result.stdout)
        self.assertEqual((result.returncode, out["outcome"], out["active"]), (1, "blocked", "blue"))
        self.assertFalse(any(e["step"] == "switch" for e in out["events"]))
        self.assertEqual(out["events"][-1]["version"], "1.0.0")

    def test_public_service_failure_even_though_health_passes(self):
        result = self.custom(green_post_cutover_ready=True, green_serves=False)
        out = json.loads(result.stdout)
        self.assertEqual((result.returncode, out["outcome"]), (1, "rolled_back"))
        self.assertEqual([e["status"] for e in out["events"] if e["step"].startswith("green")], [503, 200])

    def test_text_has_both_switches(self):
        result = self.call()
        self.assertIn("switch: traffic → green", result.stdout)
        self.assertIn("switch: traffic → blue", result.stdout)

    def test_rejects_non_boolean_flag(self):
        result = self.custom(green_ready=1)
        self.assertEqual(result.returncode, 2)
        self.assertIn("booleans", result.stderr)

    def test_rejects_same_version(self):
        result = self.custom(green_version="1.0.0")
        self.assertEqual(result.returncode, 2)
        self.assertIn("versions must differ", result.stderr)

    def test_rejects_duplicate_config_key(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.json"
            path.write_text('{"green_ready":true,"green_ready":false}')
            result = self.call(path)
        self.assertEqual(result.returncode, 2)
        self.assertIn("duplicate key", result.stderr)

if __name__ == "__main__":
    unittest.main()
