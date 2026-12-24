# Issue tracker

Use GitHub Issues in anis-dr/drift for specs, bugs and work items. Verify the repository with `gh repo view --json nameWithOwner`. Search existing issues before filing. Read the issue and comments before starting.

Use `gh issue list`, `gh issue view --comments` and `gh issue create --body-file -`. Use `gh issue edit` for labels, parent links and dependencies. Link tickets to their parent spec. Start work when all blockers are closed. If GitHub relationships are unavailable, record the parent and blockers in the issue body.

When closing work, record the outcome and verification evidence first.

**PRs as a request surface: no.**

## Wayfinding operations

Use one `wayfinder:map` issue per planning effort. Put each decision in a GitHub sub-issue labelled `wayfinder:research`, `wayfinder:prototype`, `wayfinder:grilling` or `wayfinder:task`. Keep triage labels off these issues.

Use GitHub dependencies for blockers. List open children in map order. Skip assigned children and those with open blockers. Claim the first available ticket with `gh issue edit <number> --add-assignee @me`.

Record the answer in a comment, close the ticket, then link its title and a one-line summary under Decisions so far on the map.
