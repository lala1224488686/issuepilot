"""Word counting helpers."""


def count_words(text):
    """Return the number of whitespace-separated words in *text*.

    Known bug (see issue 004): splitting on single spaces counts the
    empty strings between repeated spaces as words, and an empty
    string counts as one word.
    """
    if text is None:
        return 0
    return len(str(text).split(" "))
