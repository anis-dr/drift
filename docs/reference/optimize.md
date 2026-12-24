# Optimize this Mac

`drift optimize` samples processor use, checks 18 tasks and shows which
would change something. Type `yes` to apply those marked **→**. Each task is
checked again before it runs and gets a record in `drift receipts`.

| Result | Tasks |
| --- | --- |
| Can apply | Quick Look cache, DNS cache, network `.DS_Store` setting, invalid legacy system overrides, home folder permissions, Spotlight |
| Reports only | Saved window states, unused space in Mail, Safari and Messages databases, network connection, periodic maintenance, download history, damaged preferences, Finder shared lists, disk health, launch agents, notification and usage database size |
| Always skipped | Login items. Reading them needs Automation permission. Drift points to System Settings |

Tasks report **Unchanged** when there is nothing to do, **Unavailable** when
this Mac lacks a tool and **Unknown** when something could not be read or
checked. A check without a full answer never counts as healthy, and Optimize
then exits 2. **Applied** means that
Drift checked the result afterwards. macOS gives no result to check for the
Quick Look, DNS and Spotlight requests, so those say **Requested**. Drift
never compacts databases, flushes network routes, runs periodic scripts or
deletes your download history.

Protected paths, saved exclusions and the five-minute expiry apply to every
file a task may change. Exclude a whole task from the list in
`drift clean --exclusions`. Steps that need administrator access use the same
`sudo` prompt as Clean, after a question of their own. Decline it and the
other tasks still run, with exit 2. Optimize works only on your own account.
It refuses `--root` and running as root. The DNS check looks up `example.com`.
Use `--dry-run` or `--json` to check without applying.
