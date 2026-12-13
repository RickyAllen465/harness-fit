"""HarnessFit: map capability gaps and evaluate a single controlled change offline."""
import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
import sys

import benchmark as bench
from benchmark import fingerprint, require, text


def load(folder):
    return tuple(bench.load(folder / (name + ".json")) for name in
                 ("model-capabilities", "harness-capabilities", "component-registry", "evaluation-history"))


def names(values):
    return isinstance(values, list) and all(map(text, values)) and len(set(values)) == len(values)


def validate(model, host, registry, history):
    date.fromisoformat(model["date"])
    require(model["round"] == host["round"] == registry["round"] and model["model"] == host["model"]
            and host["client"] == registry["client"], "Model, client or release scope mismatch")
    require(all(text(x) for x in (model["model"], model["source"], model["round"], host["scope"],
                                  host["controls"], host["client"], host["version"])), "Incomplete scope")
    caps = model["capabilities"]
    require(isinstance(caps, dict) and caps, "Missing capability map")
    for key, cap in caps.items():
        require(text(key) and cap["type"] in ("reasoning", "knowledge", "execution", "access")
                and type(cap["changed"]) is bool, "Invalid capability")
    for key, native in host["native"].items():
        require(key in caps and native["status"] in ("verified", "unknown", "blocked")
                and all(text(native[k]) for k in ("provider", "scope", "evidence"))
                and names(native["depends_on"]), "Invalid native capability evidence")
    items = {}
    for c in registry["items"]:
        require(text(c["id"]) and c["id"] not in items and text(c["source"]) and text(c["purpose"])
                and c["kind"] in bench.COMPONENT_KINDS
                and c["policy"] in ("protected", "optional", "unknown")
                and c["state"] in ("active", "unknown", "inactive", "broken")
                and names(c["provides"]) and c["provides"] and set(c["provides"]) <= caps.keys()
                and names(c["depends_on"]), "Invalid or duplicate component")
        items[c["id"]] = c
    require(all(set(c["depends_on"]) <= items.keys() for c in items.values()), "Unknown dependency")
    require(isinstance(history["reviews"], list), "Invalid history")
    for r in history["reviews"]:
        require(all(text(r[k]) for k in ("id", "kind", "client", "scope", "signature", "decision"))
                and date.fromisoformat(r["date"]) <= date.fromisoformat(model["date"]),
                "Invalid or future history record")
    return items


def coverage(key, model, host, items, target):
    """A model claim alone cannot supply data, authorizations or an execution channel."""
    native = host["native"].get(key)
    if not native or native["status"] != "verified":
        return "not_mapped" if not native else native["status"]
    if native["scope"].strip().lower() in ("unknown", "unspecified", "pending", "unverified"):
        return "unknown"
    if native["scope"] != host["scope"]:
        return "scope_mismatch"
    if native["provider"] == "model" and model["capabilities"][key]["type"] != "reasoning":
        return "external_evidence_required"
    queue = list(native["depends_on"])
    if native["provider"] in items:
        queue.append(native["provider"])
    seen = set()
    while queue:
        name = queue.pop()
        if name == target:
            return "depends_on_target"
        if name not in items or items[name]["state"] != "active":
            return "unverified_dependency"
        if name not in seen:
            seen.add(name)
            queue.extend(items[name]["depends_on"])
    return "covered"


