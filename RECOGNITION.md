# How Drift names what it found

Drift can say what a large folder is: a Rust project, a Logic session, a
Photos library, a virtual machine. The name describes the folder. It does not
change sizes, ranking or what any cleanup may remove, and it never says who
caused growth or that space can be freed. A folder that Drift does not know is
listed like any other, without a name.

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
| Environments and package stores | Python and Conda environments, npm, Cargo, Go and Gradle caches, Homebrew |
| Music | Ableton Live, Logic, GarageBand, Pro Tools, Cubase, Kontakt libraries, audio plug-ins. Hints: FL Studio, Reaper, Bitwig, audio files |
| Video | Final Cut Pro, iMovie, Premiere Pro, After Effects, CapCut, Camtasia. Hints: DaVinci Resolve, camera footage, videos |
| Photography | Photos, Lightroom Classic, Capture One catalogs and sessions, camera cards. Hint: RAW photos |
| Design and 3D | Maya, KiCad, InDesign. Hints: Blender, Cinema 4D, Houdini, ZBrush, SketchUp, Rhino, FreeCAD, Fusion, CAD drawings, Photoshop, Illustrator, Sketch, Affinity, Procreate |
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
  around it, as its dependencies or build output.
- CMake, Meson, Bazel, Maven, Gradle, .NET and Terraform describe one build in
  many folders. The outermost one counts.
- A home folder is no project, even with a manifest or a Git checkout in it.
  The same holds for a manifest directly in Documents, Downloads and the other
  folders of macOS in it. Shared caches are not assigned to a project.

## Limits

- Names can mislead. Somebody can create a folder that looks like a project,
  and `build` beside a manifest can hold files that no build makes.
- Drift sees nothing above the scanned folder. A scan that starts inside a
  project does not know the project.
- A folder that macOS does not let Drift read has no name. This is common for
  the Photos library without Full Disk Access.
- Some formats share an extension with other software. Those need a second
  sign, and an Ableton set without its project folder stays unknown.
- At most three kinds and three signs are kept for one folder.
- A Git submodule is named by its manifest only. A repository that was
  installed as a dependency is part of the dependencies.

## Checks

[Native cases](tests/native/context_tests.blood) hold a listing for every kind
above, in every rotation and its reverse, with 44 that must stay unknown. They
check nesting, home folders, real Git layouts on disk and that a folder without
evidence uses no heap memory. [Two models](proofs/context_tests.blood) state
the rules independently: 8,192 nestings of three folders and 3,072 listings
with Git evidence. Taking the closest recognized folder as the owner must fail
the first one. The models cover the rules for these inputs. They do not show
that the list of formats is complete or that a name tells the truth.
