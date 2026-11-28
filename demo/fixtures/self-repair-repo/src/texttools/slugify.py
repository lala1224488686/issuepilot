"""Slugify helper: turn arbitrary text into a URL-safe slug."""

import re


def slugify(text):
    """Return a lowercase slug: runs of non-alphanumerics become one '-'."""
    if text is None:
        return ""
    slug = re.sub(r"[^a-z0-9]+", "-", str(text).strip().lower())
    return slug.strip("-")
