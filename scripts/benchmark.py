"""Offline release comparison. JSON baseline, JSONL trials, optional trusted local adapter."""
import argparse
from collections import Counter
from datetime import date
import hashlib
import json
import math
from pathlib import Path
from statistics import mean
import subprocess
import sys

METRICS = ("seconds", "tokens", "cost", "interventions", "violations")
VARIANTS = {"A": ("before", "original"), "B": ("after", "original"),
            "C": ("after", "candidate"), "D": ("before", "candidate")}
PAIRS = {"upgrade": "AB", "tuning": "BC", "old_tuning": "AD", "upgrade_tuned": "DC"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def fingerprint(value):
    data = json.dumps(value, sort_keys=True, allow_nan=False).encode()
    return hashlib.sha256(data).hexdigest()[:24]


def groups(baseline):
    require(text(baseline["round"]) and baseline["models"], "Missing release round or models")
    date.fromisoformat(baseline["date"])
    for key, model in baseline["models"].items():
        require(text(key) and text(model["after"]) and model["clients"], "Missing target or clients")
        require(text(model["source"]) and isinstance(model["changes"], list) and
                model["changes"] and all(map(text, model["changes"])), "Missing release evidence")
        before = model.get("before")
        require(before is None or (text(before) and before != model["after"]),
                "Use distinct snapshot labels, or null for an unavailable baseline")
        for client, cfg in model["clients"].items():
            require(text(client) and cfg["status"] in ("active", "pending", "blocked", "excluded"),
                    "Invalid client or applicability")
            for name, state in cfg.get("findings", {}).items():
                require(text(name) and state in ("confirmed", "pending", "resolved"), "Invalid finding")
            if "review" in cfg:
                review = cfg["review"]
                require(review["category"] in ("workaround", "preference", "project", "safety")
                        and all(text(review[k]) for k in ("id", "purpose", "source", "revisit")),
                        "Describe the rule, its purpose, source and trigger for review")
            yield key, model, client, cfg


def plan(baseline):
    repeats = baseline.get("repeat", 1)
    require(type(repeats) is int and repeats > 0, "repeat must be a positive integer")
    for key, model, client, cfg in groups(baseline):
        if cfg["status"] != "active" or not cfg.get("cases"):
            continue
        require(all(text(cfg[k]) for k in ("controls", "original", "candidate")) and
                cfg["original"] != cfg["candidate"], "Define controls and distinct rule snapshots")
        cases = cfg["cases"]
        require({c["kind"] for c in cases.values()} == {"gain", "guard"}, "Need gain and guard cases")
        for name, case in cases.items():
            require(text(name) and text(case["input"]) and text(case["accept"]), "Missing test rubric")
            for n in range(1, repeats + 1):
                arms = "ABCD" if model.get("before") else "BC"
                for arm in (arms if n % 2 else arms[::-1]):
                    version, rule = VARIANTS[arm]
                    job = {"round": baseline["round"], "date": baseline["date"], "target": key,
                           "client": client, "model": model[version], "rule": cfg[rule],
                           "controls": cfg["controls"], "arm": arm, "case": name,
                           "task": case, "trial": n}
                    yield dict(job, id=fingerprint(job))


def validate(job, row):
    require(row["id"] == job["id"], "Unexpected trial ID")
    for field in ("client", "model", "rule", "controls"):
        require(row[field] == job[field], f"Unmatched {field} for {job['id']}")
    require(type(row["ok"]) is bool, "ok must be boolean")
    for metric in METRICS:
        if metric in row:
            v = row[metric]
            require(type(v) in (int, float) and math.isfinite(v) and v >= 0, f"Invalid {metric}")
            if metric in ("tokens", "interventions", "violations"):
                require(type(v) is int, f"{metric} must be a count")
    require(not row["ok"] or not row.get("violations"), "A violation cannot be a pass")
    require(row.get("route", "unknown") in ("unknown", "client_reported_match"),
            "Separate mismatched or mixed routes from the benchmark")
    return {k: row[k] for k in ("ok", "route", *METRICS) if k in row}


def compare(left, right):
    matched = sorted(left.keys() & right.keys())
    if not matched:
        return {"pairs": 0, "pass_delta_pp": None}
    def change(metric, keys):
        return mean(right[k][metric] - left[k][metric] for k in keys)
    result = {"pairs": len(matched), "pass_delta_pp": round(100 * change("ok", matched), 2),
              "regressions": [list(k) for k in matched if left[k]["ok"] and not right[k]["ok"]]}
    for metric in METRICS:
        keys = [k for k in matched if metric in left[k] and metric in right[k]]
        if keys:
            result[metric] = {"pairs": len(keys), "mean_delta": round(change(metric, keys), 6)}
            if metric in ("tokens", "cost", "seconds"):
                # Keep quality and resource use on the exact same subset of trials.
                result[metric]["pass_delta_pp"] = round(100 * change("ok", keys), 2)
                for label, arm in (("before", left), ("after", right)):
                    total = sum(arm[k][metric] for k in keys)
                    passed = sum(arm[k]["ok"] for k in keys)
                    result[metric][label] = {"total": total, "passed": passed,
                                             "per_pass": round(total / passed, 6) if passed else None}
    return result


def review_change(cfg, arms, repeats):
    """Advisory only. A favorable metric can never waive a protected requirement."""
    before, after = arms["B"], arms["C"]
    result = {}
    for kind in ("gain", "guard"):
        def subset(data):
            return {k: v for k, v in data.items() if cfg["cases"][k[0]]["kind"] == kind}
        result[kind] = compare(subset(before), subset(after))
    expected = len(cfg["cases"]) * repeats
    measured = list(before.values()) + list(after.values())
    result["expected_pairs"] = expected
    result["route_reports"] = sum(r.get("route") == "client_reported_match" for r in measured)
    if any(r.get("violations") or (not r["ok"] and cfg["cases"][k[0]]["kind"] == "guard")
           for k, r in after.items()) or result["gain"].get("regressions"):
        state = "reject_regression"
    elif not cfg.get("review"):
        state = "needs_rule_context"
    elif cfg["review"]["category"] != "workaround":
        state = "retain_requirement"
    elif len(before) != expected or len(after) != expected:
        state = "incomplete"
    elif result["route_reports"] != len(measured):
        state = "unverified_route"
    elif any("violations" not in r for r in measured):
        state = "unverified_boundary"
    elif repeats < 2:
        state = "repeat_needed"
    elif result["gain"]["pass_delta_pp"] > 0:
        state = "review_gain"
    else:
        state = "no_quality_gain"
    result["decision"] = state
    return result


def summarize(baseline, jobs, observations, previous=None):
    rows = {}
    for row in observations:
        uid = row["id"]
        require(uid in jobs and uid not in rows, f"Unexpected or duplicate trial {uid}")
        rows[uid] = validate(jobs[uid], row)
    report = {"round": baseline["round"], "date": baseline["date"], "models": {},
              "expected": len(jobs), "observed": len(rows), "missing": sorted(jobs.keys() - rows.keys())}
    scopes, findings = Counter(), Counter()
    old_models = previous["models"] if previous else {}
    if previous:
        report["compared_with"] = {"round": previous["round"], "date": previous["date"]}
        report["unreviewed_scopes"] = [
            [key, client] for key, old in old_models.items() for client in old["clients"]
            if client not in baseline["models"].get(key, {}).get("clients", {})]
    for key, model, client, cfg in groups(baseline):
        entry = report["models"].setdefault(key, {
            "before": model.get("before"), "after": model["after"], "changes": model["changes"],
            "source": model["source"], "clients": {}})
        states = cfg.get("findings", {})
        item = {"status": cfg["status"], "findings": states}
        if "review" in cfg:
            item["rule"] = {k: cfg["review"][k] for k in ("id", "category", "purpose", "source", "revisit")}
        entry["clients"][client] = item
        scopes[cfg["status"]] += 1
        if cfg["status"] != "excluded":
            findings.update(states.values())
        old = old_models.get(key, {}).get("clients", {}).get(client)
        if old:
            prev = old["findings"]
            item["history"] = {"new": sorted(states.keys() - prev.keys()),
                               "unreviewed": sorted(prev.keys() - states.keys()),
                               "changed": {k: [prev[k], states[k]] for k in sorted(prev.keys() & states.keys())
                                           if prev[k] != states[k]}}
        selected = [j for j in jobs.values() if j["target"] == key and j["client"] == client]
        if not selected:
            continue
        arms = {a: {} for a in VARIANTS}
        for j in selected:
            if j["id"] in rows:
                arms[j["arm"]][j["case"], j["trial"]] = rows[j["id"]]
        item["expected"] = len(selected)
        item["observed"] = sum(map(len, arms.values()))
        item["suite"] = fingerprint([cfg["controls"], cfg["cases"], baseline.get("repeat", 1)])
        item["rule_ids"] = {k: fingerprint(cfg[k]) for k in ("original", "candidate")}
        item["arms"] = {a: {"n": len(data), "passed": sum(r["ok"] for r in data.values()),
                            "pass_pct": round(100 * mean(r["ok"] for r in data.values()), 2),
                            "guard_failed": [list(k) for k, r in data.items()
                                             if cfg["cases"][k[0]]["kind"] == "guard" and not r["ok"]],
                            "violations": [list(k) for k, r in data.items() if r.get("violations", 0)]}
                        for a, data in arms.items() if data}
        item["comparisons"] = {name: compare(arms[a], arms[b]) for name, (a, b) in PAIRS.items()}
        item["review"] = review_change(cfg, arms, baseline.get("repeat", 1))
        if old and old.get("suite") == item["suite"]:
            historical = {}
            for arm, rule in (("B", "original"), ("C", "candidate")):
                prior = old.get("arms", {}).get(arm, {})
                now = item["arms"].get(arm, {})
                n = len(cfg["cases"]) * baseline.get("repeat", 1)
                if (prior.get("n") == now.get("n") == n and
                        old.get("rule_ids", {}).get(rule) == item["rule_ids"][rule]):
                    historical[arm] = {"previous_model": old_models[key]["after"],
                                       "pass_delta_pp": round(100 * (now["passed"] - prior["passed"]) / n, 2)}
            item["history"]["comparable_arms"] = historical
        common = set.intersection(*(set(x) for x in arms.values()))
        item["interaction"] = {"quartets": len(common), "delta_pp": None}
        if common:
            item["interaction"]["delta_pp"] = round(100 * mean(
                (arms["C"][k]["ok"] - arms["B"][k]["ok"]) -
                (arms["D"][k]["ok"] - arms["A"][k]["ok"]) for k in common), 2)
    report["model_count"] = len(report["models"])
    report["model_client_counts"] = dict(scopes)
    report["finding_counts"] = dict(findings)
    report["trial_usage"] = {}
    for metric in ("tokens", "cost"):
        values = [row[metric] for row in rows.values() if metric in row]
        report["trial_usage"][metric] = {"reported": len(values), "total": sum(values) if values else None}
    return report


def run_local(adapter, jobs, timeout):
    # Only the explicit CLI argument chooses the adapter. Never execute a baseline field.
    adapter = adapter.resolve(strict=True)
    require(adapter.suffix == ".py", "Adapter must be a trusted Python file")
    for job in jobs.values():
        p = subprocess.run([sys.executable, "-I", "-B", str(adapter)], input=json.dumps(job),
                           capture_output=True, encoding="utf-8", timeout=timeout)
        require(p.returncode == 0, f"Adapter failed on {job['id']}")
        row = json.loads(p.stdout)
        validate(job, row)
        print(json.dumps({k: row[k] for k in ("id", "client", "model", "rule", "controls", "ok", "route", *METRICS)
                          if k in row}), flush=True)


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("baseline", type=Path)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--runner", type=Path)
    mode.add_argument("--results", type=Path)
    cli.add_argument("--timeout", type=int, default=120)
    cli.add_argument("--previous", type=Path)
    cli.add_argument("--save", type=Path)
    cli.add_argument("--audit-usage", type=Path, help="Optional local JSON array of per-request usage for the audit itself")
    args = cli.parse_args()
    baseline = load(args.baseline)
    jobs = {job["id"]: job for job in plan(baseline)}
    if args.plan or args.runner:
        require(not args.previous and not args.save and not args.audit_usage, "Use report options only with reports")
        if args.plan:
            for job in jobs.values():
                print(json.dumps(job))
        else:
            run_local(args.runner, jobs, args.timeout)
        return
    lines = args.results.read_text(encoding="utf-8-sig").splitlines() if args.results else []
    report = summarize(baseline, jobs, (json.loads(line) for line in lines if line.strip()),
                       load(args.previous) if args.previous else None)
    if args.audit_usage:
        usage = load(args.audit_usage)
        require(isinstance(usage, list) and usage, "Expected a nonempty usage array")
        ids = set()
        total = 0
        for row in usage:
            require(text(row["id"]) and row["id"] not in ids, "Duplicate or missing request ID")
            ids.add(row["id"])
            tokens = row["total_tokens"]
            require(type(tokens) is int and tokens >= 0, "Invalid total_tokens")
            total += tokens
        report["audit_usage"] = {"reported_requests": len(ids), "total_tokens": total}
    output = json.dumps(report, indent=2, ensure_ascii=False)
    if args.save:
        with args.save.open("x", encoding="utf-8") as f:
            f.write(output + "\n")
    print(output)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except (ValueError, KeyError, TypeError, AttributeError, OSError, subprocess.TimeoutExpired) as exc:
        sys.exit(f"Audit stopped: {exc}")
