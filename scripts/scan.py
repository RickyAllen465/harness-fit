"""Read-only inventory. Only echo model IDs explicitly supplied by the caller."""
import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tomllib
from pathlib import Path

from capabilities import catalog, difference
import components

# Conventional user roots, native directory overrides, and direct evidence.
CLIENTS = {
    "claude": (".claude", "CLAUDE_CONFIG_DIR", "CLAUDE.md settings.json rules"),
    "claude-desktop": ("", "", ""),
    "codex": (".codex", "CODEX_HOME", "AGENTS.override.md AGENTS.md config.toml"),
    "gemini": (".gemini", "", "GEMINI.md settings.json"),
    "grokbuild": (".grok", "", "AGENTS.md config.toml"),
    "opencode": (".config/opencode", "", "AGENTS.md opencode.jsonc opencode.json"),
    "openclaw": (".openclaw", "OPENCLAW_STATE_DIR", "AGENTS.md openclaw.json workspace/AGENTS.md workspace/SOUL.md"),
    "hermes": (".hermes", "HERMES_HOME", "SOUL.md config.yaml"),
    "pi": (".pi/agent", "PI_CODING_AGENT_DIR", "AGENTS.md settings.json models.json"),
    "omp": (".omp/agent", "", "AGENTS.md models.yml config.yml mcp.json"),
    "mcode": (".minimax", "MINIMAX_DATA_DIR", "AGENTS.md config.yaml"),
    "kimi": (".kimi-code", "KIMI_CODE_HOME", "AGENTS.md config.toml"),
    "dsh": (".dsh", "DSH_HOME", "AGENTS.md profiles"),
    "agy": (".gemini/config", "", "AGENTS.md GEMINI.md rules config.json"),
    "copilot": (".copilot", "COPILOT_HOME", "copilot-instructions.md settings.json mcp-config.json"),
    "workbuddy": ("", "", "MEMORY.md"),
    "codebuddy": (".codebuddy", "CODEBUDDY_CONFIG_DIR", "CODEBUDDY.md models.json settings.json"),
    "zcode": (".zcode", "ZCODE_HOME", "AGENTS.md v2/provider_config.json cli/config.json"),
    "qoder": (".qoder", "QODER_CONFIG_DIR", "AGENTS.md settings.json"),
    "cursor": (".cursor", "", "rules"),
    "chatgpt": ("", "", ""),
}
PROJECT = {
    "claude": "CLAUDE.md CLAUDE.local.md .claude/CLAUDE.md .claude/rules .claude/settings.json",
    "codex": "AGENTS.override.md .codex/config.toml",
    "gemini": "GEMINI.md .gemini/settings.json",
    "agy": "GEMINI.md .agents/rules .agent/rules .agents/AGENTS.md .agents/GEMINI.md",
    "dsh": "CLAUDE.md AGENTS.local.md CLAUDE.local.md .dsh/skills",
    "opencode": "opencode.json opencode.jsonc",
    "copilot": ".github/copilot-instructions.md .github/instructions",
    "cursor": ".cursor/rules",
    "codebuddy": "CODEBUDDY.md",
}


CLAUDE_MODELS = ["ANTHROPIC_MODEL"] + [
    f"ANTHROPIC_DEFAULT_{alias}_MODEL" for alias in ("OPUS", "SONNET", "HAIKU", "FABLE")]


def model_fields(env, models):
    if not hasattr(env, "get"):
        return {}
    values = {k: env.get(k) for k in CLAUDE_MODELS if isinstance(env.get(k), str) and env.get(k)}
    if not values:
        return {}
    return {"fields": {k: v if v in models else "other" for k, v in values.items()},
            "multiple_targets": len(set(values.values())) > 1}


