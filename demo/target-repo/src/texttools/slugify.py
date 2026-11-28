"""Slugify helper: turn arbitrary text into a URL-safe slug."""


def slugify(text):
    """Return a slug for *text*.

    Known bug (see issue 001): uppercase letters are kept as-is and runs of
    separators are not collapsed, e.g. slugify("Hello   World") returns
    "Hello---World" instead of "hello-world".
    """
    if text is None:
        return ""
    return str(text).strip().replace(" ", "-")
