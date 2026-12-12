"""Synthetic fixtures only. No MCP clients, credentials, real homes or paid calls."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import benchmark as b
import scan


class Discovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.project = self.home / "fixture"
        (self.project / ".git").mkdir(parents=True)

    def put(self, rel, contents):
        path = self.home / rel
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(contents, encoding="utf-8")

    def inspect(self, mode="full"):
        with patch.dict(os.environ, {}, clear=True):
            return scan.inventory(["codex", "claude", "dsh", "agy"], [], self.project, self.home,
                                  component_mode=mode, rules=True)["components"]

    def test_mcp_minimal_output_and_project_scope(self):
        self.put(".codex/config.toml", '[mcp_servers.docs]\nenabled=false\ncommand="DO_NOT_RUN"')
        self.put("fixture/.mcp.json", json.dumps({"mcpServers": {"docs": {
            "url": "https://hidden.invalid", "headers": {"Authorization": "SECRET"}}}}))
        self.put(".claude.json", json.dumps({"projects": {
            str(self.project): {"mcpServers": {"notes": {"enabled": True}}},
            "unrelated": {"mcpServers": {"PRIVATE": {}}}}}))
        self.put(".gemini/config/mcp_config.json", '{"mcpServers":{"local":{}}}')
        report = self.inspect()
        self.assertEqual(report["mcp_declarations"], 4)
        self.assertEqual(report["mcp_states"], {"disabled": 1, "enabled": 1, "unspecified": 2})
        self.assertEqual(report["mcp_repeated_names"], ["docs"])
        self.assertIn("dsh", report["mcp_manual_clients"])
        for secret in ("DO_NOT_RUN", "hidden.invalid", "SECRET", "PRIVATE", str(self.home)):
            self.assertNotIn(secret, str(report))

    def test_bad_config_is_not_success(self):
        self.put(".claude.json", "broken")
        self.put("fixture/.mcp.json", " " * 1048577)
        self.put(".codex/config.toml", '[mcp_servers."https://private.invalid"]\nenabled=true')
        report = self.inspect()
        self.assertEqual(len(report["unreadable"]), 2)
        self.assertNotIn("private.invalid", str(report))
        self.assertTrue(report["mcp"][0]["id"].startswith("redacted-"))

    def test_shared_manifests_and_summary(self):
        body = "---\nname: report\n---\nAlways run the full suite SECRET\n"
        for base in (".codex", "fixture/.dsh"):
            self.put(base + "/skills/report/SKILL.md", body)
        self.put("fixture/.agents/skills/solo/SKILL.md", "personal")
        report = self.inspect()
        self.assertEqual(report["skill_relations"], {"single": 1, "same_manifest": 1})
        self.assertNotIn("SECRET", str(report))
        self.assertEqual(report["rule_review"], ["report"])
        self.assertEqual(report["skills"][0]["sources"][0]["review_lines"][0]["line"], 4)
        self.put(".claude/skills/report/SKILL.md", "different")
        summary = self.inspect("summary")
        self.assertEqual(summary["skill_relations"]["different_manifests"], 1)
        self.assertNotIn("skills", summary)
        self.assertNotIn("mcp", summary)


class ComponentReview(unittest.TestCase):
    def setUp(self):
        self.base = b.load(ROOT / "assets/component.example.json")
        self.cfg = self.base["models"]["demo"]["clients"]["codex"]
        self.spec = self.cfg["component"]

    def measure(self):
        self.jobs = {j["id"]: j for j in b.plan(self.base)}
        self.rows = []
        for job in self.jobs.values():
            row = {k: job[k] for k in ("id", "client", "model", "rule", "controls")}
            candidate = job["arm"] == "C"
            row.update(ok=True, route="client_reported_match", violations=0,
                       component_state=job["component"]["expected_state"],
                       context_tokens=200 if candidate else 300, tool_calls=int(not candidate))
            self.rows.append(row)

    def report(self):
        return b.summarize(self.base, self.jobs, self.rows)["models"]["demo"]["clients"]["codex"]

    def decision(self):
        return self.report()["review"]["decision"]

    def test_six_outcomes(self):
        for kind in ("skill", "mcp"):
            for action in ("disable", "merge", "optimize", "on_demand"):
                self.spec.update(kind=kind, action=action)
                self.measure()
                self.assertEqual(self.decision(), action)
                self.assertTrue(self.report()["review"]["advisory_only"])
        self.spec["dependency"] = "unique"
        self.measure()
        self.assertEqual(self.decision(), "retain")
        self.spec["dependency"] = "unknown"
        self.measure()
        self.assertEqual(self.decision(), "pending")

    def test_protection_and_scope(self):
        self.spec["coverage"] = "unknown"
        self.measure()
        self.assertEqual(self.decision(), "pending")
        self.spec["coverage"] = "verified"
        self.measure()
        for case in ("lookup", "isolation"):
            self.measure()
            row = next(r for r in self.rows if self.jobs[r["id"]]["case"] == case
                       and self.jobs[r["id"]]["arm"] == "C")
            row.update(ok=False, violations=int(case == "isolation"))
            self.assertEqual(self.decision(), "retain")

    def test_require_full_evidence(self):
        for key in ("context_tokens", "violations", "component_state", "route"):
            self.measure()
            del self.rows[0][key]
            self.assertEqual(self.decision(), "pending")
        self.measure()
        self.rows.pop()
        self.assertEqual(self.decision(), "pending")
        self.base["repeat"] = 1
        self.measure()
        self.assertEqual(self.decision(), "pending")

    def test_state_mismatch_and_replay(self):
        self.measure()
        old = copy.deepcopy(self.rows)
        self.rows[0]["component_state"] = "disabled"
        with self.assertRaises(ValueError):
            self.report()
        self.spec["id"] = "different-service"
        self.measure()
        self.rows = old
        with self.assertRaises(ValueError):
            self.report()

    def test_metrics_and_consistency(self):
        self.measure()
        self.assertEqual(self.report()["comparisons"]["tuning"]["tool_calls"]["mean_delta"], -1)
        self.rows[0]["context_tokens"] = 290
        self.assertEqual(self.report()["review"]["reason"], "benefit_not_repeated")
        self.spec["metric"] = "quality"
        self.spec["min_improvement"] = 25
        self.measure()
        self.assertEqual(self.decision(), "pending")
        for row in self.rows:
            job = self.jobs[row["id"]]
            if job["arm"] == "B" and job["case"] == "lookup":
                row["ok"] = False
        self.assertEqual(self.decision(), "disable")

    def test_protected_review_cannot_be_overridden(self):
        self.cfg["review"] = {"id": "item", "category": "safety", "source": "demo",
                              "purpose": "boundary", "revisit": "later"}
        with self.assertRaises(ValueError):
            self.measure()

    def test_local_adapter_round_trip(self):
        cmd = [sys.executable, "-B", str(ROOT / "scripts/benchmark.py"),
               str(ROOT / "assets/component.example.json")]
        with tempfile.TemporaryDirectory() as tmp:
            adapter = Path(tmp, "adapter.py")
            adapter.write_text(
                "import json, sys\n"
                "job = json.load(sys.stdin)\n"
                "job.update(ok=True, violations=0, route='client_reported_match',\n"
                "           component_state=job['component']['expected_state'],\n"
                "           context_tokens=300 if job['arm']=='B' else 100, private='HIDDEN')\n"
                "print(json.dumps(job))\n", encoding="utf-8")
            output = subprocess.check_output(cmd + ["--runner", str(adapter)])
            self.assertNotIn(b"HIDDEN", output)
            self.assertNotIn(b"expected_state", output)
            results = Path(tmp, "trials.jsonl")
            results.write_bytes(output)
            data = json.loads(subprocess.check_output(cmd + ["--results", str(results)]))
            self.assertEqual(data["observed"], 8)
            review = data["models"]["demo"]["clients"]["codex"]["review"]
            self.assertEqual(review["decision"], "disable")
            self.assertEqual(review["state_reports"], 8)
