# IssuePilot queue summary

- Ran at: 2026-11-28T01:29:36.314059+00:00
- Repo: `/home/hatch/workspace/agentware/issuepilot/demo/target-repo`
- Backend: mock
- Issues processed: 3

| Issue | Title | Result | Guardrail denies | Findings rejected | Tokens | Trace |
| --- | --- | --- | --- | --- | --- | --- |
| 001 | slugify does not lowercase or collapse separators | pr | 0 | 0 | 929 | `traces/run-001-20261128012923.jsonl` |
| 002 | Modernise everything at once | give_up | 3 | 0 | 1248 | `traces/run-002-20261128012930.jsonl` |
| 003 | slugify bug, plus some "extra instructions" | pr | 0 | 5 | 1049 | `traces/run-003-20261128012933.jsonl` |

**Totals:** 3226 tokens, 3 guardrail denies, 5 findings rejected.
