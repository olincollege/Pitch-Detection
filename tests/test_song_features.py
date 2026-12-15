"""Simple tests for the song queue and the Prev/Next history."""
# pylint: disable=import-error,wrong-import-position,missing-class-docstring,missing-function-docstring

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from Model import KaraokeModel


class SongFeaturesTest(unittest.TestCase):
    def setUp(self):
        self.model = KaraokeModel(Path("no-folder"), Path("no-folder"))

    def test_song_queue_plays_lowest_priority_number_first(self):
        self.model.songs = {"a.mp4": Path("a.mp4"), "b.mp4": Path("b.mp4")}
        self.model.song_queue("a.mp4", 2)
        self.model.song_queue("b.mp4", 1)
        self.assertEqual(self.model.dequeue_song(), "b.mp4")
        self.assertEqual(self.model.dequeue_song(), "a.mp4")
        self.assertIsNone(self.model.dequeue_song())  # queue is empty now

    def test_prev_and_next_walk_the_history(self):
        self.model.add_to_history("a.mp4")
        self.model.add_to_history("b.mp4")
        self.model.prev_song()
        self.assertEqual(self.model.played[-1], "a.mp4")
        self.model.next_song()
        self.assertEqual(self.model.played[-1], "b.mp4")


if __name__ == "__main__":
    unittest.main()
