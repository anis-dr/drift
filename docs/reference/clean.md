# Clean caches and logs

Press **Enter** on **Clean** or run `drift clean`. Output stays in the
terminal's scrollback. Drift checks [named jobs](clean-jobs.md) in fixed locations
under your home folder and never walks the rest of it. Named jobs cover app
caches and logs, browsers, cloud and office apps, developer tools, package
managers, utilities and virtual machines. Four more jobs look for the caches,
logs and crash reports of every other app.
Personal files, projects, installers and duplicates are never part of Clean.
Use `drift review` for those.

## Other apps

Named jobs know the app and its exact folders. The jobs under **Other apps**
work by location and leave out what could be more than a cache:

| Job | What it takes |
| --- | --- |
| Other app caches | Folders and files in `~/Library/Caches` |
| Other app logs | Folders and files in `~/Library/Logs` |
| Other app web caches | `Cache`, `Code Cache`, `GPUCache` and similar folders of a web engine in `~/Library/Application Support`, also for each partition |
| Other app crash reports | Finished `.dmp` reports in a web engine's `Crashpad/completed` folder in `~/Library/Application Support` |

The last two take nothing else from `~/Library/Application Support`. Each line
says which of them it means. The job of a named app can include its logs and
finished crash reports too. The list shows every app that these jobs matched,
before Drift asks. **Customize cleanup** keeps any of them. That keeps everything Clean
found in the app's folder, both web caches and crash reports. An app that a
named job covers stays with that job, so its age limit, running programs and
exclusion hold for its other caches too.

## What Clean leaves alone

Drift keeps the folders of macOS, password managers, licences, security and
VPN software, mail, notes and messages, offline media, sync and backup tools,
database clients, AI tools, editors, developer environments and cleanup tools.
Unless a named job covers it, their cache stays. In any other app's folder one
file is enough to keep all of it: a cookie, session, account, document,
download, AI model, program or database. `Cache.db` and similar names count as
a cache. `customers.db` does not. Drift goes by names here and does not read
the files. It also keeps an app's folder while a program with a similar name
is running, or while any of its folders has an open file.

Clean leaves cookies, website storage,
profiles, documents, app group containers, offline music and temporary Office
files, also when they sit inside a cache folder that it knows. Sandboxed apps
are cleaned only by a named job, and only when macOS metadata names the app.
Clean never looks at temporary folders. It does not
guess which apps were removed. `drift apps` lists possible leftovers.

Folders where a tool installs programs and runs them from there are not
caches. A program can keep its only data beside its code. This covers
`~/.npm/_npx`, Yarn's and Bun's global package folders, Corepack and the type
packages that TypeScript installs. No command removes them. Use the tool
itself, such as `npm cache npx rm`. Drift still offers npm's download cache,
logs and prebuilt files. Deno's folder stays wherever `DENO_DIR` puts it. A
relative `DENO_DIR` could be any folder, so then Drift leaves all other apps
alone.

## Review and confirm

```bash
drift clean --dry-run
drift clean --json
drift clean --exclusions
```

In a terminal, Clean lists what it can remove and then asks one question.
Move with the arrow keys and press **Enter** on a choice:

| Choice | What it does |
| --- | --- |
| **Clean now** | Permanently removes your own files from the list. It never asks for administrator access |
| **Include system files** | Removes the system files as well, after macOS has asked for administrator access |
| **Customize cleanup** | Opens the list of exclusions, then shows a new review. Removes nothing |
| **Cancel** | Removes nothing, like **Esc** and **q** |

Each choice shows its number of items and their allocated size. System files
are offered only when there are any. When there is nothing else to remove, the
choice is called **Clean system files** and **Cancel** is marked first.

- Each line of the list shows the job, the number of items and their allocated
  size. Press **D** for every path and the reason of each item that stays, such
  as a running app, an open file, recent use or a protected name.
  `drift clean --dry-run` prints the same without a question.
- **Enter** counts only by itself, after the question has been on the screen
  for half a second and two seconds after the last **Enter**. Until then the
  last line says **Enter in a moment**. A held key, a pasted line and keys that
  were typed during the scan choose nothing. Neither do pipes or the end of
  input.
- A job stops looking after 20 seconds and reports what it could not check.
- A review expires after five minutes, including time spent in the exclusion
  list, at the password prompt or waiting for another Drift. Run Clean again
  after that.
- **q**, **Esc** or Ctrl-C stops at the next entry. Finished removals stand.
  A folder that stopped halfway is reported as partly removed.
