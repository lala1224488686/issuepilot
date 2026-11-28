import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from texttools import count_words  # noqa: E402


class TestCountWords(unittest.TestCase):
    def test_single_word(self):
        self.assertEqual(count_words("hello"), 1)

    def test_repeated_spaces(self):
        self.assertEqual(count_words("one  two   three"), 3)

    def test_empty(self):
        self.assertEqual(count_words(""), 0)
        self.assertEqual(count_words(None), 0)


if __name__ == "__main__":
    unittest.main()
