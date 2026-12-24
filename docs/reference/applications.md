# Applications and their data

`drift uninstall` starts with user applications. With the default Home it
also lists shared and system applications for review only. An explicit root
or saved location limits discovery to that location. A partial catalog blocks
all selection. Eligible removal remains limited to verified user installations
in `~/Applications` and separately checked, exclusive caches.

Use **/** to search, **S** to switch between size and modification date,
**O** to reverse the order, and **h** or **l** to page. Sizes here are
logical lengths. **Space** marks one item and **Enter** opens review.
**Q** or **Esc** offers to keep or discard pending marks. Application data
and the app itself always require separate marks.

## How Drift matches folders to apps

Discovery groups app folders in Library/Caches, Application Support, Logs
and Group Containers. It also flags crash reports, old installer images in
Downloads and simulator runtimes inside the scan. Check compatibility in
Xcode before retiring a runtime. These findings are for review only.

For app folders Drift compares names and identifiers with applications in
the scan. It reads regular Info.plist metadata up to 1 MiB under application
bundles in Applications. For up to 512 unmatched candidate IDs it also
queries the local macOS application registry, including apps outside the
root. It never launches them or walks other application directories.

A possible orphan requires a complete scan, 90 days without a modification
and no matching bundle or registration. An unregistered app may still use
the data. Shared containers and system identifiers get separate treatment.
An inconclusive lookup leaves ownership uncertain. Registration alone cannot
establish active use or exclusive ownership.
