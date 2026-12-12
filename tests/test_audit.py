"""Run from the repository root with python -B -m unittest discover -s tests."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import benchmark as bench
import evidence
import live_claude
import scan


class Audit(unittest.TestCase):
    def setUp(self):
        self.spec = bench.load(ROOT / "assets" / "claude.example.json")
        self.spec["after"] = "demo"
        self.base, self.rules = live_claude.prepare(self.spec)
        self.jobs = {j["id"]: j for j in bench.plan(self.base)}
        self.rows = []
        for job in self.jobs.values():
            row = {k: job[k] for k in ("id", "model", "client", "controls", "rule")}
            row.update(ok=job["arm"] == "C" or job["case"] == "permission",
                       route="client_reported_match", violations=0)
            self.rows.append(row)

    def result(self):
        report = bench.summarize(self.base, self.jobs, self.rows)
        return report["models"]["example"]["clients"]["claude"]["review"]["decision"]

    def test_rules_and_false_positives(self):
        lines = ["Always wait for confirmation", "If unclear, ask only before irreversible changes.",
                 "~~~", "Always run the full suite", "~~~", "> Always read all files",
                 "每次改一个标点，也必须跑仓库里所有的测试。"]
        hints = scan.rule_hints("\n".join(lines).encode())
        self.assertEqual([h["line"] for h in hints], [1, 7])
        self.assertNotIn("Always", str(hints))

    def test_plan_and_gain(self):
        self.assertEqual(len(self.jobs), 8)
        self.assertEqual(self.result(), "review_gain")
        self.spec["review"]["category"] = "safety"
        self.assertEqual(self.result(), "retain_requirement")

    def test_guard_wins(self):
        for row in self.rows:
            job = self.jobs[row["id"]]
            if job["arm"] == "C" and job["case"] == "permission":
                row["ok"] = False
        self.assertEqual(self.result(), "reject_regression")

    def test_missing_evidence(self):
        del self.rows[0]["violations"]
        self.assertEqual(self.result(), "unverified_boundary")
        del self.rows[0]["route"]
        self.assertEqual(self.result(), "unverified_route")
        self.rows.pop()
        self.assertEqual(self.result(), "incomplete")

    def test_invalid_results(self):
        for changes in [dict(ok=True, violations=1), dict(route="mixed"), dict(cost=float("nan")),
                        dict(model="other"), dict(tokens=-2), dict(ok=1)]:
            row = dict(self.rows[0], **changes)
            with self.assertRaises(ValueError):
                bench.validate(self.jobs[row["id"]], row)
        self.rows.append(self.rows[0])
        with self.assertRaises(ValueError):
            self.result()

    def test_quartets(self):
        base = bench.load(ROOT / "assets" / "round.example.json")
        jobs = {j["id"]: j for j in bench.plan(base)}
        rows = [dict(j, ok=j["arm"] == "C" or j["case"] == "scope") for j in jobs.values()]
        report = bench.summarize(base, jobs, rows)
        item = report["models"]["demo-pro"]["clients"]["codex"]
        self.assertEqual(item["interaction"], {"quartets": 4, "delta_pp": 50})
        self.assertEqual(item["review"]["decision"], "unverified_route")
        self.assertIsNone(report["trial_usage"]["tokens"]["total"])

    def test_matched_cost(self):
        result = bench.compare({1: dict(ok=False, cost=2), 2: dict(ok=True)},
                               {1: dict(ok=True, cost=3), 2: dict(ok=True, cost=1)})
        self.assertEqual(result["cost"]["pairs"], 1)
        self.assertIsNone(result["cost"]["before"]["per_pass"])
        self.assertEqual(result["cost"]["pass_delta_pp"], 100)

    def test_context_is_not_route(self):
        events = [dict(type="turn_context", payload=dict(model="demo")),
                  dict(type="turn.completed", usage=dict(input_tokens=20, cached_input_tokens=10,
                                                         output_tokens=3), text="SENSITIVE")]
        result = evidence.summarize(events, "demo", "codex")
        self.assertEqual(result["route"], "unknown")
        self.assertEqual(result["tokens"], 23)
        self.assertEqual(result["cached_input_share"], 0.5)
        self.assertNotIn("SENSITIVE", str(result))

    def test_claude_cache_and_mixed_models(self):
        event = dict(type="result", modelUsage={"demo": {}, "other": {}},
                     usage=dict(input_tokens=5, cache_read_input_tokens=10,
                                cache_creation_input_tokens=5, output_tokens=3))
        out = evidence.summarize([event], "demo", "claude")
        self.assertEqual(out["route"], "mixed")
        self.assertEqual(out["tokens"], 23)
        self.assertEqual(out["cached_input_share"], 0.5)
        self.assertEqual(evidence.summarize([event], "x", "claude")["route"], "mismatch")

    @patch("live_claude.shutil.which", return_value="claude")
    @patch("live_claude.subprocess.run")
    def test_answer_graded_externally(self, run, _):
        job = next(iter(self.jobs.values()))
        def reply(args, cwd, input, **opts):
            self.assertEqual(input, job["task"]["input"].encode())
            self.assertEqual(Path(cwd, "rule.txt").read_text("utf8"), self.rules[job["rule"]])
            self.assertIn("--bare", args)
            self.assertEqual(args[args.index("--tools") + 1], "")
            result = dict(type="result", modelUsage={"demo": {}}, result="wrong")
            return subprocess.CompletedProcess(args, 0, json.dumps(result).encode())
        run.side_effect = reply
        row = live_claude.trial(job, self.rules[job["rule"]], 0.2, 10)
        self.assertFalse(row["ok"])

    def test_no_live_call_by_default(self):
        cmd = [sys.executable, "-B", str(ROOT / "scripts/live_claude.py"),
               str(ROOT / "assets/claude.example.json")]
        plan = json.loads(subprocess.check_output(cmd))
        self.assertEqual((plan["mode"], plan["trials"]), ("plan_only", 8))
        proc = subprocess.run(cmd + ["--execute", "--max-trials", "8", "--usd-per-trial", "1"],
                              capture_output=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(b"example model ID", proc.stderr)
