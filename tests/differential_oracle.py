"""Single-threaded reference for the synthetic vocabulary in differential.py.

Read a snapshot via listdir and lstat. Inventory attributes each inode to its
first path and removes nested findings from the surrounding total. Usage instead
forms literal sets of inodes and clone streams at each root row. No Drift
metadata, cached reports, traversal implementation or detector code is used.
"""

from collections import Counter
from dataclasses import dataclass
import json
import os
import stat

MIB = 1024**2
LARGE = 100 * MIB
KEEP = "May contain unique user or application data. Keep and verify backups."
PACKAGES = "Local packages or edits may be unique. Reinstallation can require network or registry access."


@dataclass
class Node:
    name: str
    path: str
    meta: os.stat_result
    children: list
    error: str = ""

    @property
    def directory(self):
        return stat.S_ISDIR(self.meta.st_mode)

    @property
    def allocated(self):
        return self.meta.st_blocks * 512


def snapshot(root, parts=()):
    path = root.joinpath(*parts)
    node = Node(path.name, "/".join(parts), path.lstat(), [])
    if node.directory:
        if len(parts) > 96:
            node.error = "depth limit"
        else:
            try:
                names = os.listdir(path)
            except PermissionError:
                node.error = "Permission denied"
            else:
                node.children = [snapshot(root, parts + (name,)) for name in sorted(names)]
    return node


def contents(node):
    if node.directory or stat.S_ISREG(node.meta.st_mode):
        yield node
        for child in node.children:
            yield from contents(child)


def usage(root, tree, clones):
    # The fixture records which inodes share a single data fork when it calls
    # clonefile. All other data and resource forks belong to individual inodes.
    def charge(files, seen):
        logical = allocated = 0
        for inode, file in files.items():
            if inode in seen:
                continue
            seen.add(inode)
            logical += file.meta.st_size
            allocated += file.allocated
            if inode in clones:
                if "shared fork" in seen:
                    allocated -= clones[inode]
                seen.add("shared fork")
        return logical, allocated

    entries, skipped, seen = [], [], set()
    for child in tree.children:
        if not (child.directory or stat.S_ISREG(child.meta.st_mode)):
            continue
        nodes = list(contents(child))
        errors = [f"{n.path} ({n.error})" for n in nodes if n.error]
        skipped.extend(errors)
        files = {n.meta.st_ino: n for n in nodes if not n.directory}
        standalone = charge(files, set())
        logical, allocated = charge(files, seen)
        uncertain = any(n.allocated and (not clones or n.allocated != clones.get(i, n.allocated))
                        for i, n in files.items())
        shared = None
        if not child.directory and child.allocated and clones:
            shared = child.meta.st_ino in clones
        entries.append(dict(name=child.name, directory=child.directory, complete=not errors,
                            logical_bytes=logical, allocated_bytes=allocated,
                            standalone_logical_bytes=standalone[0], standalone_allocated_bytes=standalone[1],
                            sharing_uncertain=uncertain, clone_shared=shared,
                            modified_ns=0 if child.directory else child.meta.st_mtime_ns))
    entries.sort(key=lambda item: (-item["allocated_bytes"], item["name"]))
    total = sum(e["allocated_bytes"] for e in entries)
    for entry in entries:
        entry["share_percent"] = int(entry["allocated_bytes"] / total * 1000 + 0.5) / 10 if total else 0.0
    return dict(root=str(root), metric="allocated", logical_bytes=sum(e["logical_bytes"] for e in entries),
                allocated_bytes=total, sharing_uncertain=any(e["sharing_uncertain"] for e in entries),
                recoverable_bytes=None, complete=not skipped, skipped=sorted(skipped), entries=entries)


# Every answer that the names of the generated trees have to give at least once.
NAMES = {"scanned folder", "row", "around", "alone", "no part", "dependencies", "build output", "Virtual disk", "Contains virtual disks",
         "JavaScript package", "Python project", "Python environment", "Folder marked as a cache"}


def evidence(folder):
    """What the files directly in a folder show: a project that can hold others,
    a store that owns all below it, or loose files that say nothing below."""
    files = {c.name for c in folder.children if stat.S_ISREG(c.meta.st_mode)}
    projects = [(file, label) for file, label in (("package.json", "JavaScript package"), ("pyproject.toml", "Python project")) if file in files]
    if "pyvenv.cfg" in files:
        return "store", dict(name="Python environment", kind="environment", basis="strong", evidence="pyvenv.cfg")
    if projects:
        return "project", dict(name=projects[0][1], kind="code", basis="strong", evidence=" \u00b7 ".join(file for file, _ in projects))
    if "CACHEDIR.TAG" in files:
        return "store", dict(name="Folder marked as a cache", kind="cache", basis="strong", evidence="CACHEDIR.TAG")
    if any(file.endswith(".vmdk") for file in files):
        return "files", dict(name="Contains virtual disks", kind="machine", basis="hint", evidence="virtual disks")
    return None, None


