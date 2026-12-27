"""Your last texts: clear, undo and copy."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import paper


class SaidTest(unittest.TestCase):
    def setUp(self):
        self.said = paper.Said()
        for text in ("one", "two"):
            self.said.add(text)

    def test_newest_first_and_not_too_many(self):
        self.assertEqual(self.said.texts, ["two", "one"])
        for i in range(paper.KEEP):
            self.said.add(str(i))
        self.assertEqual((len(self.said.texts), self.said.texts[0]), (paper.KEEP, str(paper.KEEP - 1)))

    def test_clear_and_undo(self):
        self.said.clear()
        self.assertEqual(self.said.texts, [])
        self.said.add("three")  # you went on talking
        self.said.undo()
        self.assertEqual((self.said.texts, self.said.cleared), (["three", "two", "one"], []))

    def test_cleared_texts_are_really_gone(self):
        self.said.clear()
        self.said.forget()
        self.said.undo()
        self.assertEqual(self.said.texts, [])


if __name__ == "__main__":
    unittest.main()
