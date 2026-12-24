# How Drift names what it found

These rules say what a large folder is: a Rust project, a Logic session, a
Photos library, a virtual machine. `drift analyze`
[shows the names](docs/reference/analyze.md#names-of-projects-and-apps). A name
describes the folder. It does not change sizes, ranking or what any cleanup may
remove, and it never says who caused growth or that space can be freed. A
folder that Drift does not know has no name.

## Evidence

For each folder, Drift looks at the folder's name and the names and kinds of
its direct entries, which the scan has already read. It opens no document and
runs no program. Only a folder with a `.git` entry costs a few more reads, to
check Git's own metadata. Where projects are kept does not matter.

Every name comes with what was seen and how much that shows.

| Basis | Meaning | Example |
| --- | --- | --- |
| `verified` | Git's metadata was checked, including the link back from a worktree | Git checkout |
| `strong` | A manifest, or the entries that a format or tool writes | `Assets` with `ProjectSettings` is a Unity project |
| `hint` | Files of a known format lie directly in the folder | Contains Blender files |

A package extension alone is not enough. A folder named `Song.logicx` without
the contents that Logic writes stays unknown, and so does half of a pair such
as `Audio Files` without a session. Links are not evidence.

## What is recognized

| Area | Recognized |
| --- | --- |
| Code | JavaScript, Deno, Rust, Python, Go, Ruby, PHP, Swift, Xcode, Maven, Gradle, Scala, Clojure, Dart and Flutter, .NET, Elixir, Erlang, CMake, Meson, Bazel, Zig, Haskell, OCaml, Julia, R, Blood, Nix, Terraform, Compose, PlatformIO. Hint: Jupyter notebooks |
| Git | Checkouts, linked worktrees, bare repositories |
| Environments and package stores | Python and Conda environments, npm, Bun, Deno, Cargo, Go, Gradle, Dart, Swift and Ruby package folders, Homebrew, code editor extensions |
| Build folders and caches | Xcode build data, CMake build folders, and any folder that its tool marks with `CACHEDIR.TAG` |
| Music | Ableton Live, Logic, GarageBand, Pro Tools, Cubase, Kontakt libraries, audio plug-ins. Hints: FL Studio, Reaper, Bitwig, audio files |
| Video | Final Cut Pro, iMovie, Premiere Pro, After Effects, CapCut, Camtasia. Hints: DaVinci Resolve, camera footage, videos |
| Photography | Photos, Lightroom Classic, Capture One catalogs and sessions, camera cards. Hint: RAW photos |
| Design and 3D | Maya, KiCad, InDesign. Hints: TouchDesigner, Blender, Cinema 4D, Houdini, ZBrush, SketchUp, Rhino, FreeCAD, Fusion, CAD drawings, Photoshop, Illustrator, Sketch, Affinity, Procreate |
| Games | Unity, Unreal Engine, Godot, GameMaker, Defold, Steam libraries. Hint: Roblox |
| Models | Ollama, Hugging Face, Core ML, folders with weights and their configuration, image generation folders. Hints: safetensors, GGUF |
| Virtual machines and devices | UTM, Parallels, VMware, VirtualBox, Lima, Tart, Docker disks, Android and Apple simulators, sparse disk images. Hints: virtual disks, disk images |
| Apps and libraries | Applications, Music, TV, Calibre, Zotero, Obsidian, iPhone and iPad backups |

## Which project a folder belongs to

- The nearest project counts, and the one around it is given too. A package
  in a repository or a worktree inside a checkout has its own name.
- A hint describes only its own folder, not what is below it.
- Apps, media packages, virtual machines and package stores keep everything
  inside them. An app inside an app is not listed as a second one.
- Manifests in `node_modules`, `site-packages` and folders that a build tool
  fills beside its manifest open no project. Such a row belongs to the project
  around it, as its dependencies or build output. Only names that the tool
  chooses count. `build` beside a `package.json` often holds scripts or icons,
  so it is not called build output, and `bin` needs a .NET project file.
- A mark that a tool leaves, such as `CMakeCache.txt` or `CACHEDIR.TAG`, names
  a folder only when no project is found in it.
- CMake, Meson, Bazel, Maven, Gradle, .NET and Terraform describe one build in
  many folders. The outermost one counts.
- A home folder is no project, even with a manifest or a Git checkout in it.
  The same holds for a manifest directly in Documents, Downloads and the other
  folders of macOS in it. Shared caches are not assigned to a project.

## Limits

- Names can mislead. Somebody can create a folder that looks like a project,
  and `dist` beside a manifest can hold files that no build makes.
- Drift sees nothing above the scanned folder. A scan that starts inside a
  project does not know the project.
- A folder that macOS does not let Drift read has no name. This is common for
  the Photos library without Full Disk Access.
- Some formats share an extension with other software. The Alloy language uses
  `.als`, and GPU compilers use `.hip` and `.ptx`. An Ableton set needs its
  project folder and a Pro Tools session needs a second sign. Houdini is known
  only by `.hipnc` and `.hiplc`, so a folder with `.hip` files stays unknown.
- `build` folders of web, Python and Xcode projects have no name of their own.
- At most three kinds and three signs are kept for one folder.
- A Git submodule is named by its manifest only. A repository that was
  installed as a dependency is part of the dependencies.

## What the rules were compared with

The rules were compared with the listings of 429 public repositories (names and
kinds only) and with projects that command-line tools made in empty folders.

| Evidence | Formats |
| --- | --- |
| Folders in public repositories | Logic, GarageBand, Ableton, Pro Tools, Camtasia, Lightroom, Core ML, KiCad, TouchDesigner, Unity, Unreal, Godot, GameMaker, Defold and most code manifests |
| Made by the tool itself | Git checkouts, worktrees and bare repositories, uv environments, `CMakeCache.txt`, `CACHEDIR.TAG`, sparse disk images, package folders of npm, Bun, Cargo (Git), Swift and Ruby |
| Source or documentation of the format | [Lima](https://github.com/lima-vm/lima/blob/master/website/content/en/docs/dev/internals.md), Tart, UTM, Hugging Face, Ollama, Calibre, Dart, code editor extensions, [Parallels](https://parallels.github.io/vagrant-parallels/docs/boxes/base.html), [HIP](https://clang.llvm.org/docs/HIPSupport.html), [Capture One](https://support.captureone.com/hc/en-us/articles/360002521878) |
| Descriptions by users only | Photos, Final Cut Pro, TV and CapCut |
| Not compared with a real folder | Auto-save folders of Premiere Pro and After Effects, Cubase, Maya, Zotero, Steam, Android and Apple simulators, iPhone backups, Xcode build data, Cargo's registry, Deno's npm folder |

Formats that are missing here were not compared either. A repository leaves out
what Git ignores, so these listings say little about caches and build output.
No project was opened in its app.

## Checks

[Native cases](tests/native/context_tests.blood) hold a listing for every kind
above, in every rotation and its reverse, with 61 that must stay unknown. They
check nesting, home folders, real Git layouts on disk and that a folder without
evidence uses no heap memory. They also hold the short and full
name of rows on pages at several depths. [Two models](proofs/context_tests.blood) state
the rules independently: 8,192 nestings of three folders and 3,072 listings
with Git evidence. Taking the closest recognized folder as the owner must fail
the first one. The models cover the rules for these inputs. They do not show
that the list of formats is complete or that a name tells the truth.
[Broken decisions](VERIFICATION.md#broken-decisions) include 15 of these rules.

## Cost

`python3 tests/context_cost.py` measures the names alone, in memory and in CPU
time, for many small folders, one large folder, projects and nested projects.
`--make DIR` writes the same shapes to disk, to compare two builds of Drift.
