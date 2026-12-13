"""Static checks only. Do not execute launch commands or referenced scripts."""
from pathlib import Path
import re
import shutil
import stat

# Literal, package-relative references only. No interpolation, absolute paths or traversal.
REFERENCE = re.compile(
    r"(?<![\w./:\\-])(?:(?:<SKILLS>|skills)/(?P<owner>[\w-]+)/|\./)?"
    r"(?P<entry>scripts/(?:[\w-]+/)*[\w.-]+\.(?:py|mjs|cjs|js|sh|ps1|ts|rb)"
    r"|data/(?:[\w-]+/)*[\w.-]+\.(?:json|csv|tsv|yaml|yml))(?=$|[\s\x60'\"\)\],;])")


def launcher(cfg):
    command = cfg.get("command")
    if isinstance(command, list):
        command = command[0] if command else None
    if not isinstance(command, str) or not command:
        return "remote_unchecked" if cfg.get("url") or cfg.get("serverUrl") else "unknown"
    if (command.startswith(("//", "\\\\")) or any(c in command for c in "$%~\x00")
            or (not Path(command).is_absolute() and not re.fullmatch(r"[\w.-]+", command))):
        return "unknown"
    try:
        if Path(command).is_absolute():
            return "file_present" if Path(command).is_file() else "not_found"
        return "on_path" if shutil.which(command) else "not_found"
    except (OSError, ValueError):
        return "unknown"


def linked(p):
    return p.is_symlink() or getattr(p, "is_junction", lambda: False)()


def dependencies(package, data):
    issues, blocked, seen = [], set(), set()
    for directory in ("scripts", "data", "references", "assets"):
        p = package / directory
        try:
            if linked(p) and not p.exists():
                issues.append(dict(entry=directory, reason="broken_link"))
                blocked.add(directory)
                continue
            if p.exists() and not p.is_dir():
                issues.append(dict(entry=directory, reason="expected_directory"))
                blocked.add(directory)
        except OSError:
            issues.append(dict(entry=directory, reason="unreadable"))
            blocked.add(directory)
    text = data.decode("utf-8-sig", errors="replace").replace("\\", "/")
    for n, line in enumerate(text.splitlines(), 1):
        if re.search(r"(?i)\b(?:example|e\.g\.|may justify|hypothetical)\b|示例|举例|例如", line):
            continue
        for match in REFERENCE.finditer(line):
            owner, entry = match.group("owner", "entry")
            sibling = owner and owner != package.name
            if (owner, entry) in seen or (not sibling and entry.split("/")[0] in blocked):
                continue
            if len(seen) >= 100:
                return issues + [dict(entry="manifest", reason="reference_limit")]
            seen.add((owner, entry))
            base = package.parent / owner if sibling else package
            path = base / entry
            try:
                info = path.stat()
                if stat.S_ISREG(info.st_mode):
                    continue
                reason = "expected_file"
            except (FileNotFoundError, NotADirectoryError):
                reason = "missing_sibling_reference" if sibling else "missing_reference"
                if linked(path):
                    reason = "broken_link"
            except OSError:
                reason = "unreadable"
            issues.append(dict(entry=f"{owner}/{entry}" if sibling else entry, reason=reason, line=n))
    return issues


def options(package):
    """Bounded comparison of literal Python argparse options, never import a skill."""
    directory = package / "scripts"
    scripts = {}
    try:
        if linked(directory) or not directory.is_dir():
            return None
        for index, script in enumerate(directory.glob("*.py")):
            if (index >= 20 or linked(script) or not script.is_file()
                    or script.stat().st_size > 262144):
                return None
            with script.open("rb") as stream:
                data = stream.read(262144)
            scripts[script.name] = set(re.findall(rb"""\.add_argument\(\s*['"](--[\w-]+)['"]""", data))
    except OSError:
        return None
    return scripts or None


def cache_roots(base):
    """One known vendor / plugin / version layout only. Cache membership is not activation."""
    if linked(base):
        return
    for vendor in sorted(base.iterdir()):
        if linked(vendor) or not vendor.is_dir():
            continue
        for plugin in sorted(vendor.iterdir()):
            if linked(plugin) or not plugin.is_dir():
                continue
            for version in sorted(plugin.iterdir()):
                if linked(version) or not version.is_dir():
                    continue
                p = version / "skills"
                if p.is_dir() and not linked(p):
                    yield p


def compare_layers(skills, system, cache, packages, include_cache):
    names = {s["id"] for s in skills}
    layers = {"system_names": len(system), "cache_names": len(cache) if include_cache else None,
              "overlap": []}
    for source, rows in (("system", system), ("cache", cache)):
        for row in rows:
            name = row["id"]
            if name not in names:
                continue
            manual = packages["local"][name]
            bundled = packages[source][name]
            if set(manual) == set(bundled):
                continue
            a, b = set(manual.values()), set(bundled.values())
            item = dict(id=name, layer=source, same_manifest=a == b, same_declared_options=None)
            if len(manual) + len(bundled) <= 10:
                flags = [options(p) for p in set(manual) | set(bundled)]
                if all(flags):
                    common = set.intersection(*(set(f) for f in flags))
                    item["common_python_scripts"] = len(common)
                    item["extra_python_scripts"] = len(set.union(*(set(f) for f in flags)) - common)
                    if common and all(f[k] for k in common for f in flags):
                        item["same_declared_options"] = all(
                            f[k] == flags[0][k] for k in common for f in flags)
            layers["overlap"].append(item)
    return layers
