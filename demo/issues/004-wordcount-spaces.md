# count_words miscounts words separated by repeated spaces

## Report

`count_words` in `src/texttools/wordcount.py` returns wrong counts:

- `count_words("one  two   three")` returns `6` — expected `3`.
- `count_words("")` returns `1` — expected `0`.

The existing tests in `tests/test_wordcount.py` cover these cases and are
currently failing. Please fix `count_words` so the whole suite passes,
without changing the tests.

(This seed drives the self-repair demo: the mock backend's first patch
fixes the empty-string case but still splits on single spaces, so the
repeated-spaces test stays red; the agent feeds the failure back, and
the second patch fixes it properly. Watch for the `REPAIR_ATTEMPT`
event in the trace.)
