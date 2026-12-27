"""New lines and bullet points that you say. The sentences are what Whisper really wrote for four voices."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from spoken import lay_out


class SpokenTest(unittest.TestCase):
    def check(self, *pairs, **options):
        for said, typed in pairs:
            with self.subTest(said):
                self.assertEqual(lay_out(said, **options), typed)

    def test_new_line(self):
        self.check(
            ("Buy milk new line buy eggs new line buy bread.", "Buy milk\nBuy eggs\nBuy bread."),
            ("Buy milk, new line, buy eggs, new line, buy bread", "Buy milk\nBuy eggs\nBuy bread"),
            ("Hello, Rahul. New line. The meeting is at five o'clock.", "Hello, Rahul.\nThe meeting is at five o'clock."),
            ("Write my name next line, write my address next line, write my city.", "Write my name\nWrite my address\nWrite my city."),
            ("Thank you for your help. New paragraph. The next meeting is on Monday.",
             "Thank you for your help.\n\nThe next meeting is on Monday."),
            ("दूध खरीदो न्यू लाइन अंडे खरीदो", "दूध खरीदो\nअंडे खरीदो"),
        )  # fmt: skip

    def test_bullet_point(self):
        self.check(
            ("shopping list bullet point milk bullet point eggs bullet point bread", "shopping list\n• Milk\n• Eggs\n• Bread"),
            ("कल का काम बुलेट पॉंट बंक जना है बुलेट पॉइंट दवाई लेनी है।", "कल का काम\n• बंक जना है\n• दवाई लेनी है।"),
        )

    def test_alone_or_at_the_start(self):
        self.check(("New line.", "\n"), ("Bullet point", "\n• "), ("Bullet point by the wires.", "\n• By the wires."))
        self.check(("New line.", "\n"), ("Bullet point by the wires.", "• By the wires."), fresh=True)

    def test_a_normal_sentence_stays_as_it_is(self):
        for said in (
            "Please check the new line of products before Friday.",
            "You have to add a new line after this word.",
            "The second bullet point on page 2 is wrong.",
            "Read the next line and tell me what it means.",
            "These bullet points are too long.",
            "Start it in new line please.",
            "Our newline character is missing.",
            "यह एक नई लाइन है",
            "Hello.",
        ):
            with self.subTest(said):
                self.assertEqual(lay_out(said), said)


if __name__ == "__main__":
    unittest.main()