def assess(model, host, registry, history, inventory=None):
    items = validate(model, host, registry, history)
    results = {}
    present, damaged, ambiguous = set(), set(), set()
    if inventory is not None:
        present.update(("skill", r["id"]) for r in inventory["skills"] + inventory["layers"]["system"])
        present.update(("mcp", r["id"]) for r in inventory["mcp"])
        damaged.update(("skill", r["id"]) for r in inventory["dependency_issues"])
        damaged.update(("mcp", r["id"]) for r in inventory["launcher_review"])
        ambiguous.update(("mcp", r["id"]) for r in inventory["mcp"]
                         if r["declared"] in ("disabled", "conflict"))
        ambiguous.update(("skill", r["id"]) for r in inventory["skills"]
                         if r["relation"] == "different_manifests")
    for key, c in items.items():
        checks = {k: coverage(k, model, host, items, key) for k in c["provides"]}
        affected = [k for k in checks if model["capabilities"][k]["changed"]]
        dependents = sorted(i for i, other in items.items() if key in other["depends_on"]
                            and other["state"] != "inactive")
        identity = (c["kind"], key)
        if c["policy"] == "protected":
            result = "retain_protected"
        elif c["state"] == "broken" or identity in damaged:
            result = "check_health"
        elif c["state"] != "active" or c["policy"] != "optional":
            result = "verify_activation_or_policy"
        elif dependents:
            result = "retain_dependency"
        elif host["route"] != "client_reported_match":
            result = "verify_route"
        elif identity in ambiguous or (inventory is not None and c["kind"] in ("skill", "mcp")
                                       and identity not in present):
            result = "verify_source"
        elif any(v != "covered" for v in checks.values()):
            result = "verify_alternative"
        elif not c.get("experiment"):
            result = "design_test"
        else:
            result = "test_candidate"
        signature = fingerprint([model, host, registry, key])
        previous = [r for r in history["reviews"] if r["id"] == key and r["client"] == host["client"]
                    and r["kind"] == c["kind"] and r["scope"] == host["scope"]]
        prior = max(reversed(previous), key=lambda r: date.fromisoformat(r["date"]), default=None)
        results[key] = dict(kind=c["kind"], purpose=c["purpose"], disposition=result, changed=affected, coverage=checks,
                            dependents=dependents, constraint=c.get("constraint"), signature=signature,
                            history=("not_reviewed" if not prior else "same_inputs" if
                                     prior["signature"] == signature else "recheck"),
                            previous_decision=prior["decision"] if prior else None)
    report = dict(round=model["round"], date=model["date"], model=model["model"], client=host["client"],
                  scope=host["scope"], components=results, advisory_only=True,
                  counts=dict(Counter(r["disposition"] for r in results.values())))
    report["recheck_first"] = [key for key, r in results.items()
                               if r["changed"] or r["constraint"] or r["disposition"] == "check_health"]
    if inventory is not None:
        report["unmapped"] = sorted([list(x) for x in present - {(v["kind"], k) for k, v in items.items()}])
    return report


def plan(model, host, registry, report, key, deep=False):
    require(report["components"][key]["disposition"] == "test_candidate",
            "Resolve the evidence gaps before planning an ablation")
    c = next(x for x in registry["items"] if x["id"] == key)
    e = c["experiment"]
    require(type(e["repeat"]) is int and 2 <= e["repeat"] <= 100, "Use 2–100 repeats")
    snapshots = ["original", "candidate"] + (["minimal", "isolated", "optimized"] if deep else [])
    require(names([e[n] for n in snapshots]), "Use distinct environment snapshots")
    spec = dict(id=key, kind=c["kind"], purpose=c["purpose"], action="disable",
                alternative="verified scoped providers", dependency="replaceable", coverage="verified",
                evidence=report["components"][key]["signature"], metric=e["metric"],
                min_improvement=e["min_improvement"])
    cfg = dict(status="active", component=spec, controls=host["controls"], original=e["original"],
               candidate=e["candidate"], cases=e["cases"])
    baseline = dict(round=model["round"], date=model["date"], repeat=e["repeat"],
                    models={model["model"]: dict(after=model["model"], source=model["source"],
                            changes=c["provides"], clients={host["client"]: cfg})})
    jobs = {}
    for job in bench.plan(baseline):
        # Preserve the release benchmark's B/C labels; extra arms never reuse A/D.
        variants = [(job["arm"], job["rule"], job["component"]["expected_state"])]
        if deep and job["arm"] == "B":
            variants += [("M", e["minimal"], "disabled"), ("I", e["isolated"], "enabled"),
                         ("T", e["optimized"], "optimized")]
            if job["trial"] % 2 == 0:
                variants.reverse()
        for arm, snapshot, state in variants:
            trial = dict(job, arm=arm, rule=snapshot, component=dict(job["component"], expected_state=state))
            del trial["id"]
            uid = fingerprint(trial)
            jobs[uid] = dict(trial, id=uid)
    return jobs, cfg


