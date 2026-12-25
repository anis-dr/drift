"""What it costs to name folders, apart from the scan that reads them.

A small program with the real rules of src/context names generated listings in
memory. It opens no folder, so its figures hold no disk or traversal time. The
CPU time of a run that only loads the listings is taken away. The lowest of
several runs counts, since a busy Mac can only add to it.

  python3 tests/context_cost.py                 measure every shape
  python3 tests/context_cost.py --find          and compare with /usr/bin/find
  python3 tests/context_cost.py --make DIR      write the shapes as empty files

--make needs a folder that does not exist. Use its trees to compare two release
binaries of Drift, with and without names, for the cost in a real scan."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent
# Endings and names as in ordinary folders, none of them a sign.
PLAIN = ["index.html", "notes.txt", "style.css", "report.pdf", "Makefile", "data.csv", "LICENSE", "déjà vu.txt",
         "module.min.js", "main.c", "Screenshot 2026-05-01 at 10.00.00.png", "archive.tar.gz", "holiday.heic",
         "0123456789abcdef0123456789abcdef01234567", ".DS_Store"]
DRIVER = '''namespace drift

priv struct Folder { path: str, name: str, entries: Vec<std.sys.DirEntry> }

priv fn read_folders(file: str) -> Vec<Folder> needs { std.sys.Fs } fails { std.sys.IoError, std.Malformed } {
    let out: Vec<Folder> = []
    let text = std.sys.Fs.read_text(file)?
    for line in text.lines() {
        let rest = line[1..line.len()].clone()
        if line.byte(0) == '>' {
            out.push(Folder { path: rest, name: if (try rest.rsplit_once("/")) is .Ok(p) { p.after.clone() } else { rest.clone() }, entries: [] })
        } else {
            out[out.len() - 1].entries.push(std.sys.DirEntry { name: rest, kind: if line.byte(0) == '/' { .Dir } else { .File } })
        }
    }
    out
}

pub fn main() needs { std.sys.Host } fails { std.sys.IoError, std.Malformed } {
    let args = std.os.args()
    let mode = args[0].clone()
    let folders = read_folders(args[1])?
    let rounds = std.num.parse_i64(args[2]) ?? 0
    // Marks as a scan would hold them, for the rows that ask for their project.
    let chains: Vec<Vec<ContextMark>> = []
    if mode == "place" {
        let known: Map<str, Recognition> = Map.new()
        for f in folders { if recognize(f.name, f.entries, 0) is .Some(r) { known.insert(f.path.clone(), r) } }
        for f in folders {
            let chain: Vec<ContextMark> = []
            let at = ""
            let parts = f.path.split("/")
            for i in 0..parts.len() {
                at = if i == 0 { parts[i].clone() } else { "$at/${parts[i]}" }
                if known.lookup(at) is .Some(r) { chain.push(ContextMark { depth: i + 1, found: r }) }
            }
            chains.push(chain)
        }
    }
    let answers: u64 = 0
    for _ in 0..rounds {
        if mode == "name" {
            for f in folders { if recognize(f.name, f.entries, 0).is_some() { answers += 1 } }
        } else {
            for i in 0..folders.len() { if context_of(folders[i].path, chains[i]).is_some() { answers += 1 } }
        }
    }
    std.sys.Stdio.write_out(std.bytes.of_str("$answers\\n"))?
}
'''


def shapes(scale):
    """Each shape as a list of (folder, files, folders). Parents come first."""
    plain = lambda i, n: [f"{i + k}-{PLAIN[(i + k) % len(PLAIN)]}" for k in range(n)]
    small = [("top", [], [f"f{i}" for i in range(scale)])]
    small += [(f"top/f{i}", plain(i, 5), []) for i in range(scale)]
    projects = [("top", [], [f"p{i}" for i in range(scale // 4)])]
    made = ["package.json", "Cargo.toml", "pyproject.toml", "go.mod"]
    for i in range(scale // 4):
        projects += [(f"top/p{i}", ["README.md", made[i % 4], ".gitignore"], ["src", "node_modules"]),
                     (f"top/p{i}/src", plain(i, 6), []), (f"top/p{i}/node_modules", [], ["left"]),
                     (f"top/p{i}/node_modules/left", ["index.js", "package.json"], [])]
    nested = []
    for i in range(scale // 64):
        path = f"n{i}"
        for depth in range(16):
            nested.append((path, [made[depth % 4], *plain(depth, 4)], ["in"] if depth < 15 else []))
            path += "/in"
    return {
        "small": small,
        "flat": [("flat", [f"IMG_{i:06}.txt" for i in range(scale * 5)], [])],
        "media": [("media", [f"IMG_{i:06}.CR3" for i in range(scale * 5)], [])],
        "projects": projects,
        "nested": nested,
    }


def make(target, trees):
    target.mkdir()
    for shape, folders in trees.items():
        for path, files, inside in folders:
            here = target / shape / path
            here.mkdir(parents=True, exist_ok=True)
            for name in inside:
                (here / name).mkdir()
            for name in files:
                (here / name).touch()


def build(folder):
    (folder / "src").mkdir()
    (folder / "package.blood").write_text('Package {\n    name: "drift"\n    entry: "drift.main"\n}\n')
    for file in sorted((ROOT / "src/context").glob("*.blood")):
        if file.name == "rows.blood":  # It asks a finished scan, which this program has not.
            continue
        (folder / "src" / file.name).write_text(file.read_text())
    (folder / "src/driver.blood").write_text(DRIVER)
    out = folder / "driver"
    env = dict(os.environ, BLOOD_CC="/usr/bin/clang")
    done = subprocess.run(["blood", "build", "--release", "-o", out], cwd=folder, env=env, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(done.stdout + done.stderr)
    return out


def cpu(command):
    with subprocess.Popen(command, stdout=subprocess.PIPE) as proc:
        said = proc.stdout.read()
        _, status, used = os.wait4(proc.pid, 0)
        proc.returncode = os.waitstatus_to_exitcode(status)
    if proc.returncode:
        raise ValueError(f"{command[0]} ended with {proc.returncode}")
    return used.ru_utime + used.ru_stime, said


def measure(scale, trials, walk):
    trees = shapes(scale)
    with tempfile.TemporaryDirectory(prefix="drift-context-cost-") as temp:
        temp = Path(temp)
        driver = build(temp)
        if walk:
            make(temp / "trees", trees)
        for shape, folders in trees.items():
            listing = temp / f"{shape}.txt"
            listing.write_text("".join(f">{path}\n" + "".join(f"/{d}\n" for d in inside) + "".join(f"-{f}\n" for f in files)
                                       for path, files, inside in folders))
            entries = sum(len(files) + len(inside) for _, files, inside in folders)
            rounds = max(1, 4_000_000 // entries)
            best = {}
            for _ in range(trials):
                for mode, times in (("name", 0), ("name", rounds), ("place", 0), ("place", rounds)):
                    took, said = cpu([driver, mode, listing, str(times)])
                    best[mode, times] = min(best.get((mode, times), (took, int(said))), (took, int(said)))
            name, place = ((best[mode, rounds][0] - best[mode, 0][0]) * 1e9 / rounds for mode in ("name", "place"))
            row = {"shape": shape, "folders": len(folders), "entries": entries, "named": best["name", rounds][1] // rounds,
                   "name_ns_per_entry": round(name / entries, 1), "name_ns_per_folder": round(name / len(folders)),
                   "place_ns_per_row": round(place / len(folders))}
            if walk:
                found = min(cpu(["/usr/bin/find", str(temp / "trees" / shape), "-size", "+1"])[0] for _ in range(trials))
                row["find_ns_per_entry"] = round(found * 1e9 / entries)
            print(json.dumps(row), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--make", type=Path, metavar="DIR")
    parser.add_argument("--find", action="store_true")
    parser.add_argument("--scale", type=int, default=8000, help="folders in the shape of small folders")
    parser.add_argument("--trials", type=int, default=5)
    args = parser.parse_args()
    if args.scale < 64 or args.trials < 1:
        parser.error("--scale must be 64 or more and --trials 1 or more")
    if args.make:
        make(args.make, shapes(args.scale))
    else:
        measure(args.scale, args.trials, args.find)


if __name__ == "__main__":
    main()
