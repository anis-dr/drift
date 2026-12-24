# Projects and artifacts

## Protect a directory

Run `drift protect PATH` to prevent deletion inside or above a directory.
Paths are relative to the current directory. Use `drift protect --list` or
`drift protect --remove PATH`.
Rules live under `~/.config/drift` independently of the receipts directory.

## Review artifacts with Purge

Run `drift purge` for a live project review. **Tab** cycles through artifacts,
projects, worktrees and repositories. Project boundaries follow the nearest
recognized manifest or Git root. Only checkouts with Git metadata appear in
the worktree and repository views. Drift checks HEAD, objects and refs.
For a linked checkout, it reads the Git directory pointer, common directory
and reciprocal pointer to the same marker. These small metadata files can
be outside the chosen root. Incomplete or symlinked metadata can prevent
identification. A checkout label says nothing about which tool created it.

Use **/** to filter and **e** to show eligible items. Group totals reflect
the filter. **Enter** opens a group and **Backspace** goes up. **Space**
toggles individual eligible artifacts. Group selection requires seven quiet
days of live metadata. Review recent artifacts individually. **v** reviews the selection
from any view, including marks outside the current filter. **Enter** also
reviews from an artifact list. Check every path, consequence and the
logical total before typing the displayed phrase. Each item is rechecked
independently. A skipped item returns status 2. Piped output and
`drift purge --json` only preview. JSON repeats `project_total`,
`checkout_total` and `repository_total` for each member. Never sum
repeated totals. Rust, SwiftPM, Gradle and custom JavaScript outputs stay
review-only.

## Project safeguards

Drift rechecks Git, visible handles, ownership, protection rules and live
membership. A sensitive descendant blocks the entire tree. The checks cover
recognized managed libraries, backups, secrets, databases, media and common
documents. Generated plain text and Markdown can still contain unique work.

- Eligible project caches are limited to `.next/cache`, `.turbo/cache` and
  tagged `.pytest_cache` directories ignored by Git.
- For `node_modules`, preview reads bounded npm metadata. It requires a
  matching project manifest, npm v3 lock and hidden installation record,
  matching flat registry packages and no newer modifications or metadata
  changes. Linked workspaces, conflicting records, pnpm, Yarn, Bun and
  Python environments remain manual reviews. Timestamps and matching
  records cannot prove original package contents or future availability.