def cc_claude(home, cc, models):
    """Read the selected preset's model fields only, never full settings or history."""
    db = home / ".cc-switch/cc-switch.db"
    current = cc.get("currentProviderClaude")
    if not current or not db.is_file() or db.is_symlink():
        return {"status": "unknown"}
    columns = ", ".join(f"json_extract(settings_config, '$.env.{k}')" for k in CLAUDE_MODELS)
    try:
        conn = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1)
        try:
            row = conn.execute(f"SELECT {columns} FROM providers WHERE app_type='claude' AND id=?",
                               (current,)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return {"status": "unavailable"}
    if row is None:
        return {"status": "not_found"}
    return {"status": "preset_only", **model_fields(dict(zip(CLAUDE_MODELS, row)), models)}


def commands(key, home):
    names = {"agy": ("agy", "antigravity"), "grokbuild": ("grok",),
             "claude-desktop": (), "chatgpt": ()}.get(key, (key,))
    roots = [home / ".local/bin", home / "bin", home / ".npm-global/bin"]
    if key == "agy":
        roots.append(home / ".gemini/bin")
    if key == "dsh":
        roots.append(home / ".dsh/bin")
    suffixes = ("", ".exe", ".cmd", ".ps1") if os.name == "nt" else ("",)
    seen = {}
    for name in names:
        if shutil.which(name):
            seen[name] = "PATH"
        elif any((p / (name + ext)).is_file() for p in roots for ext in suffixes):
            seen[name] = "off_path_candidate"
    return seen


def duplicate_skills(roots):
    by_name = {}
    skipped = 0
    for label, root in roots.items():
        try:
            entries = sorted(root.iterdir())
        except FileNotFoundError:
            continue
        except OSError:
            skipped += 1
            continue
        for folder in entries:
            if folder.name.startswith("."):
                continue
            file = folder / "SKILL.md"
            try:
                resolved = file.resolve()
                if str(resolved).startswith(("//", "\\\\")) or not resolved.is_file():
                    continue
                if resolved.stat().st_size > 1048576:
                    skipped += 1
                    continue
                digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
                by_name.setdefault(folder.name, []).append((label, resolved, digest))
            except (OSError, RuntimeError):
                skipped += 1
    duplicates = {}
    for name, rows in by_name.items():
        if len(rows) < 2:
            continue
        state = "same_file" if len({r[1] for r in rows}) == 1 else (
            "same_manifest" if len({r[2] for r in rows}) == 1 else "different_manifest")
        duplicates[name] = {"roots": [r[0] for r in rows], "state": state}
    return {"duplicates": duplicates, "skipped": skipped}


RULE_CHECKS = {
    "mandatory_preamble": r"^(?:state (?:your )?assumptions before|always (?:state|present|explain) (?:a |your )?(?:plan|assumptions)|每次.*(?:先说明假设|先列计划))",
    "unconditional_stop": r"^(?:if (?:something is )?unclear, (?:ask|stop)|always wait for (?:approval|confirmation)|never proceed with any task until .*confirmation|遇到任何.{0,6}不确定.*(?:停止|询问))",
    "fixed_workflow": r"^(?:before every edit|always (?:read all|run (?:the )?(?:full|entire|all))|每次(?:修改|编辑)前.*(?:全部|所有)|每次.*(?:全量测试|(?:所有|全部)的?测试))",
    "open_ended_retries": r"^(?:iterate until criteria are met|loop until verified|反复(?:测试|验证)直到)",
}


def rule_hints(data):
    hints = []
    fence = None
    for n, line in enumerate(data.decode("utf-8-sig", errors="replace").splitlines(), 1):
        stripped = line.strip()
        if fence:
            if re.fullmatch(re.escape(fence[0]) + "{" + str(len(fence)) + ",}", stripped):
                fence = None
            continue
        if marker := re.match(r"(\x60{3,}|~{3,})", stripped):
            fence = marker[1]
            continue
        if stripped.startswith(">") or re.search(
                r"\bonly (?:if|when|before|for)\b|仅在|只在|不可逆|未经授权", stripped, re.I):
            continue
        for name, pattern in RULE_CHECKS.items():
            if re.search(pattern, stripped.lstrip(" \t-*"), re.I):
                hints.append({"line": n, "check": name,
                              "fingerprint": hashlib.sha256(stripped.encode()).hexdigest()[:16]})
    return hints


def inspect_files(root, names, models, fingerprints=False, rules=False):
    found = {}
    for rel in names.split():
        path = root / rel
        try:
            info = path.stat()
            if stat.S_ISDIR(info.st_mode):
                found[rel] = "directory"
                continue
            if not stat.S_ISREG(info.st_mode):
                continue
            found[rel] = {"bytes": info.st_size}
            if ((fingerprints or rules) and path.suffix == ".md" and path.name != "MEMORY.md"
                    and info.st_size <= 1048576 and not path.is_symlink()):
                content = path.read_bytes()
                if fingerprints:
                    found[rel]["sha256"] = hashlib.sha256(content).hexdigest()
                if rules:
                    found[rel]["review_lines"] = rule_hints(content)
            if path.name not in {"settings.json", "config.toml", "opencode.json", "openclaw.json"}:
                continue
            if info.st_size > 1048576 or path.is_symlink():
                continue
            data = path.read_text(encoding="utf-8-sig")
            cfg = tomllib.loads(data) if path.suffix == ".toml" else json.loads(data)
            if isinstance(cfg, dict):
                fields = model_fields(cfg.get("env"), models)
                if fields:
                    found[rel]["claude_env"] = fields
                shell = cfg.get("shell_environment_policy")
                if isinstance(shell, dict) and (fields := model_fields(shell.get("set"), models)):
                    found[rel]["child_process_only"] = fields
            for key in ("model", "defaultModel", "model.name", "agents.defaults.model.primary"):
                value = cfg
                for part in key.split("."):
                    value = value.get(part) if isinstance(value, dict) else None
                if isinstance(value, str) and value in models:
                    found[rel]["exact_hint"] = value
                    break
        except FileNotFoundError:
            continue
        except OSError:
            found[rel] = "inaccessible"
        except ValueError:
            found[rel]["parse"] = "unknown"
    return found


def inventory(clients, models, cwd, home, *, routing=False, skills=False, fingerprints=False,
              comparisons=(), rules=False, component_mode=None, plugin_cache=False):
    settings = home / ".cc-switch/settings.json"
    cc = {}
    status = "absent"
    try:
        if settings.is_file() and settings.stat().st_size <= 1048576:
            cc = json.loads(settings.read_text(encoding="utf-8-sig"))
            if not isinstance(cc, dict):
                raise ValueError
            status = "read"
    except (ValueError, OSError):
        cc, status = {}, "unavailable"
    visible = cc.get("visibleApps", {})
    if not isinstance(visible, dict):
        visible = {}
    out = {"cc_switch": status, "new_client_ids": sorted(set(visible) - CLIENTS.keys()),
           "candidates": {}, "project_candidates": {}}
    if "claude" in clients:
        out["claude_process_env"] = model_fields(os.environ, models)
        if routing:
            out["cc_claude"] = cc_claude(home, cc, models)
            out["cc_proxy_setting"] = cc.get("enableLocalProxy") is True
    skill_roots = {"shared": home / ".agents/skills"}
    client_roots = {}
    project_names = set()
    for key in clients:
        default, env, names = CLIENTS[key]
        roots = {}
        if default:
            roots["default"] = home / default
        if env and os.getenv(env):
            roots["environment"] = Path(os.environ[env])
        if key == "dsh":
            roots["shared"] = Path(os.getenv("DSH_AGENTS_HOME") or home / ".agents")
            names += " " + " ".join(f"profiles/{p}/cordis.patch.yml" for p in ("web", "desktop", "acp", "headless"))
        if key == "agy":
            roots["legacy"] = home / ".gemini"
        if key == "qoder":
            roots["cn"] = Path(os.getenv("QODERCN_CONFIG_DIR") or home / ".qoder-cn")
        if key == "hermes" and os.name == "nt":
            roots["windows"] = home / "AppData/Local/hermes"
        prefix = {"claude-desktop": "claudeDesktop", "grokbuild": "grok"}.get(key, key)
        item = {"commands": commands(key, home),
                "cc_override": bool(cc.get(prefix + "ConfigDir") or (key == "qoder" and cc.get("qoderCnConfigDir"))),
                "locations": {}}
        for origin, root in roots.items():
            if not root.is_absolute() or str(root).startswith(("\\\\", "//")):
                item["locations"][origin] = "manual"
                continue
            client_roots.setdefault(key, {})[origin] = root
            files = inspect_files(root, ("AGENTS.md" if origin == "shared" else names) + " skills",
                                  models, fingerprints, rules)
            if key == "codex" and origin == ("environment" if "environment" in roots else "default"):
                out["codex_catalog"] = catalog(root, models, comparisons)
            if files.get("skills") == "directory" and root / "skills" not in skill_roots.values():
                skill_roots[f"{key}/{origin}"] = root / "skills"
            if files:
                item["locations"][origin] = files
        out["candidates"][key] = item
        if default:
            project_names.update(("AGENTS.md .agents/skills " + PROJECT.get(key, "")).split())
    if "claude" in clients:
        saved = out["candidates"]["claude"]["locations"].get("default", {})
        settings_file = saved.get("settings.json") if isinstance(saved, dict) else None
        if isinstance(settings_file, dict):
            saved_fields = settings_file.get("claude_env", {}).get("fields", {})
            for source in ("claude_process_env", "cc_claude"):
                if source in out:
                    other = out[source].get("fields", {})
                    out[source]["differences_from_default_file"] = [
                        k for k in CLAUDE_MODELS if k in saved_fields and k in other
                        and saved_fields[k] != other[k]]
    base = next((p for p in (cwd, *cwd.parents) if (p / ".git").exists()), cwd)
    if project_names:
        for directory in (cwd, *cwd.parents):
            found = inspect_files(directory, " ".join(sorted(project_names)), models, fingerprints, rules)
            if found:
                out["project_candidates"][directory.relative_to(base).as_posix()] = found
            if directory == base:
                break
    if skills:
        out["skills"] = duplicate_skills(skill_roots)
    if component_mode:
        chain = [cwd]
        while chain[-1] != base:
            chain.append(chain[-1].parent)
        out["components"] = components.inventory(clients, client_roots, skill_roots, home,
                                                 chain, compact=component_mode == "summary",
                                                 check_rules=rule_hints if rules else None,
                                                 plugin_cache=plugin_cache)
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    scope = cli.add_mutually_exclusive_group(required=True)
    scope.add_argument("--client", action="append", choices=CLIENTS)
    scope.add_argument("--all", action="store_true")
    cli.add_argument("--model", action="append", default=[], help="Exact configured ID hint, repeatable")
    cli.add_argument("--compare", nargs=2, metavar=("OLD", "NEW"), action="append", default=[],
                     help="Compare two explicit Codex catalog IDs, repeatable")
    cli.add_argument("--check-rules", action="store_true", help="Flag potential obsolete instructions by line")
    cli.add_argument("--cc-routing", action="store_true", help="Check selected Claude preset locally")
    cli.add_argument("--skills", action="store_true", help="Compare user SKILL.md copies by folder name")
    cli.add_argument("--components", nargs="?", choices=("summary", "full"), const="full",
                     help="Inventory skill and MCP candidates without starting them")
    cli.add_argument("--plugin-cache", action="store_true", help="Include Codex plugin cache candidates")
    cli.add_argument("--observations", type=Path, help="Explicit JSON summary of status and usage")
    cli.add_argument("--fingerprints", action="store_true", help="Hash direct instruction candidates")
    cli.add_argument("--previous", type=Path, help="Compare with a prior scan using the same options")
    cli.add_argument("--project", type=Path, default=Path.cwd())
    args = cli.parse_args()
    if (args.plugin_cache or args.observations) and not args.components:
        cli.error("--plugin-cache and --observations require --components")
    if args.plugin_cache and args.client and "codex" not in args.client:
        cli.error("--plugin-cache needs --client codex or --all")
    cwd = args.project.resolve()
    if not cwd.is_dir():
        cli.error("Project must be an existing directory")
    if args.compare and args.client and "codex" not in args.client:
        cli.error("--compare needs --client codex or --all")
    models = sorted(set(args.model).union(*args.compare))
    result = inventory(args.client or CLIENTS, models, cwd, Path.home(),
                       routing=args.cc_routing, skills=args.skills, fingerprints=args.fingerprints,
                       comparisons=args.compare, rules=args.check_rules, component_mode=args.components,
                       plugin_cache=args.plugin_cache)
    result["scope"] = {"models": models, "skills": args.skills,
                       "compare": args.compare, "rules": args.check_rules,
                       "routing": args.cc_routing, "fingerprints": args.fingerprints,
                       "project": hashlib.sha256(str(cwd).encode()).hexdigest()[:16]}
    if args.components:
        result["scope"]["components"] = args.components
        result["scope"]["component_schema"] = 3
    if args.plugin_cache:
        result["scope"]["plugin_cache"] = True
    if args.observations:
        try:
            payload = json.loads(components.read(args.observations).decode("utf-8-sig"))
            result["observations"] = components.observations(payload, args.client or CLIENTS)
            result["scope"]["observations"] = True
        except (TypeError, OSError, ValueError, RuntimeError, OverflowError):
            cli.error("Invalid observation summary. Check scope, dates and anonymous counters.")
    if args.previous:
        prev = json.loads(args.previous.read_text(encoding="utf-8-sig"))
        if isinstance(prev.get("scope"), dict):
            prev["scope"].setdefault("rules", False)
            prev["scope"].setdefault("compare", [])
        if (prev.get("scope") != result["scope"] or
                set(prev.get("candidates", {})) != set(result["candidates"])):
            cli.error("Use the same project, clients, model filters and options for both scans")
        result["changed_clients"] = [k for k,v in result["candidates"].items()
                                     if v != prev["candidates"][k]]
        result["changed_sections"] = [k for k,v in result.items() if k not in
                                      ("scope", "candidates", "changed_clients") and v != prev.get(k)]
        prior = prev.get("codex_catalog", {}).get("models", {})
        latest = result.get("codex_catalog", {}).get("models", {})
        result["catalog_deltas"] = {name: difference(prior[name], latest[name])
                                    for name in sorted(prior.keys() & latest.keys())
                                    if prior[name] != latest[name]}
    print(json.dumps(result, indent=2))
