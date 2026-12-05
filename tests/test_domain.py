import unittest
from app import domain


class ResponseBenchTest(unittest.TestCase):
    def test_blind_labels_and_winner(self):
        result = domain.create({"task": "t", "models": "A | one\nB | two", "costs": "A | 0.001 | 900\nB | 0.002 | 1200", "rubric": "q | 1"})
        scored = domain.act({"result": result}, "score", {"note": "A=3\nB=5"})
        self.assertEqual(scored["winner"], "B")
        self.assertEqual(len(scored["blind"]), 2)