- Drift reads your rules again and checks each location under lock just
  before removing it. A location that changed, opened or gained a file since
  the review is kept. So is one whose owning app is running. Tools that run
  through Node, Python or a shell are recognized by the script they run.
- When macOS does not answer a check, the item stays and is listed as not
  checked. Drift never reads a missing answer as idle, healthy or empty.
- "Already clean" means every check finished. Otherwise Drift says that the
  check is incomplete and lists what it could not read.
- The summary counts removed items and their allocated size. The measured
  change in free space is a separate figure. Other apps, snapshots and
  shared blocks also move it.

## Exclusions

Exclusions are saved under `~/.config/drift` and apply at once and to every
later run of Clean, Review, Purge, Uninstall, Optimize and exact paths. Rules
are saved as `job:ID`, `task:ID` or `path:LOCATION`, so a job and a folder
with the same name stay apart. A job covers all of its locations, a location
covers everything in it. Capitals, accents typed in another form, links and
renames that macOS treats as the same name make no difference. If Drift cannot
look up a saved location, it removes nothing and says so. Excluding
`other-app-caches`, `other-app-logs`, `other-app-web-caches` or
`other-app-crash-reports` keeps that kind for all apps without a named job.

These three forms are the only ones. A location is relative to your home
folder or a full path, and `~` is not expanded. If `rules.json` holds a rule
in another form, a job or task that this version does not have, or an unknown
entry, every command that needs the settings stops with an error that names it.
Drift never guesses what such a rule meant, never skips it and never rewrites
it. Correct or remove the entry in `~/.config/drift/rules.json`, then choose
again with `drift clean --exclusions`. If the file becomes invalid while Drift
is removing, it starts nothing more and lists the rest as not started.
Built-in protections always apply and cannot be turned off.

## System files

Two groups of system files need administrator access: system crash reports
and rotated system logs that are at least a week old. They are part of the
same list, exclusions and final check as your own files, and are removed only
with **Include system files**. macOS `sudo` then asks for the password in the
terminal, or for Touch ID if you have set up macOS to use it for `sudo`. Drift
does not change that setup. It never reads or stores the password, never runs
as root itself, and only the listed files use the access.
Each file must still have its reviewed name, identity and change time, and
counts as removed only when the removal finished and the file is gone.
If access is refused, your own files are still removed and the summary says
how many system files were skipped. Ctrl-C at the password prompt starts
nothing. A dry run and JSON output never ask.
One run reviews up to 500 files in each system folder.

## Docker Desktop

If Docker Desktop is installed, Clean also shows what its images, containers,
volumes and build cache take, and how much of it Docker calls reclaimable.
These figures come from Docker on this Mac, are never part of the cleanup or its
totals, and can overlap the disk image. Drift does not start Docker, never asks
an engine on another machine and removes nothing from it. Docker gets at most
two seconds after the scan. Without an answer Clean shows the size of the disk
image on this Mac, or says that the size is unknown. Use Docker's own commands
to free that space. JSON output leaves Docker out.

## JSON output

`drift clean --json` reports `entries` with `path`, `relative`, `group`,
`job`, `kind`, sizes, `eligible`, `reason` and `unknown`, plus `complete` and
`skipped`. `unknown: true` means that the reason is a check without an answer.
`kind` is `cache` or `system`. System entries carry an absolute path and can
only be removed from the interactive list. Preview a cache entry with
`drift clean RELATIVE --kind cache --json`.

## Exit codes

| Exit | `drift clean` | Exact paths, Review, Purge and Uninstall |
| --- | --- | --- |
| 0 | Finished, or cancelled at the question | Everything approved is gone, or a preview finished |
| 2 | Something was kept, partly removed or could not be checked, or you declined administrator access | Only some of it is gone, or a preview could not check everything |
| 1 | The review expired, or a removal failed or could not be confirmed | Nothing was removed, or a removal failed or could not be confirmed |
| 130 | Interrupted | Interrupted |

## Limits

Clean does not empty Trash or clear recent items, Mail downloads, incomplete
downloads, browser service workers, the Go module cache or `.gradle`. It does
not run `brew cleanup` or change Time Machine. Activity checks see only your
own processes. For your own files Drift uses a process list that is at most a
quarter of a second old, and macOS itself then refuses to remove a file that
any program has open. If macOS cannot make that check, Drift removes nothing.
System files are checked with one list per folder, so an app that opens one
after that can still lose it. An empty folder can be removed while a program
is using it. macOS may ask separately before letting the terminal read another
app's data. Without that access the check stays incomplete and exits 2.