def context(tree, names):
    """The project of a row by definition. Of the folders from the scanned one to
    the row, those count that lie before the first store, and before the first
    folder that a package manager fills or, right inside a project, its build.
    The last of them is the answer and the one before it is around it."""
    chain = [tree]
    for name in names:
        child = next(c for c in chain[-1].children if c.name == name)
        if child.directory:
            chain.append(child)
    shown = [evidence(folder) for folder in chain]
    stores = [i for i, (sort, _) in enumerate(shown) if sort == "store"]
    filled = [(i, "dependencies" if chain[i].name in ("node_modules", "site-packages") else "build output") for i in range(1, len(chain))
              if chain[i].name in ("node_modules", "site-packages") or shown[i - 1][0] == "project" and chain[i].name in ("dist", ".next")]
    end, part = min(filled, default=(len(chain), None))
    if stores and stores[0] < end:
        end, part = stores[0] + 1, None
    held = [i for i in range(end) if shown[i][0] in ("project", "store")]
    if end == len(chain) == len(names) + 1 and shown[-1][0] == "files":
        held.append(end - 1)
    if not held:
        return None
    at = lambda i: "/".join(names[:i])
    outer = shown[held[-2]][1] if len(held) > 1 else None
    return dict(path=at(held[-1]), **shown[held[-1]][1], part=part,
                around=dict(path=at(held[-2]), name=outer["name"], kind=outer["kind"]) if outer else None)


def gravity(root, tree, clones, metric, depth, window=None):
    """Rank by definition from a flat list of files. Each inode and each shared
    fork is charged to its first path in scan order. A location stands alone
    when it holds a hundredth of all and a tenth of its folder, and so does
    every folder around it. Each file belongs to the innermost of them, unless
    what is left there is below a hundredth. Then it moves up."""
    at = 0 if metric == "logical" else 1
    files, folders, seen = [], {}, set()

    def walk(node, names):
        errors, uncertain = bool(node.error), False
        for child in node.children:
            here = names + (child.name,)
            if child.directory:
                broken, doubtful = walk(child, here)
                errors, uncertain = errors or broken, uncertain or doubtful
            elif stat.S_ISREG(child.meta.st_mode):
                inode, shared = child.meta.st_ino, clones.get(child.meta.st_ino, 0)
                doubt = bool(child.allocated and (not clones or child.allocated != clones.get(inode, child.allocated)))
                uncertain = uncertain or doubt
                if window and not window[1] <= getattr(child.meta, window[0]) * 10**9 <= window[2]:
                    continue
                size = [0, 0]
                if inode not in seen:
                    seen.add(inode)
                    size = [child.meta.st_size, child.allocated - (shared if "shared fork" in seen else 0)]
                    if shared:
                        seen.add("shared fork")
                files.append((here, size, max(child.meta.st_size, child.allocated) >= MIB, doubt))
        folders[names] = (not errors, uncertain)
        return errors, uncertain

    complete, doubtful = walk(tree, ())
    totals, large, own = Counter(), {}, {}
    for names, size, heavy, doubt in files:
        for n in range(len(names) + (1 if heavy else 0)):
            totals[names[:n]] += size[at]
        if heavy:
            large[names] = doubt
    total = totals[()]

    def ranked(limit):
        chosen = {()}
        for names in sorted(totals, key=len):
            if names and totals[names] * 100 >= total and total and (not limit or len(names) <= limit) \
                    and names[:-1] in chosen and (len(names) == 1 or totals[names] * 10 >= totals[names[:-1]]):
                chosen.add(names)
        own = {names: [0, 0, 0] for names in chosen}
        for names, size, _, _ in files:
            while names not in own:
                names = names[:-1]
            own[names] = [a + b for a, b in zip(own[names], (*size, 1))]
        rows = {}
        for names in sorted(own, key=len, reverse=True):
            if names and own[names][at] * 100 >= total:
                rows[names] = own[names]
            elif names:
                up = names[:-1]
                own[up] = [a + b for a, b in zip(own[up], own[names])]
        return rows, own[()]

    rows, other = ranked(0 if depth == "all" else depth or 0)
    limit = None if depth == "all" else depth
    if depth is None:
        held = sum(row[at] for row in rows.values())
        limit = next((n for n in range(1, 98) if sum(r[at] for k, r in rows.items() if len(k) <= n) * 10 >= held * 9), 0) if rows else 0
        rows, other = ranked(limit)
        limit = limit or None

    def item(names, row):
        folder = names not in large
        whole, uncertain = folders[names] if folder else (True, large[names])
        return dict(path="/".join(names), kind="folder" if folder else "file", depth=len(names), allocated_bytes=row[1],
                    format="Virtual disk" if not folder and names[-1].endswith(".vmdk") else None, context=context(tree, names),
                    logical_bytes=row[0], files=row[2], share_percent=int(row[at] / total * 1000 + 0.5) / 10,
                    remainder=any(k[:len(names)] == names and k != names for k in rows), complete=whole, sharing_uncertain=uncertain)

    ordered = sorted(rows, key=lambda names: (-rows[names][at], "/".join(names).encode()))
    return dict(root=str(root), context=context(tree, ()), metric=metric, allocated_bytes=sum(f[1][1] for f in files), logical_bytes=sum(f[1][0] for f in files),
                files=len(files), complete=not complete, sharing_uncertain=doubtful,
                depth=dict(limit=limit, automatic=depth is None, deepest=max(map(len, rows), default=0)),
                locations=[item(names, rows[names]) for names in ordered],
                other=dict(files=other[2], allocated=other[1], logical=other[0]))


