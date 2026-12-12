"""Read one authorized CLI event stream from stdin. Never search session history."""
import argparse
import json
import sys


def count(value):
    return type(value) is int and value >= 0


def summarize(events, expected, client):
    models, contexts, turns = set(), set(), []
    incomplete = False
    for event in events:
        if not isinstance(event, dict):
            raise ValueError("Expected an event object")
        kind = event.get("type")
        if client == "codex":
            if kind == "turn_context":
                payload = event.get("payload")
                if isinstance(payload, dict) and isinstance(payload.get("model"), str):
                    contexts.add(payload["model"])
            if kind == "turn.failed":
                incomplete = True
            if kind != "turn.completed":
                continue
            usage = event.get("usage")
            if isinstance(event.get("model"), str) and event["model"]:
                models.add(event["model"])
            else:
                incomplete = True
            usage = usage if isinstance(usage, dict) else {}
            inp, out = usage.get("input_tokens"), usage.get("output_tokens")
            cached = usage.get("cached_input_tokens")
            turns.append((inp, out, cached if count(inp) and count(cached) and cached <= inp else None))
        elif kind == "result":
            meta = event.get("modelUsage")
            if event.get("is_error") or event.get("subtype") not in (None, "success"):
                incomplete = True
                continue
            if isinstance(meta, dict) and meta:
                models.update(meta)
            else:
                incomplete = True
            usage = event.get("usage")
            usage = usage if isinstance(usage, dict) else {}
            # Anthropic reports cache reads and writes separately from uncached input.
            cached = usage.get("cache_read_input_tokens")
            parts = (usage.get("input_tokens"), cached, usage.get("cache_creation_input_tokens"))
            turns.append((sum(parts) if all(map(count, parts)) else None,
                          usage.get("output_tokens"), cached))
    if models - {expected}:
        match = "mixed" if expected in models else "mismatch"
    elif incomplete or not turns or not models:
        match = "unknown"
    else:
        match = "client_reported_match"
    complete = [(a, b) for a, b, _ in turns if count(a) and count(b)]
    cache_rows = [(a, c) for a, _, c in turns if count(a) and count(c)]
    denominator = sum(a for a, _ in cache_rows)
    return {
        "client": client, "route": match, "turns": len(turns),
        "context_disagrees": bool(contexts - {expected}),
        "usage_rows": len(complete),
        "tokens": sum(a + b for a, b in complete) if complete else None,
        "cache_rows": len(cache_rows),
        "cached_input_share": round(sum(c for _, c in cache_rows) / denominator, 4)
                              if denominator else None,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--client", required=True, choices=("codex", "claude"))
    cli.add_argument("--expect", required=True)
    args = cli.parse_args()
    try:
        events = (json.loads(line) for line in sys.stdin.buffer if line.strip())
        print(json.dumps(summarize(events, args.expect, args.client), indent=2))
    except (ValueError, TypeError, RecursionError):
        sys.exit("Invalid event stream. Provide one JSON object per line.")
