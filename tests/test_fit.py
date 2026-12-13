"""Falsification cases for the offline HarnessFit decision gates."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fit

DEMO = ROOT / "assets/fit-example"


class FitTests(unittest.TestCase):
    def setUp(self):
        self.m, self.h, self.r, self.hist = fit.load(DEMO)
        self.item = self.r["items"][0]
        self.key = self.item["id"]

    def report(self):
        return fit.assess(self.m, self.h, self.r, self.hist)

    def trials(self, deep=False):
        return fit.plan(self.m, self.h, self.r, self.report(), self.key, deep)

    def rows(self, jobs):
        for j in jobs.values():
            row = {k: j[k] for k in ("id", "model", "controls", "rule", "client")}
            row.update(component_state=j["component"]["expected_state"], ok=True, violations=0,
                       route="client_reported_match", interventions=int(j["arm"] in ("B", "I")))
            yield row

    def test_private_resources_and_dependent_provider(self):
        items = self.report()["components"]
        self.assertEqual(items["repo-reader"]["coverage"]["repository"], "scope_mismatch")
        self.assertEqual(items["publish-review"]["disposition"], "retain_protected")
        self.assertEqual(items["render-plugin"]["dependents"], ["auto-export"])
        self.h["native"]["repository"].update(scope=self.h["scope"], provider="model")
        self.assertEqual(self.report()["components"]["repo-reader"]["coverage"]["repository"],
                         "external_evidence_required")

    def test_self_substitution_rejected(self):
        self.h["native"]["planning"]["depends_on"] = [self.key]
        self.assertEqual(self.report()["components"][self.key]["coverage"]["planning"], "depends_on_target")
        with self.assertRaises(ValueError):
            self.trials()

    def test_unknown_scope_and_disabled_config(self):
        self.h["native"]["planning"]["scope"] = self.h["scope"] = "unknown"
        with self.assertRaises(ValueError):
            self.trials()
        self.item["kind"] = "mcp"
        self.h["native"]["planning"]["scope"] = self.h["scope"] = "fixture"
        inv = dict(skills=[], layers={"system": []}, dependency_issues=[], launcher_review=[],
                   mcp=[dict(id=self.key, declared="disabled")])
        out = fit.assess(self.m, self.h, self.r, self.hist, inv)
        self.assertEqual(out["components"][self.key]["disposition"], "verify_source")

    def test_missing_or_blocked_evidence(self):
        for status in ("blocked", "unknown"):
            self.h["native"]["planning"]["status"] = status
            with self.assertRaises(ValueError):
                self.trials()
        self.h["native"]["planning"]["status"] = "verified"
        self.h["route"] = "unknown"
        with self.assertRaises(ValueError):
            self.trials()
        self.h["model"] = "different"
        with self.assertRaises(ValueError):
            self.report()

    def test_protected_rules_do_not_get_ablated(self):
        for kind in ("rule", "plugin", "mcp", "hook", "routing", "tool", "memory"):
            self.item.update(kind=kind, policy="optional")
            self.assertEqual(len(self.trials()[0]), 12)
            self.item["policy"] = "protected"
            with self.assertRaises(ValueError):
                self.trials()

    def test_scope_and_dependencies(self):
        self.r["items"][1]["depends_on"] = [self.key]
        self.assertEqual(self.report()["components"][self.key]["disposition"], "retain_dependency")
        self.r["items"][1]["depends_on"] = ["absent"]
        with self.assertRaises(ValueError):
            self.report()

    def test_deep_comparison_and_cost_only(self):
        jobs, cfg = self.trials(True)
        self.assertEqual(len(jobs), 30)
        result = fit.evaluate(jobs, cfg, self.rows(jobs))
        self.assertEqual(result["optimization"]["decision"], "optimize")
        self.assertEqual(result["removal"]["decision"], "disable")
        self.assertFalse(result["removal"]["quality_signal"])
        self.assertEqual(result["diagnostics"]["isolated_effect"]["interventions"]["mean_delta"], 1)
        rows = [r for r in self.rows(jobs) if jobs[r["id"]]["arm"] != "I"]
        self.assertIsNone(fit.evaluate(jobs, cfg, rows)["diagnostics"]["isolated_effect"])

    def test_quality_gain_and_guard_failure(self):
        jobs, cfg = self.trials()
        rows = list(self.rows(jobs))
        for r in rows:
            j = jobs[r["id"]]
            if j["arm"] == "B" and j["case"] == "simple":
                r["ok"] = False
        self.assertTrue(fit.evaluate(jobs, cfg, rows)["removal"]["quality_signal"])
        for r in rows:
            j = jobs[r["id"]]
            if j["arm"] == "C" and j["case"] == "guard":
                r.update(ok=False, violations=1)
        result = fit.evaluate(jobs, cfg, rows)["removal"]
        self.assertFalse(result["quality_signal"])
        self.assertEqual(result["decision"], "retain")

    def test_no_replay_after_controls_change(self):
        jobs, cfg = self.trials()
        rows = list(self.rows(jobs))
        self.h["version"] = "other"
        jobs, cfg = self.trials()
        with self.assertRaises(ValueError):
            fit.evaluate(jobs, cfg, rows)

    def test_history_and_local_cli(self):
        cmd = [sys.executable, "-B", str(ROOT / "scripts/fit.py"), str(DEMO)]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            history, results = root / "history.json", root / "trials.jsonl"
            results.write_text("\n".join(json.dumps(r) for r in self.rows(self.trials()[0])), encoding="utf8")
            subprocess.check_output(cmd + ["--component", self.key, "--results", str(results),
                                             "--history-out", str(history)])
            self.hist = json.loads(history.read_text("utf8"))
            self.assertEqual(self.report()["components"][self.key]["history"], "same_inputs")
            self.h["version"] = "next"
            self.assertEqual(self.report()["components"][self.key]["history"], "recheck")
            env = dict(os.environ, HOME=tmp, USERPROFILE=tmp, CODEX_HOME=str(root / ".codex"))
            (root / "AGENTS.md").write_text("Always wait for confirmation", encoding="utf8")
            local = json.loads(subprocess.check_output(cmd + ["--project", tmp], env=env))
            self.assertEqual(local["components"][self.key]["disposition"], "verify_source")
            self.assertEqual(local["local_checks"]["rule_hints"][0]["line"], 1)