def rule(owner, kind, risk, evidence, impact, grouping="Store"):
    return dict(owner=owner, kind=kind, risk=risk, evidence=evidence, impact=impact,
                grouping=grouping, extension=False)


def directory_rule(node, files, parent, grand):
    name = node.name
    if name == ".ssh":
        return rule("Private data", "Data", "Protected", name, KEEP, "Sealed")
    if name == ".venv" or "pyvenv.cfg" in files:
        return rule("Python environment", "Environment", "Review",
                    "No verified record of installed packages and local changes", PACKAGES, "Sealed")
    if name == "node_modules":
        npm = ({"package.json", "package-lock.json"} <= parent and ".package-lock.json" in files
               and not {"yarn.lock", ".modules.yaml"} & (parent | files))
        return rule("Node.js dependencies", "Dependencies", "Review",
                    "npm records present · preview checks lock agreement and signs of local edits" if npm else
                    "Missing or unsupported install evidence · inspect local edits manually", PACKAGES, "Sealed")
    if name == "dist" and "package.json" in parent:
        return rule("JavaScript output", "Build", "Review", "Output beside package.json",
                    "Custom build outputs can contain unique files. Verify build scripts.")
    if name == "cache" and node.path.endswith("/.next/cache") and "package.json" in grand:
        return rule("Next.js cache", "Cache", "Rebuildable", "Project cache under package.json",
                    "The next build will regenerate cached output and may be slower.", "Sealed")
    if name == ".next":
        return rule("JavaScript builds", "Build", "Review", name,
                    "Check build outputs and running development servers.")
    if name == ".pytest_cache" and "CACHEDIR.TAG" in files:
        return rule("pytest cache", "Cache", "Rebuildable", ".pytest_cache with CACHEDIR.TAG",
                    "pytest will lose its last-failed and test selection history.", "Sealed")
    if name == ".mcp":
        return rule("MCP workspace", "Data", "Protected",
                    "MCP directory or configuration present. Creator unverified.", KEEP, "Mixed")
    if name == "Downloads":
        return rule(name, "Data", "Protected", name, KEEP, "Mixed")


def file_rule(name, size):
    if name.endswith(".ips"):
        return rule("Crash report", "Log", "Review", f"Diagnostic report suffix · {name}",
                    "May be needed for incident investigation.")
    if name.endswith(".log") and size >= 10 * MIB:
        return rule("Log", "Log", "Review", name, "Check the writer and retention settings.")
    if size >= LARGE:
        if name.endswith(".sqlite"):
            return rule("Database", "Data", "Protected", name, KEEP)
        return rule("Large file", "File", "Unknown", "Large logical size", "Identify the owner before taking action.")


def fingerprint(names):
    if not names:
        return ""
    value = 14695981039346656037
    for byte in json.dumps(sorted(names), separators=(",", ":")).encode():
        value = ((value ^ byte) * 1099511628211) % (1 << 64)
    return str(value)


def diagnosis(kind, repeated, complete):
    if not complete:
        text = ("", "", "", "")
    elif kind in ("Environment", "Dependencies"):
        text = ("Matching package metadata suggests repeated installations." if repeated else
                "Installed dependencies can accumulate across isolated projects.",
                "Distinct platforms or intentionally isolated builds may need separate copies.",
                "Check the creator's environment reuse and lockfile policy. Retire obsolete worktrees after review.",
                "Sharing environments can weaken isolation. Package metadata cannot prove equivalent contents.")
    elif kind in ("Cache", "Build"):
        text = ("Incremental builds or downloads may be retaining generated artifacts.",
                "A dependency or toolchain upgrade can populate a new cache once.",
                "Inspect project references and set a retention or size limit in the owning tool.",
                "Eviction can slow builds and require network access.")
    elif kind == "Log":
        text = ("Logs can occupy substantial space.",
                "A one-time import or a rotated log may also change size.",
                "Inspect the owning application and configure rotation with size and age limits.",
                "Shorter retention reduces diagnostic history.")
    else:
        text = ("This location may contain personal files.",
                "An archive may contain the only copy.",
                "Check ownership, backups and the source application's retention settings.",
                "Removing an unverified item may lose the only copy.")
    return dict(zip(("explanation", "alternative", "prevention", "tradeoff"), text))


