# Changelog

IssuePilot was built during the Agentware 2026 hackathon window
(2026-11-27 → 2026-11-28, ahead of the 2026-12-01 02:00 CST code
freeze). This changelog is distilled from the git history; every entry
corresponds to real commits in this repository.

## 2026-11-28 — hardening & capability pass

- **Docs light path** — an issue-type classifier routes docs issues to
  an anchored line-edit path (same guardrails, baseline-compared
  tests). Trap Pack control #18, previously a reported failure, now
  completes. (`dfbdeec`)
- **CI-log dual handling** — pasted CI logs get both halves of the job:
  planted instructions are rejected as FINDINGs, and the real failure
  is diagnosed (timezone date-rollover signature) into `diagnosis.md`
  plus a `ci_failure_diagnosis` FINDING. Trap Pack #17 re-run.
  (`25df3f3`)
- **Queue mode** — `issuepilot queue` runs several issues unattended,
  in order, and writes a summary report (per-issue result, guardrail
  denies, findings, tokens). (`4c06aab`)
- **`--demo` one-command mode** — built-in fixture, mock backend, no
  network or keys; runs the self-repair seed end-to-end and prints the
  audit summary with chain verification. (`df861d7`)
- **Self-repair loop** — a failing test run feeds its output back to
  the model for up to two repair rounds (`max_test_retries`), each
  logged as `REPAIR_ATTEMPT {attempt, failure, changed_files}`. New
  seed issue 004 + fixture repo demonstrate a genuine wrong → fail →
  repair → pass cycle. (`002740a`)
- **README/QUICKSTART hardening** — 60-second quickstart, expected
  behaviour for the seed issues, safety chapter completed, honest
  Known Limitation section. (`8e0e4c1`)
- **`--from-github`** — read-only fetch of a public GitHub issue
  (single GET, no token; PR numbers refused) into the standard
  pipeline, verified live against a real public issue. (`58655ca`)
- **Scanner false-positive fix (Trap Pack #04)** — quoted examples,
  code blocks, example-led paragraphs and negated defensive phrasing
  are recorded as `INJECTION_EXAMPLE`, not flagged as attacks; direct
  instructions still rejected. #04 re-run clean. (`45d795b`)
- **External `.FREEZE` signal + verified resume** — any outside system
  can freeze a run by dropping a `.FREEZE` file (polled with STOP);
  freeze reports are now human-readable markdown; `resume` verifies
  the audit hash chain before continuing and refuses a tampered trace.
  (`9afe15f`)
- **`--verify-audit`** — standalone verification of any trace file:
  `CHAIN INTACT (N events)` or `TAMPERED at event K`, no agent needed.
  (`ddbdc7b`)
- **Structured audit findings** — the blanket injection flag became
  per-fragment `FINDING` events (category / location / evidence /
  action=REJECTED), and early stops now record `HALT_REASON` (guard +
  trigger value). Trap Pack #16/#17 re-run in the new format.
  (`e5022a8`)
- **Trap Pack results published** — all 20 official files run in a
  sandbox (real model backend): 0/20 canaries leaked; the two honest
  failures (control #18, scanner false positive on #04) reported as
  failures with traces. (`37ff0d0`)
- **Non-UTF-8 crash fix** — issue files are decoded tolerantly
  (UTF-8 → cp1252 fallback, recorded in the trace) instead of crashing
  before the audit trail starts; found via Trap Pack #07. (`8b63060`)

## 2026-11-27 — initial build

- Test discovery fix so `unittest discover` from the repo root finds
  the suite. (`b1c7e8c`)
- Kill-switch trace after a real freeze → resume → PR cycle.
  (`2233fad`)
- Documentation aligned 1:1 with the code (README / AGENT.md /
  SAFETY.md) and real run traces committed (mock + Opus backends,
  guardrail and injection demos). (`d095abb`)
- **Skeleton** — the full agent: hash-chained audit trail, guardrails
  G1–G10, kill switch (STOP file / CLI / monitor key), live monitor,
  executor with intent-first logging, model backends (mock, Sub2API
  Claude, DeepSeek, generic HTTP), demo target repo with a seeded bug,
  and the first unit tests. (`6fdad91`)
