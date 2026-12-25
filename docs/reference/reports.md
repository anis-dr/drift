# Storage reports

## File and app reports

| View | Scope and limits |
| --- | --- |
| `drift installers` | DMG, PKG, MPKG, ISO, XIP and ZIPs with installer or app entries. Source hints include Desktop, Downloads, Homebrew, Mail, Messages, Telegram, WhatsApp, Slack, Discord and cloud folders inside selected roots. |
| `drift downloads --all` | Recursively lists files and archives in Downloads, or the explicit root. Without the flag, lists old direct files. |
| `drift junk` | Browser and communication caches, other app caches, logs, crashes and temporary files. Review in the owning app. |
| `drift files` | Files at least 100 MiB or last modified 90 days ago or earlier. Explicit filters replace that default and combine by intersection. |
| `drift apps` | Bundle versions, storage associations, possible leftovers and review-only uninstall plans. The default includes Home, /Applications and /System/Applications. Custom roots replace these defaults. |
| `drift duplicates` | Explicit opt-in to reading local file data. The overview requests confirmation before starting this review. |
| `drift media` | Photos, RAW, photo library members, exports, video, recordings, audio, documents, MobileSync backups and visible backup trees. |

**Filters** use `--kind`, `--min-mib`, `--max-mib`, `--older DAYS` and
`--newer DAYS`. `drift files -h` lists every value of `--kind`. Any other value
is refused with that list and exit 1. Size means standalone logical length. Dates mean last
modification. Unknown and future times cannot satisfy age filters.
Cloud path recognition includes iCloud, Dropbox, Google Drive, OneDrive
and CloudStorage. A dataless flag indicates a placeholder. Provider paths
without that flag have unknown locality. A local label means no recognized
cloud evidence. Custom sync locations can escape recognition. Drift requests
macOS suppression of placeholder materialization and skips uncertain content
reads. It does not enumerate hidden APFS snapshots or check remote copies.

**Installers** reads the central directory and checks a matching local
header in local ZIPs. It does not extract or run packages. ZIP64, encrypted
or split archives and directories over 4,096 entries or 1 MiB can leave
coverage gaps. Names and structure cannot verify authenticity or prove that
software has been installed.

**Duplicates** groups equal lengths, samples data, hashes survivors and
compares every byte against a group reference. It rechecks file identities and
timestamps and omits unstable groups. This compares regular data forks only.
Permissions, extended attributes and resource forks may differ. Hard-link
aliases count once. A single-link copy with explicit independent allocation
evidence is kept before any other independent copy is suggested for review.
Unknown sharing and clones cannot serve as keepers. Use `drift review` for a
separate live check and keeper selection.

**Applications** associates storage by bundle ID and name. Shared owners,
system locations, incomplete coverage and uncertain matches limit plans.
Associated totals can overlap. Review excluded folders in the owning app.
Drift cannot certify that a folder is unused, scan for
malware or tune the system.

## Understand Scan results

`drift scan`, `drift storage` and `drift discover` run the same scan.
Use `--logical` to sort by length. A sparse virtual disk may legitimately
show **0 B allocated**. Storage sums regular file blocks reported by macOS
(`st_blocks × 512`). Shared APFS extents can count multiple times here.
Analyze additionally accounts for verified full clones.

Discovery recognizes project dependencies, Python and Conda environments,
compiler and package caches, Xcode data, simulators, Docker storage, models,
backups and downloads. It lists individual files from 100 MiB, logs from
10 MiB, and directories with at least 100 MiB of unexplained files. Grouped
stores can absorb files. Nested findings consume their bytes first, so the
parent shows only the remainder. Small unlisted files still count in the total.
Add `--docker` to request separate read-only Docker Desktop usage, the sizes
that Docker calls reclaimable and exited container counts through the local
socket. These figures can overlap VM files.

Three matching sets of Python package names and versions can flag repeated
environments. Equal names and lengths can flag possible duplicates. Check
the actual contents before deciding. Modification dates cannot establish last
use or whether a project has been abandoned.

## Extend discovery

Run `drift scan --detectors tools.json` to replace up to 128 rules for the
location. Later CLI and terminal scans reuse them. Supply a JSON file
containing `[]` to clear them. A protected match inside a grouped artifact
blocks the group at discovery and again during live review. Changing the
detector list invalidates an open confirmation. Directory suffixes match whole
trailing components. File suffixes match the filename. Kinds are `cache`,
`log`, `archive` and `data`. Conflicting rules retain the more restrictive
classification. Extensions cannot authorize cleanup or execute code.

```json
[
  {
    "owner": "Demo compiler",
    "target": "directory",
    "suffix": ".compiler/objects",
    "kind": "cache",
    "impact": "Check the compiler's retention settings."
  }
]
```
