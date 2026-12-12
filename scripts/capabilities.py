"""Compare allowlisted Codex catalog metadata without sending local data anywhere."""
import json
import re
import tomllib

PUBLIC_GPT = re.compile(r"gpt-\d+(?:\.\d+)?(?:-[a-z0-9]+)*")
LABEL = re.compile(r"[a-z][a-z0-9_-]{0,39}")
WINDOWS = ("context_window", "max_context_window")


def capabilities(entry):
    result = {}
    for name in WINDOWS:
        value = entry.get(name)
        if type(value) is int and value > 0:
            result[name] = value
    default = entry.get("default_reasoning_level")
    if isinstance(default, str) and LABEL.fullmatch(default):
        result["default_reasoning_level"] = default
    for key in ("input_modalities", "supported_reasoning_levels"):
        values = entry.get(key)
        if not isinstance(values, list):
            continue
        labels = [v.get("effort") if isinstance(v, dict) else v for v in values]
        if all(isinstance(v, str) and LABEL.fullmatch(v) for v in labels):
            result[key] = sorted(set(labels))
    return result


def difference(before, after):
    changes = {}
    for key in sorted(before.keys() | after.keys()):
        if key not in before or key not in after:
            changes[key] = {"status": "unknown"}
        elif before[key] != after[key]:
            if isinstance(before[key], list):
                changes[key] = {"added": sorted(set(after[key]) - set(before[key])),
                                "removed": sorted(set(before[key]) - set(after[key]))}
            else:
                changes[key] = {"before": before[key], "after": after[key]}
    return changes


def read_file(path, parser, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        return {}
    data = parser(path.read_text(encoding="utf-8-sig"))
    return data if isinstance(data, dict) else {}


def catalog(root, requested, comparisons):
    report = {"status": "unknown", "models": {}, "comparisons": []}
    try:
        config = read_file(root / "config.toml", tomllib.loads, 1048576)
    except (ValueError, OSError):
        config = {}
    # Only the user file is considered. A project or runtime can override it.
    configured = {}
    model = config.get("model")
    targets = set(requested)
    for old, new in comparisons:
        targets.update((old, new))
    if isinstance(model, str) and (model in targets or PUBLIC_GPT.fullmatch(model)):
        configured["model"] = model
        if not targets:
            targets.add(model)
    for key in ("model_reasoning_effort", "service_tier"):
        value = config.get(key)
        if isinstance(value, str) and LABEL.fullmatch(value):
            configured[key] = value
    for key in ("model_context_window", "model_auto_compact_token_limit"):
        value = config.get(key)
        if type(value) is int and value > 0:
            configured[key] = value
    report["user_settings"] = configured
    if config.get("profile"):
        report["profile_requires_review"] = True
    report["guide_candidates"] = {
        slug: "https://developers.openai.com/api/docs/guides/latest-model?model=" + slug
        for slug in sorted(targets) if PUBLIC_GPT.fullmatch(slug)}
    try:
        cache = read_file(root / "models_cache.json", json.loads, 16 * 1024 * 1024)
    except (ValueError, OSError):
        report["status"] = "unreadable"
        return report
    entries = cache.get("models")
    if not isinstance(entries, list) or not entries:
        return report
    report["status"] = "catalog_only"
    for key in ("fetched_at", "client_version"):
        value = cache.get(key)
        if isinstance(value, str) and re.fullmatch(r"[0-9TtZz.:+-]{1,48}", value):
            report[key] = value
    for slug in sorted(targets):
        matching = [m for m in entries if isinstance(m, dict) and m.get("slug") == slug]
        if len(matching) == 1:
            report["models"][slug] = capabilities(matching[0])
    report["unresolved_ids"] = sorted(targets - report["models"].keys())
    for old, new in comparisons:
        a, b = report["models"].get(old), report["models"].get(new)
        record = {"before": old, "after": new}
        if old == new:
            record["status"] = "needs_previous_snapshot"
        elif not a or not b:
            record["status"] = "unknown"
        else:
            record["status"] = "compared"
            record["changes"] = difference(a, b)
        report["comparisons"].append(record)
    selected = report["models"].get(configured.get("model"), {})
    flags = []
    effort = configured.get("model_reasoning_effort")
    levels = selected.get("supported_reasoning_levels")
    if levels and effort and effort not in levels:
        flags.append("effort_not_listed")
    cap = selected.get("max_context_window")
    window = configured.get("model_context_window")
    if cap and window and window > cap:
        flags.append("window_above_catalog_max")
    if window and selected.get("context_window", 0) > window:
        flags.append("window_below_catalog_default")
    if flags:
        report["review"] = flags
    return report
