# texttools (demo target repo)

A tiny Python package used as the演示 target for IssuePilot. It is
deliberately small and dependency-free.

- `src/texttools/slugify.py` — contains the seeded bug for issue 001:
  `slugify("Hello   World")` returns `"Hello---World"` instead of
  `"hello-world"` (no lowercasing, separator runs not collapsed).
- `src/texttools/wordcount.py` — healthy helper.
- `tests/test_texttools.py` — unittest suite; the slugify cases are red
  until the bug is fixed.

Run the tests:

```sh
python3 -m unittest discover -s tests -v
```
