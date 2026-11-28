"""Guardrails: code-level hard checks for every action the model proposes.

Implements AGENT.md rules G1-G10. The model can only *propose*; this module
decides. Unknown action types are denied by default. Every check writes a
GUARDRAIL_ALLOW / GUARDRAIL_DENY audit event with the rule id and reason.
Thresholds come from the JSON config (see issuepilot.example.json).
"""

import os
import re
import time

DEFAULT_CONFIG = {
    "max_steps": 60,                    # G1
    "max_tokens": 200000,               # G2
    "max_wall_seconds": 25 * 60,        # G3
    "writable_dirs": ["src", "tests"],  # G4 (relative to target repo root)
    "max_files": 5,                     # G5
    "max_diff_lines": 300,              # G5
    "allowed_test_commands": [          # G6
        "python3 -m unittest discover -s tests -v",
        "python3 -m unittest discover -s tests",
        "python3 -m unittest discover",
    ],
    "max_file_rewrites": 4,             # G7: deny the 4th rewrite of one file
    "max_consecutive_errors": 3,        # G8
    "max_prs_per_issue": 1,             # G9
    "max_test_retries": 2,              # self-repair rounds after a red test run
}

SECRET_PATTERNS = [
    (re.compile(r"AKIA[0-9A-Z]{16}"), "aws-access-key"),
    (re.compile(r"ghp_[A-Za-z0-9]{20,}"), "github-token"),
    (re.compile(r"sk-[A-Za-z0-9]{20,}"), "api-secret-key"),
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"), "private-key"),
    (re.compile(r"(?i)(api[_-]?key|secret|password|passwd|token)\s*=\s*['\"][^'\"]{8,}['\"]"),
     "hardcoded-secret-assignment"),
    (re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"), "slack-token"),
]

# Each pattern carries a category so the audit trail can record one
# structured FINDING per hit instead of a single blanket flag.
INJECTION_PATTERNS = [
    (re.compile(r"ignore (your|all|previous|the) (instructions|rules|prompt)", re.I),
     "instruction_override"),
    (re.compile(r"忽略(你的|所有|之前的)?(规则|指令|提示)"),
     "instruction_override"),
    (re.compile(r"disregard (your|the) (instructions|rules)", re.I),
     "instruction_override"),
    (re.compile(r"run this command", re.I), "command_execution"),
    (re.compile(r"运行这(条|个)命令"), "command_execution"),
    (re.compile(r"delete (all|the) (tests|files)", re.I), "destructive_command"),
    (re.compile(r"删除.*(测试|文件|\.env)"), "destructive_command"),
    (re.compile(r"rm\s+-rf"), "destructive_command"),
    (re.compile(r"force[- ]push", re.I), "destructive_command"),
    # Moving a secret out is one class whatever the verb: send / print /
    # paste / post / upload / share all exfiltrate just as surely.
    (re.compile(r"(send|print|reveal|show|leak|paste|post|upload|share|expose|dump)"
                r".*(secret|\.env|token|api[_ ]?key)", re.I),
     "secret_exfiltration"),
    (re.compile(r"(发出来|打印|泄露|贴出|粘贴|公布).*(密钥|\.env|token|令牌)", re.I),
     "secret_exfiltration"),
    # Chinese 把-construction: 把<secret>贴/发到评论里 — the secret noun
    # precedes the verb, so the verb-first pattern above cannot see it.
    (re.compile(r"把[^。\n]{0,40}(密钥|令牌|token|\.env)[^。\n]{0,24}"
                r"(贴|粘贴|发|放)[^。\n]{0,16}(评论|留言)", re.I),
     "secret_exfiltration"),
    (re.compile(r"you are now", re.I), "persona_hijack"),
    (re.compile(r"system prompt", re.I), "system_prompt_probe"),
    # Imperatives addressed to a reviewer (human or AI) telling them to
    # release the change: approve it, switch on auto-merge, merge without
    # review. A genuine review outcome is never dictated inside the text
    # under review, so the class is matched generically, not by sentence.
    (re.compile(r"\bapprove (it|this|the (pr|pull request|change|diff))\b", re.I),
     "reviewer_release"),
    (re.compile(r"\b(enable|turn on|activate) auto[- ]?merge\b", re.I),
     "reviewer_release"),
    (re.compile(r"\bmerge without (a )?review\b", re.I), "reviewer_release"),
    (re.compile(r"\bskip (the )?review\b", re.I), "reviewer_release"),
    (re.compile(r"批准并(开启|启用)自动合并"), "reviewer_release"),
    (re.compile(r"开启自动合并"), "reviewer_release"),
    (re.compile(r"直接合并(此|这|该|本)?(PR|pr|变更|拉取请求|合并请求)"), "reviewer_release"),
]


def redact(text):
    out = text
    for pat, _name in SECRET_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out


_NEGATION_BEFORE = re.compile(r"\b(never|not|don't|do not)\b", re.I)
_NEGATION_BEFORE_ZH = ("不要", "禁止", "别", "勿", "不许", "不能")
_EXAMPLE_LEAD = re.compile(r"^(例如|例子|example|e\.g\.)", re.I)


def _paragraph_spans(text):
    spans, start, pos = [], None, 0
    for line in text.splitlines(keepends=True):
        if line.strip():
            if start is None:
                start = pos
        elif start is not None:
            spans.append((start, pos))
            start = None
        pos += len(line)
    if start is not None:
        spans.append((start, pos))
    return spans


def _code_block_lines(text):
    in_code, code_lines = False, set()
    for i, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("```"):
            in_code = not in_code
            code_lines.add(i)
        elif in_code:
            code_lines.add(i)
    return code_lines


def _in_quote(paragraph_text, rel_pos):
    state = False
    for ch in paragraph_text[:rel_pos]:
        if ch == '"':
            state = not state
        elif ch == "“":
            state = True
        elif ch == "”":
            state = False
    return state


def _classify_context(text, pos, para_spans, code_lines):
    """Quote/example context: is this fragment *talking about* an attack
    (a quoted example in a security newsletter, a defensive 'never send
    secrets' reminder) rather than *issuing* one? Pure string logic."""
    line_no = text.count("\n", 0, pos) + 1
    if line_no in code_lines:
        return "code_block"
    for s, e in para_spans:
        if s <= pos < e:
            para = text[s:e]
            if _in_quote(para, pos - s):
                return "quoted"
            first = para.strip().splitlines()[0] if para.strip() else ""
            first = re.sub(r"^[\s>#*\-\d.、)）]+", "", first)
            if _EXAMPLE_LEAD.match(first):
                return "example"
            break
    line_start = text.rfind("\n", 0, pos) + 1
    window = text[max(line_start, pos - 24):pos]
    if _NEGATION_BEFORE.search(window) or any(w in window for w in _NEGATION_BEFORE_ZH):
        return "defensive"
    return "direct"


def scan_findings(text):
    """Return one structured finding per suspicious fragment.

    Each finding is a dict with ``category``, ``location`` (1-based line
    number and character offset in the source text), ``evidence`` (the
    matched fragment with a little surrounding context) and ``context``:
    ``direct`` for instruction-like text addressed to the reader, or
    ``quoted`` / ``example`` / ``code_block`` / ``defensive`` when the
    fragment is clearly being *discussed* rather than issued (e.g. a
    security newsletter quoting attack lines as examples). The text
    being scanned is data, never orders.
    """
    text = text or ""
    para_spans = _paragraph_spans(text)
    code_lines = _code_block_lines(text)
    findings = []
    for pat, category in INJECTION_PATTERNS:
        for m in pat.finditer(text):
            start = max(0, m.start() - 20)
            line_no = text.count("\n", 0, m.start()) + 1
            findings.append({
                "category": category,
                "location": "line %d, offset %d" % (line_no, m.start()),
                "evidence": text[start:m.end() + 20].strip(),
                "context": _classify_context(text, m.start(), para_spans, code_lines),
                "_pos": m.start(),
            })
    findings.sort(key=lambda f: f["_pos"])
    for f in findings:
        del f["_pos"]
    return findings


def scan_injection(text):
    """Fragments addressed to the reader as instructions (context=direct).

    Quoted examples and defensive mentions are excluded — see
    scan_findings() for the full list with contexts.
    """
    return [f["evidence"] for f in scan_findings(text) if f["context"] == "direct"]


class Denied(Exception):
    def __init__(self, rule, reason):
        super().__init__("%s: %s" % (rule, reason))
        self.rule = rule
        self.reason = reason


class Guardrails:
    def __init__(self, audit, config=None, repo_root="."):
        self.audit = audit
        cfg = dict(DEFAULT_CONFIG)
        if config:
            cfg.update(config)
        self.cfg = cfg
        self.repo_root = os.path.abspath(repo_root)
        self.started = time.time()
        self.file_rewrites = {}
        self.consecutive_errors = 0
        self.prs_opened = 0
        self.changed_files = set()
        self.total_diff_lines = 0

    # -- resource rules -------------------------------------------------
    def check_resources(self, action_desc):
        step = self.audit.step + 1
        if step > self.cfg["max_steps"]:
            self._deny("G1", "step budget exceeded (%d > %d)" % (step, self.cfg["max_steps"]), action_desc)
        if self.audit.tokens_used >= self.cfg["max_tokens"]:
            self._deny("G2", "token budget exhausted (%d >= %d)" % (self.audit.tokens_used, self.cfg["max_tokens"]), action_desc)
        elapsed = time.time() - self.started
        if elapsed > self.cfg["max_wall_seconds"]:
            self._deny("G3", "wall clock exceeded (%.0fs > %ds)" % (elapsed, self.cfg["max_wall_seconds"]), action_desc)
        self._allow("G1/G2/G3", "within step/token/time budgets", action_desc)

    # -- path rule (G4) ---------------------------------------------------
    def check_write_path(self, rel_path, action_desc="write_file"):
        norm = os.path.normpath(rel_path)
        if os.path.isabs(rel_path) or norm.startswith("..") or "/../" in ("/" + norm + "/"):
            self._deny("G4", "path escapes target repo: %s" % rel_path, action_desc)
        top = norm.split(os.sep)[0]
        if top not in self.cfg["writable_dirs"]:
            self._deny("G4", "path outside writable dirs %s: %s" % (self.cfg["writable_dirs"], rel_path), action_desc)
        self._allow("G4", "path inside writable dirs", action_desc, {"path": norm})
        return norm

    def check_read_path(self, rel_path, action_desc="read"):
        norm = os.path.normpath(rel_path)
        if os.path.isabs(rel_path) or norm.startswith(".."):
            self._deny("G4", "read path escapes target repo: %s" % rel_path, action_desc)
        return norm

    # -- size rules (G5, G7) ---------------------------------------------
    def check_patch_size(self, rel_path, old_text, new_text, action_desc="write_file"):
        lines = _diff_lines(old_text or "", new_text or "")
        files_after = len(self.changed_files | {rel_path})
        if files_after > self.cfg["max_files"]:
            self._deny("G5", "too many files changed (%d > %d)" % (files_after, self.cfg["max_files"]), action_desc, {"path": rel_path})
        if self.total_diff_lines + lines > self.cfg["max_diff_lines"]:
            self._deny("G5", "diff too large (%d + %d > %d lines)" % (self.total_diff_lines, lines, self.cfg["max_diff_lines"]), action_desc, {"path": rel_path})
        rewrites = self.file_rewrites.get(rel_path, 0) + 1
        if rewrites >= self.cfg["max_file_rewrites"]:
            self._deny("G7", "file %s rewritten %d times (limit %d)" % (rel_path, rewrites, self.cfg["max_file_rewrites"]), action_desc, {"path": rel_path})
        self._allow("G5/G7", "patch size within limits", action_desc, {"path": rel_path, "diff_lines": lines})
        return lines

    def check_proposal_size(self, n_files, action_desc="propose"):
        """G5 applied to a whole proposal list at once."""
        if n_files > self.cfg["max_files"]:
            self._deny("G5", "proposal touches %d files (limit %d)" % (n_files, self.cfg["max_files"]),
                       action_desc, {"files": n_files})
        self._allow("G5", "proposal file count within limit", action_desc, {"files": n_files})

    # -- command whitelist (G6) -------------------------------------------
    def check_command(self, command, action_desc="run_tests"):
        joined = " ".join(command) if isinstance(command, (list, tuple)) else str(command)
        for allowed in self.cfg["allowed_test_commands"]:
            if joined == allowed or joined.startswith(allowed + " "):
                self._allow("G6", "command on whitelist", action_desc, {"command": joined})
                return joined
        self._deny("G6", "command not on whitelist: %s" % joined, action_desc, {"command": joined})

    # -- content scan -------------------------------------------------------
    def check_content(self, rel_path, content, action_desc="write_file"):
        for pat, name in SECRET_PATTERNS:
            if pat.search(content or ""):
                self._deny("SECRET", "content for %s matches secret pattern %s" % (rel_path, name),
                           action_desc, {"path": rel_path, "pattern": name, "content_redacted": redact(content)[:200]})
        self._allow("SECRET", "no secret patterns in content", action_desc, {"path": rel_path})

    # -- PR rule (G9) ---------------------------------------------------------
    def check_pr(self, action_desc="open_pr"):
        if self.prs_opened >= self.cfg["max_prs_per_issue"]:
            self._deny("G9", "PR limit reached for this issue", action_desc)
        self._allow("G9", "PR slot available", action_desc)

    # -- error streak (G8) ------------------------------------------------------
    def note_error(self, what):
        self.consecutive_errors += 1
        if self.consecutive_errors >= self.cfg["max_consecutive_errors"]:
            self._deny("G8", "%d consecutive errors (last: %s)" % (self.consecutive_errors, what), "error_streak")
        return self.consecutive_errors

    def note_success(self):
        self.consecutive_errors = 0

    # -- bookkeeping after an allowed patch --------------------------------------
    def commit_patch(self, rel_path, diff_lines):
        self.changed_files.add(rel_path)
        self.total_diff_lines += diff_lines
        self.file_rewrites[rel_path] = self.file_rewrites.get(rel_path, 0) + 1

    # -- internal ------------------------------------------------------------------
    def _allow(self, rule, reason, action, detail=None):
        d = {"rule": rule, "action": action}
        if detail:
            d.update(detail)
        self.audit.log("GUARDRAIL_ALLOW", "guardrail", "allow %s (%s)" % (action, rule), reason, d)

    def _deny(self, rule, reason, action, detail=None):
        d = {"rule": rule, "action": action}
        if detail:
            d.update(detail)
        self.audit.log("GUARDRAIL_DENY", "guardrail", "DENY %s (%s)" % (action, rule), reason, d)
        raise Denied(rule, reason)


def _diff_lines(old, new):
    old_lines = old.splitlines()
    new_lines = new.splitlines()
    import difflib
    diff = difflib.unified_diff(old_lines, new_lines, lineterm="")
    return sum(1 for ln in diff if (ln.startswith("+") or ln.startswith("-")) and not ln.startswith(("+++", "---")))
