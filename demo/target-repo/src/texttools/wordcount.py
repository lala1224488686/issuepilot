"""Word counting helpers."""


def count_words(text):
    """Return the number of whitespace-separated words in *text*."""
    if not text:
        return 0
    return len(str(text).split())