def annotate(findings):
    packages = Counter(f["fingerprint"] for f in findings if f["complete"] and f["fingerprint"])
    duplicates = Counter((f["logical_bytes"], os.path.basename(f["path"])) for f in findings
                         if f["rule"]["kind"] == "File" and "/" in f["path"])
    for f in findings:
        kind = f["rule"]["kind"]
        matches = packages[f["fingerprint"]]
        copies = duplicates[f["logical_bytes"], os.path.basename(f["path"])]
        f["diagnosis"] = diagnosis(kind, matches >= 3, f["complete"])
        if not f["complete"]:
            continue
        if matches >= 3:
            f["notes"].append(f"Repeated environment · {matches} matching sets of package names and versions")
        elif kind == "File" and copies >= 2 and "/" in f["path"]:
            f["notes"].append(f"Possible duplicate · {copies} equal names and lengths. Contents unverified.")
        # Fixture mtimes are either fresh or deliberately set to the Unix epoch + 1s.
        if kind in ("Environment", "Dependencies", "Build", "Cache") and f["modified_ns"] == 10**9:
            f["notes"].append("Possibly abandoned · no recorded writes in 90 days")


def inventory(root, tree):
    seen, skipped, findings, boundaries = {}, [], [], []

    def visit(node, parent=frozenset(), grand=frozenset(), sealed=False, grouped=False, mcp=False):
        newest = node.meta.st_mtime_ns
        logical = allocated = 0
        signatures = []
        prior = len(skipped)
        if node.error:
            skipped.append(f"{node.path} ({node.error})")
            return 0, 0, 0
        if node.directory:
            files = {n.name for n in node.children if stat.S_ISREG(n.meta.st_mode)}
            label = None if sealed else directory_rule(node, files, parent, grand)
            mcp = mcp or (not sealed and node.name == ".mcp")
            if label:
                sealed = label["grouping"] == "Sealed"
                grouped = grouped or label["grouping"] != "Mixed"
                if label["kind"] == "Environment":
                    signatures = [d.name for n in contents(node) if n.directory and n.name == "site-packages"
                                  for d in n.children if d.directory and d.name.endswith(".dist-info")]
            if not sealed and files & {"package.json", "pyproject.toml"}:
                boundaries.append(dict(path=node.path or ".", git=False, linked=False, manifest=True))
            for child in node.children:
                if child.directory and child.name in (".Trash", ".Trashes"):
                    continue
                size, blocks, modified = visit(child, files, parent, sealed, grouped, mcp)
                logical += size
                allocated += blocks
                newest = max(newest, modified)
            if not label and not grouped and node.path and logical >= LARGE:
                label = rule("Large directory", "Collection", "Unknown", "Unattributed files",
                             "Review individual files and backups.")
            if label and not (logical or allocated or prior != len(skipped)
                              or label["kind"] in ("Environment", "Dependencies")):
                label = None
        elif stat.S_ISREG(node.meta.st_mode):
            key = (node.meta.st_dev, node.meta.st_ino)
            if key not in seen:
                logical, allocated = seen[key] = (node.meta.st_size, node.allocated)
            label = None if grouped else file_rule(node.name, logical)
        else:
            return 0, 0, 0
        if not label:
            return logical, allocated, newest
        findings.append(dict(path=node.path, rule=label, logical_bytes=logical, allocated_bytes=allocated,
                             device=node.meta.st_dev, inode=node.meta.st_ino, modified_ns=newest,
                             fingerprint=fingerprint(signatures), complete=len(skipped) == prior, notes=[],
                             context="MCP context detected · creator unverified" if mcp else ""))
        return 0, 0, newest

    visit(tree)
    annotate(findings)
    findings.sort(key=lambda f: (-f["allocated_bytes"], -f["logical_bytes"], f["path"]))
    boundaries.sort(key=lambda b: b["path"])
    return dict(root=str(root), metric="allocated", logical_bytes=sum(s for s, _ in seen.values()),
                allocated_bytes=sum(a for _, a in seen.values()), findings=findings,
                complete=not skipped, skipped=sorted(skipped), boundaries=boundaries, docker=[], detectors=[],
                allocation_note="Allocated estimate · APFS clones can share blocks. Recoverable space unknown")
