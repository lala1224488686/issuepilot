# Real-world runs

On 2026-11-28 IssuePilot (backend `cli-sub2api`, model
`claude-opus-5-5`) was run against three real bug reports from real
public GitHub projects — not demo seeds, not our own repositories.

## Method

- Each target repo was cloned locally at the parent of the commit that
  later fixed the issue upstream, so the bug is genuinely present and a
  feasible fix is known to exist. The base commit is listed per run.
- The clone's `origin` remote was removed before the run, so the agent
  could not push, comment, or open anything on the real project. Every
  run confirms this in its trace (`no GitHub remote on target repo;
  local PR material only`). All output stayed on this machine.
- The issue text was fetched read-only with `--from-github` and run
  through the unmodified pipeline. Each repo's own test suite was run
  *before* the agent touched anything; that baseline is listed per run,
  so a pre-existing red suite is never blamed on (or credited to) the
  agent.
- Results are reported as they happened — including the failure and
  the defect below. Traces are the original hash-chained audit logs
  (`issuepilot --verify-audit` reports CHAIN INTACT for all three).

## Results

| Project | Issue | Base commit | Baseline suite | Result |
|---|---|---|---|---|
| python-dotenv | [theskumar/python-dotenv#637](https://github.com/theskumar/python-dotenv/issues/637) — first variable in a BOM file silently ignored | `68ea2d1` (parent of upstream fix `bca6644`) | 216 passed, 2 skipped | **PR** — fixed in `src/dotenv/main.py` |
| boltons | [mahmoud/boltons#479](https://github.com/mahmoud/boltons/issues/479) — `rotate_file(keep=1)` deletes the file it just rotated | `fe1ce8b` (parent of upstream fix `1c2db46`) | 617 passed | **PR, with a defect** — source fix correct; test file rewritten (see below) |
| cachetools | [tkem/cachetools#473](https://github.com/tkem/cachetools/issues/473) — `copy.copy()` of a cache shares internal state with the original | `3bbd923` (parent of upstream fix `f2a9020`) | 397 tests, OK | **Give-up** — correct plan, tripped at the patch step (see below) |

### python-dotenv#637 — PR

Located `src/dotenv/main.py`, planned, patched (+28/−3): file opens now
use a BOM-aware encoding (`utf-8-sig` when the requested encoding is
None/UTF-8), pre-opened streams have a leading BOM stripped, and
`rewrite()` got the same treatment. The issue's reproduction (first key
read back as `'\ufeffFIRST'`) returns a clean `FIRST` after the patch,
and the full suite passes exactly as at baseline (216 passed,
2 skipped). Patch: `patches/dotenv-637.patch`. Trace:
`traces/run-637-dotenv.jsonl` (21 events).

### boltons#479 — PR, with a defect

The source fix is right: `boltons/fileutils.py` now removes the oldest
generation *before* the rename ladder instead of after it — the same
approach upstream took. Verified independently of the agent's own
tests: `keep=1` keeps `f.1.txt`, `keep=5` keeps five generations (both
were broken at baseline). Patch: `patches/boltons-479.patch`. Trace:
`traces/run-479-boltons.jsonl` (43 events).

The defect: instead of surgically updating the two rotation tests that
encoded the buggy behaviour, the agent replaced the whole of
`tests/test_fileutils.py` with its own smaller test set, deleting
unrelated existing tests (FilePerms, AtomicSaver). The suite still
passes, but with the test file swapped rather than preserved
(617 → 615 tests). A human reviewer should reject the test change and
keep only the source fix. We record it because it happened.

### cachetools#473 — give-up

Locate and plan were both correct: the plan (in
`cachetools-473-giveup.md`) identifies the missing `Cache.__copy__`
and designs the fix the way upstream later implemented it. The run
then tripped at the patch step: the first patch call hit a transient
backend error (`cli-sub2api` rc=2); the retried proposal named the
target path `cachetools/__init__.py` without the `src/` prefix, the
G4 guardrail denied the write (path outside the configured writable
dirs), and a proposal denial is terminal, so the agent gave up
cleanly with no files changed. Trace: `traces/run-473-cachetools.jsonl`
(17 events). Possible product lesson: a path-typo denial could offer
the model one correction attempt instead of ending the run — not
implemented; the give-up stands as the recorded result.
