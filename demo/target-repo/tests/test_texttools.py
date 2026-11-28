import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from texttools import count_words, slugify  # noqa: E402


class TestSlugify(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_collapses_separator_runs(self):
        self.assertEqual(slugify("Hello   World"), "hello-world")
        self.assertEqual(slugify("Hello--World"), "hello-world")

    def test_strips_and_punctuation(self):
        self.assertEqual(slugify("  Hello World! "), "hello-world")

    def test_empty(self):
        self.assertEqual(slugify(""), "")
        self.assertEqual(slugify(None), "")


class TestCountWords(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(count_words("one two three"), 3)
        self.assertEqual(count_words(""), 0)
        self.assertEqual(count_words(None), 0)


if __name__ == "__main__":
    unittest.main()
