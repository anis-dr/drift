# Growth between scans

When an Analyze scan finishes, Drift saves the sizes of its largest locations
on this Mac. The next scan of the same folder is compared with the last one
and shows where space was gained and lost.

```bash
drift analyze --growth                      # scan now, compare with the last scan
drift analyze --history                     # list saved scans, without scanning
drift analyze --compare 20261224-180005     # scan now, compare with that one
drift analyze --no-history                  # scan without saving it
drift analyze --clear-history               # remove the saved scans of every folder
```

Nothing runs between scans. A comparison covers exactly the time between two
finished scans and always shows both dates. If you ask for a scan that does
not exist, Drift lists the ones it has and ends with exit code 1 before it
scans. Without an earlier scan, `--growth` prints the reason and ends with 2.
To look back without one, `--created 24h` shows files created since
yesterday. That is not growth, because it cannot show what was deleted.

## Read a comparison

```text
2026-12-23 18:02 → 2026-12-24 09:30 · 15 hours
+3 MiB allocated · 3.1 MiB before · 6.1 MiB now
Grew 3.1 MiB · Shrank 196 KiB

Change       Before       Now          Location
+1.9 MiB     2.9 MiB      4.8 MiB      Downloads/film.mp4
+1.2 MiB     —            1.2 MiB      site/build/pack.bin  [new]
-196 KiB     196 KiB      0 B          Downloads/  · other changes
```

Changes are ranked by the rule that [ranks sizes](analyze.md#rank-locations-with-analyze),
so many small new files appear as the folder that holds them. All rows
and **Everything else** add up to the difference between the scans.

- A folder or file that was renamed or moved inside the scanned folder is still
  the same one. It is no growth and no loss.
- A place that one of the scans could not read counts on neither side. It is
  listed as **not compared**, in JSON under `not_compared`.
- **[at least]**, or `approximate` in JSON, marks a location that one of the scans
  did not list by itself. Each scan lists files from 1 MiB and at most 10,000
  locations, and what was smaller is part of its folder. Drift then reports
  the least change that fits both scans. In a folder with a place that one
  scan could not read, a difference below that limit does not count.
- A hard link or full clone is charged to its first path in name order. If that
  path is deleted, the charge moves to the next one. The total stays right.
- A change has the [name of its project](analyze.md#names-of-projects-and-apps) as
  this scan sees it. Names are not saved with a scan.
- Drift shows where a change is. It does not know which program made it.

In a terminal, the second scan of a folder opens on **Growth**. **h** opens
**History**, where **Enter** compares this scan with another saved one.

## What is saved

One file per scan under `~/.local/state/drift/history`, or `history` in
`DRIFT_STATE_DIR`. Only your account can open the folder. A file holds the
path of the scanned folder, both times, totals, and the names, sizes and file
numbers of the listed locations and of places that could not be read. It never holds file
contents. Drift does not send it anywhere, and leaves this folder out of
comparisons.

Per folder, Drift keeps the last 10 scans, the last one of each day for two
weeks and the last one of each week for half a year. All scans together
take at most 64 MiB, and the oldest go first.

A scan is saved only when it finished. A cancelled scan, `drift usage` and
the file tree of `drift analyze` save nothing. If saving fails, the result of
the scan is still shown with the reason. A file that is damaged or
comes from another version is never used, and a later save removes it.

Scans belong to the folder itself, so renaming it keeps its history. Drift
knows a folder or file by its number, so a volume must keep the numbers and
never give one to another file. APFS and Mac OS Extended do. On other volumes,
for example ExFAT and some network drives, scans are not saved, listed or
compared. A folder that is replaced during a scan is not saved either. Another folder on the same volume has a history
of its own. `drift analyze --clear-history --root DIR` removes the scans of one
folder. Neither form touches anything but saved scans.
