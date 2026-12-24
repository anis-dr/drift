# Locations, privacy and terminal status

## Saved locations

Run `drift settings --add DIR` to save a location.
The first saved location replaces the Home default. Remove a location with
`drift settings --remove DIR`. Up to 32 canonical directories can be saved.
A parent covers nested locations on its device. A mounted volume underneath
it needs a separate selection. Re-add a replaced directory after checking
its identity. The overview keeps available locations usable when a drive
is offline. An all-location CLI scan refuses unavailable selections and
names the affected path. Override saved locations with `--root DIR` or
`DRIFT_ROOT`. With multiple locations, choose one explicitly for purge
and single-path review. `drift review` can switch among available
locations while retaining its selection.
Multi-root scan JSON includes independent inventories plus combined
logical and allocated totals. Both totals count a shared file identity
once across locations.

## Coverage and privacy

Scans skip symlinks, stay on the selected device and support UTF-8 names.
A report with gaps returns 2. Read `skipped` and `complete` before using a
total. A cancelled interactive scan can return 130. Invalid arguments,
failed actions and unavailable locations return 1. Partial actions can
return 2. A live walk can span concurrent changes. Stop writers before review.

Drift stores locations, protections and explicitly supplied detectors under
`~/.config/drift`. Cleanup records and locks use `DRIFT_STATE_DIR` or
`$XDG_STATE_HOME/drift` (default `~/.local/state/drift`). Keep that directory
private. Receipts can contain paths. Discovery excludes its state and Trash.
A finished `drift analyze` saves the sizes of its largest locations there.
[Growth between scans](history.md#what-is-saved) lists what that holds, how long it
stays and how to turn it off. No other command saves an inventory.

## Terminal status

Clean, Optimize, Analyze and `drift usage` report their state to terminals
that support the OSC 7501 program status sequence. States are working,
waiting for permission, done, idle after cancellation and error. Drift sends
them only to a terminal, never to pipes or JSON. Other terminals ignore them,
and tmux does not pass them on. The terminal decides how to display them.
