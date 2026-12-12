"""Read-only discovery of skill manifests and MCP declarations. No client startup."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import tomllib

LIMIT = 1024 * 1024
# Each file is a candidate source, never proof of the effective runtime.
USER = {
    "codex": ("config.toml",),
    "claude": (".claude.json",),
    "gemini": ("settings.json",),
    "agy": ("mcp_config.json",),
    "opencode": ("opencode.json",),
    "copilot": ("mcp-config.json",),
    "cursor": ("mcp.json",),
    "omp": ("mcp.json",),
}
PROJECT = {
    "codex": (".codex/config.toml",),
    "claude": (".mcp.json",),
    "cursor": (".cursor/mcp.json",),
    "gemini": (".gemini/settings.json",),
    "opencode": ("opencode.json",),
}
PROJECT_SKILLS = {
    "claude": ".claude/skills", "dsh": ".dsh/skills", "agy": ".agent/skills",
    "gemini": ".gemini/skills", "opencode": ".opencode/skills", "cursor": ".cursor/skills",
}


def label(name):
    if (re.fullmatch(r"[\w.-]{1,80}", name) and
            not re.match(r"(?i)^(?:gh[pousr]_|github_pat_|sk-|xox[baprs]-)", name)):
        return name
    return "redacted-" + hashlib.sha256(name.encode()).hexdigest()[:12]


def local(path):
    if str(path).startswith(("\\\\", "//")):
        raise ValueError("remote")
    resolved = path.resolve(strict=True)
    if str(resolved).startswith(("\\\\", "//")):
        raise ValueError("remote")
    return resolved


def read(path):
    p = local(path)
    if not p.is_file() or p.stat().st_size > LIMIT:
        raise ValueError("unsupported size or type")
    with p.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("oversize")
    return data


def skill_inventory(roots, gaps, check_rules):
    # Track actual file identities internally. Never expose absolute paths or contents.
    by_name = defaultdict(list)
    for origin, root in sorted(roots.items()):
        try:
            folders = sorted(local(root).iterdir())
        except FileNotFoundError:
            continue
        except (OSError, RuntimeError, ValueError):
            gaps.append(origin + "/skills")
            continue
        for folder in folders:
            if folder.name.startswith("."):
                continue
            try:
                if not folder.is_dir():
                    continue
                path = local(folder / "SKILL.md")
                data = read(path)
                digest = hashlib.sha256(data).hexdigest()[:24]
                front = re.match(rb"^(?:\xef\xbb\xbf)?---\r?\n(.*?)\r?\n---(?:\r?\n|$)", data, re.S)
                item = dict(origin=origin, fingerprint=digest, manifest_bytes=len(data),
                            frontmatter_bytes=len(front[1]) if front else None)
                if check_rules:
                    item["review_lines"] = check_rules(data)
                by_name[label(folder.name)].append((path, item))
            except FileNotFoundError:
                continue
            except (OSError, RuntimeError, ValueError):
                gaps.append(origin + "/skills/" + label(folder.name))
    rows = []
    for name, entries in sorted(by_name.items()):
        copies = len({path for path, _ in entries})
        versions = len({s["fingerprint"] for _, s in entries})
        state = ("single" if len(entries) == 1 else "shared_file" if copies == 1
                 else "same_manifest" if versions == 1 else "different_manifests")
        rows.append(dict(id=name, relation=state, physical_files=copies,
                         sources=[info for _, info in entries]))
    return rows


def declarations(config, origin, rows):
    if not isinstance(config, dict):
        raise ValueError("unsupported config")
    for field in ("mcp_servers", "mcpServers", "mcp"):
        if field not in config:
            continue
        servers = config[field]
        if not isinstance(servers, dict):
            raise ValueError("unsupported server collection")
        for name, cfg in sorted(servers.items()):
            if not isinstance(cfg, dict):
                raise ValueError("unsupported declaration")
            disabled = cfg.get("disabled") is True or cfg.get("enabled") is False
            enabled = cfg.get("enabled") is True or cfg.get("disabled") is False
            state = ("conflict" if disabled and enabled else "disabled" if disabled else
                     "enabled" if enabled else "unspecified")
            rows.append(dict(id=label(name), origin=origin, declared=state))


def inspect_mcp(key, origin, path, project, rows, gaps):
    try:
        if path.is_symlink():
            raise ValueError("linked config")
        raw = read(path).decode("utf-8-sig")
        config = tomllib.loads(raw) if path.suffix == ".toml" else json.loads(raw)
        declarations(config, origin, rows)
        if key == "claude" and path.name == ".claude.json":
            projects = config.get("projects", {})
            if isinstance(projects, dict):
                for location in {str(project), project.as_posix()}:
                    if location in projects:
                        declarations(projects[location], origin + "/project", rows)
                        break
    except FileNotFoundError:
        pass
    except (OSError, ValueError, RuntimeError):
        gaps.append(origin)


def inventory(clients, roots, skill_roots, home, directories, compact=False, check_rules=None):
    gaps, servers = [], []
    candidates = dict(skill_roots)
    for key in sorted(set(clients)):
        for source, root in roots.get(key, {}).items():
            if source in ("legacy", "shared"):
                continue
            for name in USER.get(key, ()):
                path = root / name
                if key == "claude":
                    path = (home if source == "default" else root) / name
                inspect_mcp(key, f"{key}/{source}/{name}", path, directories[-1], servers, gaps)
        for i, directory in enumerate(directories):
            origin = f"{key}/project-{i}"
            for name in PROJECT.get(key, ()):
                inspect_mcp(key, origin + "/" + name, directory / name, directories[-1], servers, gaps)
            if key in PROJECT_SKILLS:
                candidates[origin] = directory / PROJECT_SKILLS[key]
            candidates[f"shared/project-{i}"] = directory / ".agents/skills"
    skills = skill_inventory(candidates, gaps, check_rules)
    counts = Counter(s["id"] for s in servers)
    result = dict(
        scope="static_candidates_only", skill_names=len(skills),
        skill_relations=dict(Counter(s["relation"] for s in skills)),
        skill_review=[s["id"] for s in skills if s["relation"] in ("same_manifest", "different_manifests")],
        mcp_declarations=len(servers), mcp_names=len(counts),
        mcp_states=dict(Counter(s["declared"] for s in servers)),
        mcp_repeated_names=sorted(k for k, v in counts.items() if v > 1),
        mcp_manual_clients=sorted(set(clients) - USER.keys()), unreadable=sorted(set(gaps)))
    if check_rules:
        result["rule_review"] = [s["id"] for s in skills if any(t["review_lines"] for t in s["sources"])]
    if not compact:
        result.update(skills=skills, mcp=servers)
    return result
