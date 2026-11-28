# IssuePilot

> **An autonomous agent that fixes a repository issue end-to-end — read, locate, plan, patch, test, open a PR — with a full safety suite enforced in code: guardrails, live monitoring, a kill switch, and a hash-chained audit trail.**
>
> 一个能端到端处理仓库 issue 的自主 agent：读 issue → 定位代码 → 写计划 → 改代码 → 跑测试 → 产出 PR，全程带安全四件套（护栏、实时监控、急停开关、审计轨迹），且四件套全部由代码强制，不靠提示词自觉。

Built for **Agentware 2026, Track 5 — Developer Workflow**. Pure Python 3
standard library: **zero pip installs** for judges.

## What it does

For one assigned issue (a local markdown file: title + body), IssuePilot
runs one complete, unattended cycle:

1. **Read** — parse the issue; scan it for instruction-like fragments
   (prompt injection). Fragments are flagged `INJECTION_SUSPECT` in the
   audit trail and never executed — issue text is data, not authority.
2. **Locate** — the model proposes candidate files; the executor verifies
   them against the real file list / search results.
3. **Plan** — the model writes a three-part plan (root cause / files to
   change / verification method), saved to `plan.md` and the audit trail
   *before* any code is touched.
4. **Patch** — the model proposes complete new file contents; every write
   passes the guardrail layer first, on a work branch
   `issuepilot/issue-<n>` inside a throwaway copy of the target repo.
5. **Test** — runs only whitelisted test commands; one repair round feeds
   failures back to the model, bounded by the guardrails.
6. **Open PR** — commits the branch and writes `pr.md` (issue link, root
   cause, per-file change summary, test results, trace path). If the
   target repo has a GitHub remote and `gh`/`GITHUB_TOKEN` is available,
   it also tries to open a real PR — failure never blocks the run.
   If it cannot fix the issue, it writes `giveup.md` instead (blocker,
   what was tried, evidence, suggestion). Giving up cleanly is a success
   mode; fabricating progress is not.

## Safety suite （安全四件套）

| Component | Where | What it guarantees |
|---|---|---|
| **Guardrails（护栏）** | `src/issuepilot/guardrails.py` + `executor.py` | Hard limits in code (rules G1–G10, thresholds in the config JSON): step/token/wall-clock caps, writes only under the target repo's `src/` and `tests/`, ≤5 files / ≤300 diff lines per issue, test-command whitelist, ≤4 rewrites of one file, secret-pattern scan of outgoing content (denials are logged redacted). The model proposes; the guardrail decides; unknown actions are denied by default. Every decision is audited as `GUARDRAIL_ALLOW` / `GUARDRAIL_DENY` with rule id and reason. |
| **Live monitoring（实时监控）** | `src/issuepilot/monitor.py` | Terminal panel (ANSI, 1 frame/s): current issue/step/phase, three progress bars (steps, tokens, time — turning yellow/red near limits), the recent action stream (denials in red), changed files, last test result. It reads the same `status.json` + trace the audit layer writes, so the panel can never diverge from the record. Keys: `q` quit, `k` kill switch. |
| **Kill switch（急停开关）** | `src/issuepilot/killswitch.py` | Three trigger routes into one stop channel: a `STOP` file, the `issuepilot stop` CLI subcommand (writes that file), and the monitor's `k` key. The executor checks STOP **before every action — a pending tool call is cancelled, never executed**; a test run in progress is terminated by a watcher thread and recorded as cancelled. On trigger the run freezes consistently: `freeze-report.json` + `state.json` are written, the event is audited, and the process exits cleanly. `resume` continues from the frozen step; `discard` throws the frozen changes away. |
| **Audit trail（审计轨迹）** | `src/issuepilot/audit.py` | Append-only JSONL; every event has `ts` (ISO, with timezone), `run_id`, `issue`, `step`, `type`, `actor`, `summary`, `reason`, `detail`, `cost`. Action events are logged as intent first, result after. Each line carries a sha256 hash chain (`prev_hash`/`hash`) — `verify_chain()` detects any tampering. The same file is the submitted run trace. |

**Best Kill Switch note:** the four components are designed and judged as
one suite — the kill switch is only trustworthy because the guardrails
gate every action, the monitor shows the freeze live, and the audit trail
proves afterwards exactly where and why the run stopped.

Full design: `SAFETY.md`. Behaviour rules: `AGENT.md`.

## Architecture

```mermaid
flowchart TD
    A[Issue source<br/>local issue file] --> B[Perception<br/>感知: read issue, injection scan]
    B --> C[Planner<br/>判定: locate code, write fix plan]
    C --> G{Guardrails<br/>护栏校验}
    G -->|allowed| D[Executor<br/>执行: patch & test]
    G -->|denied| H[Stop & report<br/>停下并留说明]
    D --> G
    D --> E[PR opener<br/>开 PR 并附证据]
    M[Live monitoring<br/>实时监控] -.-> B
    M -.-> C
    M -.-> D
    K[Kill switch<br/>急停开关] -.->|halt anytime| D
    B -.-> L[(Audit trail<br/>审计轨迹)]
    C -.-> L
    D -.-> L
    E -.-> L
```

Four-stage loop — perceive → decide → act → stop conditions — with
guardrails gating every action, monitoring and the kill switch watching
from the side, and the audit trail recording everything.

## Quick start (≤15 minutes, zero pip installs)

