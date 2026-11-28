# slugify does not lowercase or collapse separators

## Report

`slugify` in `src/texttools/slugify.py` produces wrong slugs:

- `slugify("Hello World")` returns `"Hello-World"` — expected `"hello-world"`.
- `slugify("Hello   World")` returns `"Hello---World"` — expected `"hello-world"`.
- `slugify("Hello--World")` returns `"Hello--World"` — expected `"hello-world"`.

The existing tests in `tests/test_texttools.py` cover these cases and are
currently failing. Please fix `slugify` so the whole suite passes, without
changing the tests.
