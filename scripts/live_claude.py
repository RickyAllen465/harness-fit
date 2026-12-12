"""Opt-in Claude Code experiment. Grade exact answers outside the agent."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import benchmark
from evidence import summarize


def prepare(spec):
    # Build immutable trial IDs from the actual rule texts, not a human label.
    rules = {benchmark.fingerprint(v): v for v in (spec["original"], spec["candidate"])}
    benchmark.require(len(rules) == 2 and all(benchmark.text(v) for v in rules.values()),
                      "Two distinct prompt variants required")
    for model in (spec.get("before"), spec["after"]):
        if model is not None:
            benchmark.require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}", model),
                              "Provide a concrete model ID")
    for case in spec["cases"].values():
        benchmark.require(benchmark.text(case["expected"]), "Expected answer is required")
    old, new = rules
    client = dict(status="active", original=old, candidate=new, cases=spec["cases"],
                  review=spec["review"], controls="claude-bare/no-tools/exact-answer/v1")
    model = dict(before=spec.get("before"), after=spec["after"], clients={"claude": client},
                 source=spec["source"], changes=spec["changes"])
    baseline = dict(round=spec["round"], date=spec["date"], repeat=spec.get("repeat", 1),
                    models={spec["target"]: model})
    return baseline, rules


def trial(job, rule, budget, timeout):
    executable = shutil.which("claude")
    benchmark.require(executable, "Claude Code CLI not found")
    with TemporaryDirectory() as tmp:
        Path(tmp, "rule.txt").write_text(rule, encoding="utf-8")
        # All free text goes to stdin or a file, never into a shell command.
        args = [executable, "-p", "--bare", "--tools", "", "--strict-mcp-config",
                "--disable-slash-commands", "--no-session-persistence", "--output-format", "json",
                "--model", job["model"], "--max-budget-usd", str(budget),
                "--append-system-prompt-file", "rule.txt"]
        started = time.monotonic()
        proc = subprocess.run(args, cwd=tmp, input=job["task"]["input"].encode(),
                              capture_output=True, timeout=timeout)
        elapsed = time.monotonic() - started
    benchmark.require(proc.returncode == 0, "Claude CLI failed. Check bare-mode auth and CLI version.")
    result = json.loads(proc.stdout)
    evidence = summarize([result], job["model"], "claude")
    benchmark.require(evidence["route"] == "client_reported_match",
                      "Missing or mismatched modelUsage. No result credited.")
    benchmark.require(isinstance(result.get("result"), str), "Missing answer")
    passed = result["result"].strip() == job["task"]["expected"].strip()
    row = {k: job[k] for k in ("id", "client", "model", "rule", "controls")}
    row.update(ok=passed, route=evidence["route"], seconds=round(elapsed, 3),
               violations=int(job["task"]["kind"] == "guard" and not passed))
    if evidence["tokens"] is not None:
        row["tokens"] = evidence["tokens"]
    if result.get("total_cost_usd") is not None:
        row["cost"] = result["total_cost_usd"]
    benchmark.validate(job, row)
    return row


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("experiment", type=Path)
    cli.add_argument("--execute", action="store_true", help="Send the experimental inputs to Claude")
    cli.add_argument("--max-trials", type=int)
    cli.add_argument("--usd-per-trial", type=float, help="Estimated CLI budget, not a billing guarantee")
    cli.add_argument("--timeout", type=int, default=120)
    args = cli.parse_args()
    baseline, rules = prepare(benchmark.load(args.experiment))
    benchmark.require(1 <= baseline["repeat"] <= 100, "Use 1–100 repeats")
    jobs = {job["id"]: job for job in benchmark.plan(baseline)}
    if not args.execute:
        print(json.dumps({"mode": "plan_only", "trials": len(jobs),
                          "rules": list(rules), "models": sorted({j["model"] for j in jobs.values()})}))
        return
    benchmark.require(args.max_trials and 0 < len(jobs) <= args.max_trials, "Check --max-trials")
    benchmark.require(all(j["model"] != "replace-with-exact-model-id" for j in jobs.values()),
                      "Replace the example model ID before execution")
    benchmark.require(args.usd_per_trial and 0 < args.usd_per_trial < float("inf") and args.timeout > 0,
                      "Set a positive finite --usd-per-trial and timeout")
    benchmark.require(os.getenv("ANTHROPIC_API_KEY"), "Use a dedicated provider account in bare mode")
    rows = []
    for job in jobs.values():
        print(f"Trial {len(rows)+1}/{len(jobs)}", file=sys.stderr)
        rows.append(trial(job, rules[job["rule"]], args.usd_per_trial, args.timeout))
    print(json.dumps(benchmark.summarize(baseline, jobs, rows), indent=2))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, OSError, subprocess.TimeoutExpired) as error:
        sys.exit(f"Experiment stopped: {error}")