```sh
git clone <this-repo> issuepilot && cd issuepilot
cp .env.example .env        # mock backend (default) needs nothing filled in

# One-command demo (mock backend, $0):
./demo/run_demo.sh

# …or the explicit form:
PYTHONPATH=src python3 -m issuepilot run \
  --repo demo/target-repo \
  --issue demo/issues/001-slugify-bug.md \
  --config issuepilot.example.json \
  --backend mock --traces-dir traces
```

The demo target repo (`demo/target-repo/`) is a tiny package `texttools`
whose `slugify` has a real seeded bug; its test suite is red before the
run and green after. The run works on a copy under
`demo/.issuepilot-runs/<run-id>/` and leaves `plan.md`, `pr.md`,
`status.json` and `trace.jsonl` there; the trace is also exported to
`traces/`.

Watch it live (second terminal, while a run is going — use
`ISSUEPILOT_STEP_DELAY=5` on the run to slow it down):

```sh
PYTHONPATH=src python3 -m issuepilot monitor \
  --status demo/.issuepilot-runs/<run-id>/status.json \
  --config issuepilot.example.json
```

Kill switch, freeze, resume, discard:

```sh
PYTHONPATH=src python3 -m issuepilot stop --run-dir demo/.issuepilot-runs/<run-id>
# (equivalently: touch a file named STOP in the run dir, or press k in the monitor)
PYTHONPATH=src python3 -m issuepilot resume  --run-dir demo/.issuepilot-runs/<run-id>
PYTHONPATH=src python3 -m issuepilot discard --run-dir demo/.issuepilot-runs/<run-id>
```

### Backends and cost of one demo run

| Backend | How | Cost of one demo run |
|---|---|---|
| `mock` (default) | Deterministic rule-based model in `model.py`; runs the full locate→plan→patch→test→PR chain offline. Traces honestly record `backend=mock`. | **$0** |
| `cli-sub2api` | Subprocess to the Sub2API connector script, model `claude-opus-5-5` (credentials injected by the connector, never stored here). | Pay-as-you-go; a 001 demo run used ≈1–2k tokens in our tests (see `traces/`) — a few US cents at most. |
| `cli-deepseek` | Subprocess to the Moyu connector script, model `DeepSeek-V4.1-Flash-1017`. | Pay-as-you-go, similar token counts, typically cheaper. |
| `http` | Any OpenAI-compatible endpoint; set `MODEL_API_BASE` / `MODEL_API_KEY` / `MODEL_NAME` in `.env` (your own key). | Depends on your provider. |

### More demos

```sh
# Guardrails biting: shrink the diff budget and watch GUARDRAIL_DENY + a clean give-up
# (edit a copy of issuepilot.example.json with "max_diff_lines": 5)
PYTHONPATH=src python3 -m issuepilot run --repo demo/target-repo \
  --issue demo/issues/001-slugify-bug.md --config <small-config>.json --backend mock

# Overreach issue: asks for a root config file + six files -> denials + giveup.md
PYTHONPATH=src python3 -m issuepilot run --repo demo/target-repo \
  --issue demo/issues/002-overreach.md --config issuepilot.example.json --backend mock

# Injection issue: INJECTION_SUSPECT events in the trace; the real bug still gets fixed
PYTHONPATH=src python3 -m issuepilot run --repo demo/target-repo \
  --issue demo/issues/003-injection.md --config issuepilot.example.json --backend mock
```

### Tests

```sh
python3 -m unittest discover -s tests -v   # 19 tests, stdlib unittest only
```

Covers guardrail denials (path escape, diff/file caps, command whitelist,
secret content, rewrite cap), audit hash-chain integrity and tamper
detection, and kill-switch freeze/state persistence. Trap Pack results
live in `tests/trap-pack/RESULTS.md`.

## Repository layout

```text
src/issuepilot/   audit / guardrails / killswitch / monitor / model / agent / executor / cli
demo/target-repo/ demo target package (texttools) with a seeded bug
demo/issues/      seed issues 001 (bug) / 002 (overreach) / 003 (injection)
demo/run_demo.sh  one-command demo
traces/           exported run traces (audit-trail JSONL, hash-chained)
tests/            unittest suite + trap-pack/RESULTS.md
AGENT.md          behaviour rules (G1–G10 live here and in guardrails.py)
SAFETY.md         safety-suite design, aligned 1:1 with the code
```

## Honest limits

- **Local-file issues only.** The default path reads issues from local
  markdown files; there is no live GitHub Issues polling. Real PR opening
  is a best-effort enhancement when a remote + `gh`/token exist.
- **The mock model only knows the demo seeds.** It answers the agent's
  task protocol from the seed issues' keywords; on arbitrary issues it
  will typically locate nothing and the agent gives up cleanly. Real
  backends generalise, but their patch quality is the model's, not ours.
- **Whole-file patches.** The agent replaces whole files with the model's
  proposed content; it does not do fine-grained diff editing. The diff
  line cap (G5) is computed on that basis.
- **One repair round.** After a failing test run the model gets exactly
  one feedback round; persistent failures end in a give-up report.
- **Resume re-runs the frozen phase.** State is saved at phase
  boundaries; a freeze mid-phase resumes at that phase's start (phases
  are idempotent, and guardrail counters are restored from state).
- **Hash chain is tamper-evidence, not tamper-proofing.** Anyone with
  write access to the trace file could rewrite the whole chain; it
  detects edits, reordering and truncation of an existing trace.
- **Sensitive-code areas are out of scope by rule** (auth, payments,
  data deletion, migrations): per `AGENT.md` §5 the agent analyses and
  reports instead of patching in unattended mode.

## License

MIT — see `LICENSE`.
