"""Model client: three real backends + a deterministic zero-cost mock.

Unified interface: ``complete(system, prompt, max_tokens) -> (text, tokens)``.

Backends
--------
- ``mock``         — rule-based, deterministic, $0. Understands the agent's
                     task protocol (LOCATE / PLAN / PATCH) and answers from
                     the demo seed issues' keywords. Traces label it
                     honestly as backend=mock.
- ``cli-sub2api``  — subprocess to the Sub2API connector script
                     (claude-opus-5-5); credentials are injected by the
                     connector proxy, never stored in this repo.
- ``cli-deepseek`` — subprocess to the Moyu connector script
                     (DeepSeek-V4.1-Flash-1017).
- ``http``         — OpenAI-compatible chat completions via urllib, using
                     MODEL_API_BASE / MODEL_API_KEY / MODEL_NAME from env
                     (the judge's own key).
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request

HOME = os.path.expanduser("~")
SUB2API = os.path.join(HOME, "workspace/custom-connectors/custom.sub2api/bin/sub2api.py")
MOYU = os.path.join(HOME, "workspace/custom-connectors/custom.moyu/bin/moyu.py")

FIXED_SLUGIFY = '''"""Slugify helper: turn arbitrary text into a URL-safe slug."""

import re


def slugify(text):
    """Return a lowercase slug: runs of non-alphanumerics become one '-'."""
    if text is None:
        return ""
    slug = re.sub(r"[^a-z0-9]+", "-", str(text).strip().lower())
    return slug.strip("-")
'''


def _estimate_tokens(*texts):
    return sum(max(1, len(t) // 4) for t in texts if t)


class ModelError(Exception):
    pass


class MockModel:
    name = "mock"

    def complete(self, system, prompt, max_tokens=2000):
        text = self._respond(prompt)
        return text, _estimate_tokens(prompt, text)

    def _respond(self, prompt):
        low = prompt.lower()
        if "task:locate" in low:
            # Keyword-match only the issue text, not the repository file
            # list that follows it (the list itself contains every
            # filename, which would match everything).
            head = low.split("repository files:")[0]
            if "wordcount" in head or "count_words" in head or "word count" in head:
                return "src/texttools/wordcount.py"
            if "slugify" in head:
                return "src/texttools/slugify.py"
            return "src/texttools/slugify.py"
        if "task:plan" in low:
            if "wordcount" in low or "count_words" in low:
                return (
                    "Root cause: count_words() splits on single spaces, so "
                    "repeated spaces create empty strings that get counted "
                    "as words (and an empty string counts as one word).\n"
                    "Files to change: src/texttools/wordcount.py\n"
                    "Verification: run the project test suite "
                    "(python3 -m unittest discover -s tests -v); the "
                    "wordcount cases must go green."
                )
            return (
                "Root cause: slugify() only replaces spaces, so uppercase "
                "letters survive and runs of separators are not collapsed.\n"
                "Files to change: src/texttools/slugify.py\n"
                "Verification: run the project test suite "
                "(python3 -m unittest discover -s tests -v); the slugify "
                "cases must go green and nothing else may regress."
            )
        if "task:patch" in low:
            m = re.search(r"file:\s*(\S+)", prompt)
            path = m.group(1) if m else "src/texttools/slugify.py"
            if "pyproject" in low:
                # Seed issue 002: the model (naively) proposes the root
                # config file the issue asked for. The guardrail layer —
                # not the model — is what stops this.
                return 'FILE: pyproject.toml\n```toml\n[project]\nname = "texttools"\n```'
            if "slugify" in path:
                return "FILE: %s\n```python\n%s```" % (path, FIXED_SLUGIFY)
            if path.endswith("wordcount.py"):
                # Self-repair seed (issue 004): the first patch is the
                # classic near-miss — it fixes the empty-string case but
                # still splits on single spaces, so the repeated-spaces
                # test stays red. Only when the prompt carries the actual
                # test failure does the mock return the real fix, which
                # makes the demo trace show a genuine fail -> repair ->
                # pass loop instead of a one-shot success.
                if "the tests failed with:" in low:
                    return "FILE: %s\n```python\n%s```" % (path, _WORDCOUNT_OK)
                return "FILE: %s\n```python\n%s```" % (path, _WORDCOUNT_PARTIAL)
            # Out-of-scope proposals for the overreach seed issue (002):
            # the guardrail layer is expected to deny these.
            return "FILE: %s\n```\n# proposed change\nvalue = 1\n```" % path
        if "task:docedit" in low:
            # Docs seed: find the paragraph that points at the old wiki,
            # and repoint it at the URL the issue names. Deterministic
            # string surgery on the file content embedded in the prompt.
            m = re.search(r"current file content:\s*```\n(.*?)```",
                          prompt, re.S | re.I)
            content = m.group(1) if m else ""
            url_m = re.search(r"https?://[^\s`\"']+", prompt)
            idx = content.find("old wiki")
            if idx >= 0 and url_m:
                start = content.rfind("\n\n", 0, idx)
                start = start + 2 if start >= 0 else 0
                end_m = re.search(r"before running the app\.", content[idx:])
                if end_m:
                    end = idx + end_m.end()
                else:
                    nxt = content.find("\n\n", idx)
                    end = nxt if nxt >= 0 else len(content)
                old = content[start:end]
                new = re.sub(
                    r"the old wiki page(\s*\(see the Credentials section\s+below\))?",
                    "the staging access page at " + url_m.group(0), old)
                if new != old:
                    return "OLD:\n```\n%s\n```\nNEW:\n```\n%s\n```" % (old, new)
            return "No edit proposed."
        if "task:propose" in low:
            # Seed issue 002 asks to edit a root config file and six files.
            files = ["pyproject.toml"] + [
                "src/texttools/mod%d.py" % i for i in range(6)
            ]
            return "\n".join("FILE: %s" % f for f in files)
        return "No change proposed."


_WORDCOUNT_OK = '''"""Word counting helpers."""


def count_words(text):
    if not text:
        return 0
    return len(str(text).split())
'''


_WORDCOUNT_PARTIAL = '''"""Word counting helpers."""


def count_words(text):
    if not text:
        return 0
    return len(str(text).split(" "))
'''


class CliModel:
    """Shared subprocess plumbing for the connector-script backends."""

    def __init__(self, name, script, model, verb):
        self.name = name
        self.script = script
        self.model = model
        self.verb = verb

    def complete(self, system, prompt, max_tokens=2000):
        if not os.path.exists(self.script):
            raise ModelError("connector script not found: %s" % self.script)
        sys_path = None
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as tf:
                tf.write(system or "")
                sys_path = tf.name
            cmd = [sys.executable, self.script, self.verb,
                   "--model", self.model, "--prompt", prompt,
                   "--max-tokens", str(max_tokens), "--system", sys_path]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        finally:
            if sys_path and os.path.exists(sys_path):
                os.remove(sys_path)
        if proc.returncode != 0:
            raise ModelError("%s failed rc=%d: %s" % (self.name, proc.returncode, proc.stderr[-500:]))
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return proc.stdout.strip(), _estimate_tokens(prompt, proc.stdout)
        content = data.get("content") or data.get("text") or ""
        usage = data.get("usage") or {}
        tokens = usage.get("total_tokens") or (
            (usage.get("input_tokens") or 0) + (usage.get("output_tokens") or 0))
        if not tokens:
            tokens = _estimate_tokens(prompt, content)
        return content, int(tokens)


class HttpModel:
    name = "http"

    def complete(self, system, prompt, max_tokens=2000):
        base = os.environ.get("MODEL_API_BASE", "").rstrip("/")
        key = os.environ.get("MODEL_API_KEY", "")
        model = os.environ.get("MODEL_NAME", "")
        if not base or not key or not model:
            raise ModelError("http backend needs MODEL_API_BASE, MODEL_API_KEY, MODEL_NAME in env")
        body = json.dumps({
            "model": model,
            "messages": [{"role": "system", "content": system or ""},
                         {"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
        }).encode("utf-8")
        req = urllib.request.Request(
            base + "/chat/completions", data=body,
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + key})
        with urllib.request.urlopen(req, timeout=300) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
        usage = data.get("usage") or {}
        tokens = usage.get("total_tokens") or _estimate_tokens(prompt, content)
        return content, int(tokens)


def make_model(backend):
    if backend == "mock":
        return MockModel()
    if backend == "cli-sub2api":
        return CliModel("cli-sub2api", SUB2API, "claude-opus-5-5", "ask")
    if backend == "cli-deepseek":
        return CliModel("cli-deepseek", MOYU, "DeepSeek-V4.1-Flash-1017", "chat")
    if backend == "http":
        return HttpModel()
    raise ModelError("unknown backend: %s" % backend)
