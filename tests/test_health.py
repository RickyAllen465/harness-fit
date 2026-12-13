"""Offline checks for broken installations, cached variants and scoped observations."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import scan
import components


class Health(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.project = self.home / "fixture"
        self.project.mkdir()
        self.skills = self.home / ".codex/skills"

    def put(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")

    def inspect(self, **options):
        with patch.dict(os.environ, {}, clear=True):
            return scan.inventory(["codex"], [], self.project, self.home,
                                  component_mode="full", **options)["components"]

    def test_flattened_directories_and_repair(self):
        p = self.skills / "demo"
        self.put(p / "SKILL.md", "python skills/demo/scripts/search.py run\nSee data/table.csv")
        for d in ("data", "scripts"):
            self.put(p / d, "../../../lib/" + d)
        result = self.inspect()
        issues = result["dependency_issues"]
        self.assertEqual({i["entry"] for i in issues}, {"scripts", "data"})
        self.assertEqual({i["reason"] for i in issues}, {"expected_directory"})
        for d in ("data", "scripts"):
            (p / d).unlink()
        self.put(p / "scripts/search.py", "raise RuntimeError('never run')")
        self.put(p / "data/table.csv", "example")
        self.assertEqual(self.inspect()["dependency_issues"], [])

    def test_sibling_and_nonlocal_paths(self):
        self.put(self.skills / "cli/SKILL.md",
                 "node <SKILLS>/base/scripts/tool.mjs\nhttps://example.org/scripts/web.py\n"
                 "../scripts/private.py\nscripts/../../secrets.py\npython scripts/not_found.py")
        self.put(self.skills / "base/scripts/tool.mjs", "throw Error()")
        issues = self.inspect()["dependency_issues"]
        self.assertEqual([x["entry"] for x in issues], ["scripts/not_found.py"])
        self.assertEqual(issues[0]["line"], 5)

    def test_documentation_only(self):
        self.put(self.skills / "demo/SKILL.md",
                 "- **Example:** `scripts/rotate.py`\nA PDF task may justify a `scripts/task.py` helper.")
        self.assertEqual(self.inspect()["dependency_issues"], [])

    def test_broken_directory_link(self):
        self.put(self.skills / "demo/SKILL.md", "python scripts/run.py")
        try:
            (self.skills / "demo/scripts").symlink_to(self.home / "absent", target_is_directory=True)
        except OSError:
            self.skipTest("Symlink creation unavailable")
        self.assertEqual([i["reason"] for i in self.inspect()["dependency_issues"]], ["broken_link"])

    def test_layer_comparison_and_cli_signatures(self):
        for prefix, body in (("demo", "a"), (".system/demo", "b")):
            p = self.skills / prefix
            self.put(p / "SKILL.md", body + "\npython scripts/search.py")
            self.put(p / "scripts/search.py", 'p.add_argument("--query")')
        self.put(self.skills / ".system/demo/scripts/extra.py", 'p.add_argument("--extra")')
        self.put(self.home / ".codex/plugins/cache/org/pkg/1/skills/demo/SKILL.md", "c")
        r = self.inspect()
        self.assertEqual(r["skill_names"], 1)
        self.assertEqual(r["layers"]["system_names"], 1)
        self.assertIsNone(r["layers"]["cache_names"])
        self.assertTrue(r["layers"]["overlap"][0]["same_declared_options"])
        self.assertEqual(r["layers"]["overlap"][0]["extra_python_scripts"], 1)
        self.assertEqual(self.inspect(plugin_cache=True)["layers"]["cache_names"], 1)

    def test_launcher_is_not_liveness(self):
        self.put(self.home / ".codex/config.toml",
                 '[mcp_servers.demo]\ncommand="not-a-real-cli-17"\nargs=["PRIVATE"]\n'
                 '[mcp_servers.cloud]\nurl="https://PRIVATE.invalid"')
        report = self.inspect()
        states = {m["id"]: m["launcher"] for m in report["mcp"]}
        self.assertEqual(states, {"demo": "not_found", "cloud": "remote_unchecked"})
        self.assertNotIn("PRIVATE", str(report))

    def test_scoped_usage_and_health(self):
        record = {"client": "codex", "kind": "mcp", "id": "demo", "status": "unreachable",
                  "calls": 4, "failures": 1}
        payload = {"start": "2026-01-01", "end": "2026-01-02", "records": [record]}
        report = components.observations(payload, ["codex"])
        self.assertEqual(report["records"][0]["failure_rate"], 0.25)
        self.assertEqual(report["records"][0]["status"], "unreachable")
        unknown = dict(record, id="offline", calls=None, failures=None, status="visible")
        extra = dict(record, id="other", calls=6, failures=0, status="ok")
        totals = components.observations(dict(payload, records=[record, extra, unknown]), ["codex"])["totals"]
        self.assertEqual(totals[0]["failure_rate"], 0.1)
        self.assertEqual(totals[0]["measured"], 2)
        self.assertIsNone(components.observations(dict(payload, records=[unknown]), ["codex"])["totals"][0]["calls"])
        for changes in (dict(client="other"), dict(failures=5), dict(calls=True),
                        dict(prompt="PRIVATE"), dict(id="github_pat_hidden")):
            with self.assertRaises(ValueError):
                components.observations(dict(payload, records=[dict(record, **changes)]), ["codex"])
        with self.assertRaises(ValueError):
            components.observations(dict(payload, records=[record, record]), ["codex"])
        record.update(calls=0, failures=0)
        self.assertIsNone(components.observations(payload, ["codex"])["records"][0]["failure_rate"])