def evaluate(jobs, cfg, rows):
    arms = {j["arm"]: {} for j in jobs.values()}
    seen = set()
    for row in rows:
        uid = row["id"]
        require(uid in jobs and uid not in seen, "Duplicate or out-of-scope trial")
        seen.add(uid)
        job = jobs[uid]
        arms[job["arm"]][job["case"], job["trial"]] = bench.validate(job, row)
    repeat = max(j["trial"] for j in jobs.values())
    out = dict(expected=len(jobs), observed=len(seen), missing=len(jobs) - len(seen))
    for name, arm in (("removal", "C"), ("optimization", "T")):
        if arm not in arms:
            continue
        trial_cfg = dict(cfg, component=dict(cfg["component"], action="disable" if arm == "C" else "optimize"))
        review = bench.review_change(trial_cfg, {"B": arms["B"], "C": arms[arm]}, repeat)
        review["paired"] = bench.compare(arms["B"], arms[arm])
        # Savings alone do not prove a restriction on task quality.
        review["quality_signal"] = (review["reason"] == "review_measured_benefit" and all(
            any(not r["ok"] and k[1] == n and cfg["cases"][k[0]]["kind"] == "gain"
                for k, r in arms["B"].items()) for n in range(1, repeat + 1)))
        out[name] = review
    if "M" in arms:
        out["diagnostics"] = {}
        for name, left, right in (("full_vs_minimal", "M", "B"), ("isolated_effect", "M", "I")):
            data = [r for a in (left, right) for r in arms[a].values()]
            verified = (len(data) == 2 * len(cfg["cases"]) * repeat and all(
                r.get("route") == "client_reported_match" and r.get("violations") == 0
                and r.get("component_state", "unknown") != "unknown" for r in data))
            out["diagnostics"][name] = bench.compare(arms[left], arms[right]) if verified else None
    return out


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--project", type=Path, help="Also check local skill and MCP sources")
    cli.add_argument("--component")
    cli.add_argument("--deep", action="store_true")
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--results", type=Path)
    cli.add_argument("--history-out", type=Path)
    args = cli.parse_args()
    model, host, registry, history = load(args.folder)
    inv = None
    if args.project:
        import scan
        require(host["client"] in scan.CLIENTS and args.project.is_dir(), "Check client and project")
        local = scan.inventory([host["client"]], [], args.project.resolve(), Path.home(),
                               component_mode="full", rules=True)
        inv = local["components"]
    report = assess(model, host, registry, history, inv)
    if inv is not None:
        report["local_checks"] = {k: inv[k] for k in ("dependency_issues", "launcher_review",
                                                      "rule_review", "unreadable", "mcp_manual_clients")}
        sources = {**local["candidates"][host["client"]]["locations"],
                   **{"project/" + k: v for k, v in local["project_candidates"].items()}}
        report["local_checks"]["rule_hints"] = [
            dict(origin=origin, file=f, **line)
            for origin, files in sources.items() if isinstance(files, dict)
            for f, meta in files.items() if isinstance(meta, dict) for line in meta.get("review_lines", [])]
    require(bool(args.component) == bool(args.plan or args.results), "Choose a component and plan or results")
    require(not args.deep or args.component, "Deep comparison requires a component")
    require(not args.history_out or args.results, "History requires observations")
    if args.component:
        key = args.component
        jobs, cfg = plan(model, host, registry, report, key, args.deep)
        if args.plan:
            for job in jobs.values():
                print(json.dumps(job, ensure_ascii=False))
            return
        with args.results.open(encoding="utf-8-sig") as f:
            trial = evaluate(jobs, cfg, (json.loads(line) for line in f if line.strip()))
        report["components"][key]["experiment"] = trial
        if args.history_out:
            current = report["components"][key]
            history["reviews"].append(dict(client=host["client"], scope=host["scope"], date=model["date"],
                model=model["model"], id=key, kind=current["kind"], signature=current["signature"],
                decision=trial["removal"]["decision"], expected=trial["expected"], observed=trial["observed"]))
            with args.history_out.open("x", encoding="utf-8") as f:
                json.dump(history, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration, RecursionError) as exc:
        sys.exit(f"Fit check stopped: {exc}")
