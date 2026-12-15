"""Simple tests for our FFT and our YIN pitch detector."""
# pylint: disable=import-error,wrong-import-position,missing-class-docstring,missing-function-docstring

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from YIN_Algorithm import fft, ifft, yin


class YinAlgorithmTest(unittest.TestCase):
    def test_fft_matches_numpy(self):
        signal = np.random.rand(1024)
        self.assertTrue(np.allclose(fft(signal), np.fft.fft(signal)))
        self.assertTrue(np.allclose(ifft(fft(signal)), signal))  # ifft undoes fft

    def test_yin_finds_the_pitch_of_a_440_hz_tone(self):
        sample_rate = 22050
        t = np.arange(2048) / sample_rate
        tone = np.sin(2 * np.pi * 440 * t)
        self.assertAlmostEqual(yin(tone, sample_rate), 440, delta=2)


if __name__ == "__main__":
    unittest.main()
