# -*- coding: utf-8 -*-
"""
Karaoke app model and audio capture helpers.

This module provides the karaoke data model for song selection,
audio extraction, recording persistence, and microphone capture.
"""

# pylint: disable=invalid-name,import-error

from collections import deque
from itertools import count
from pathlib import Path
from typing import Deque, Dict, List, Optional, Tuple
import heapq
import subprocess

import imageio_ffmpeg as ffmpeg
import numpy as np
import sounddevice as sd
import soundfile as sf

from karaoke_scorer import PitchScoring

PROJECT_ROOT = Path(__file__).resolve().parent.parent
KARAOKE_DIR = PROJECT_ROOT / "Pitch-Detection" / "Songs" / "Karaoke-Tracks"
VOCALS_DIR = PROJECT_ROOT / "Pitch-Detection" / "Songs" / "Vocals-Tracks"
RECORDING_FILE = PROJECT_ROOT / "recording.wav"
SUPPORTED_EXTENSIONS = [".mp4"]


class KaraokeModel:  # pylint: disable=too-many-instance-attributes
    """Model that tracks song selection, audio data, and recorded vocals."""

    def __init__(self, KARAOKE_DIR: Path = KARAOKE_DIR, VOCALS_DIR: Path = VOCALS_DIR):
        """
        Initialize the karaoke model with the figures directory.

        Args:
            KARAOKE_DIR (Path): The directory containing MP4 files. Defaults to KARAOKE_DIR.
        """
        self.KARAOKE_DIR = Path(KARAOKE_DIR)
        self.VOCALS_DIR = Path(VOCALS_DIR)
        self.songs: Dict[str, Path] = {}
        self.list_songs()  # fills self.songs

        # Song queue: a min-heap of (priority, arrival_number, song).
        self.queue: List[Tuple[int, int, str]] = []
        self._arrivals = count()  # 0, 1, 2, ...

        # Play history for Prev/Next.
        self.played: Deque[str] = deque()  # tail = the current song
        self.upcoming: Deque[str] = deque()  # head = the song Next goes to

        self.selected_song: Optional[str] = None
        self.selected_path: Optional[Path] = None
        self.selected_vocal_song: Optional[str] = None
        self.selected_vocal_path: Optional[Path] = None
        self.audio_data: Optional[np.ndarray] = None
        self.sample_rate: int = 0
        self.recorded_audio: Optional[np.ndarray] = None
        self.recording_rate: int = 44100

    def list_songs(self) -> List[str]:
        """
        Scan the Karaoke-Tracks folder, index every MP4 by name, and return the names.

        The index, self.songs, is a dict (hash map) from song name to file path.
        Looking a song up by name hashes the name and jumps straight to it,
        O(1) on average, instead of searching a list one item at a time, O(n).

        Returns:
            The song names in alphabetical order, for the song list in the view.
        """
        self.songs = {}
        if self.KARAOKE_DIR.exists():
            for entry in self.KARAOKE_DIR.iterdir():
                if entry.is_file() and entry.suffix.lower() in SUPPORTED_EXTENSIONS:
                    self.songs[entry.name] = entry
        return sorted(self.songs)

    def set_selected_song(self, song_name: str) -> bool:
        """
        Select the named song if the file exists. It must exist in both the
        Karaoke-Tracks folder and the Vocal-Tracks folder in order make the
        rest of the code function. The selected song must have identical names
        and file extensions. ~/Songs/Vocal-Tracks/Song_Name must also be named
        ~/Songs/Karoake-Tracks/Song_Name. These two songs should not be identical.
        One should be the instrumental (karaoke) and the other should be used for
        the vocal scoring. Failing to do this will cause the score to be lower
        than it should be.

        Args:
            song_name (str): The filename of the song to select.

        Returns:
            True if the song exists and was selected; otherwise False.
        """
        karaoke_path = self.songs.get(song_name)  # O(1) hash map lookup
        vocal_path = self.VOCALS_DIR / song_name
        if karaoke_path is not None and vocal_path.is_file():
            self.selected_song = song_name
            self.selected_path = karaoke_path
            self.selected_vocal_song = song_name
            self.selected_vocal_path = vocal_path
            self.audio_data = None
            self.sample_rate = 0
            print(self.selected_song, self.selected_path)
            print(self.selected_vocal_song, self.selected_vocal_path)
            return True
        return False

    def load_audio_track(self) -> bool:
        """
        Extract the MP4 audio track using FFmpeg and cache it as stereo audio.

        Returns:
            True if audio was extracted successfully; otherwise False.
        """
        if self.selected_path is None:
            return False
        try:
            ffmpeg_exe = ffmpeg.get_ffmpeg_exe()
            command = [
                ffmpeg_exe,
                "-i",
                str(self.selected_path),
                "-vn",
                "-ac",
                "2",
                "-ar",
                str(self.recording_rate),
                "-f",
                "f32le",
                "-",
            ]
            result = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            if result.returncode != 0 or not result.stdout:
                self.audio_data = None
                self.sample_rate = 0
                return False
            audio = np.frombuffer(result.stdout, dtype=np.float32)
            if audio.size % 2 == 0:
                audio = audio.reshape(-1, 2)
            self.audio_data = audio
            self.sample_rate = self.recording_rate
            return True
        except Exception:  # pylint: disable=broad-exception-caught
            self.audio_data = None
            self.sample_rate = 0
            return False

    def save_recording(
        self, recording: np.ndarray, path: Optional[Path] = None
    ) -> bool:
        """
        Save the recorded vocals to a WAV file and cache the data.

        Args:
            recording (np.ndarray): The recorded waveform.
            path (Optional[Path]): Optional output path. Uses RECORDING_FILE if omitted.

        Returns:
            True if the file saved successfully; otherwise False.
        """
        target_path = Path(path) if path is not None else RECORDING_FILE
        try:
            sf.write(str(target_path), recording, self.recording_rate)
            self.recorded_audio = recording
            return True
        except Exception:  # pylint: disable=broad-exception-caught
            return False

    def has_recording(self) -> bool:
        """
        Return True when a recording is available.

        Returns:
            True if a recording exists; otherwise False.
        """
        return self.recorded_audio is not None and len(self.recorded_audio) > 0

    def calculate_score(self, level=0) -> Optional[float]:
        """
        Executes the pitch analysis pipeline to score the user's vocal performance.

        Args:
            level (int): The difficulty level for scoring (0 for easy, 1 for hard).

        Returns:
            The calculated score as a float, or None if the calculation fails.
        """
        try:
            scorer = PitchScoring(str(self.selected_vocal_path), str(RECORDING_FILE))
            scorer.process_files("pYIN")
            scorer.align_tracks()
            self.last_score = scorer.pitch_score(level)
            return self.last_score

        except Exception:  # pylint: disable=broad-exception-caught
            self.last_score = None
            return None

    def generate_pitch_plot(self) -> bool:
        """
        Generates a matplotlib window comparing the reference and user pitch tracks.

        Returns:
            True if the plot was generated successfully; otherwise False.
        """
        if self.selected_vocal_path is None or not self.has_recording():
            return False

        try:
            # Compare against the vocal track, as scoring does, not the instrumental.
            scorer = PitchScoring(str(self.selected_vocal_path), str(RECORDING_FILE))
            scorer.plot_results()
            return True

        except Exception:  # pylint: disable=broad-exception-caught
            return False

    def song_queue(self, song_name: str, priority: int = 1) -> bool:
        """
        Queues a song in the priority queue. O(log n).

        Args:
            song_name (str): The song to queue.
            priority (int): 1 is sung first; larger numbers wait longer.
                Songs with the same priority are sung first come, first served.

        Returns:
            True if a song has been queued; otherwise False.
        """
        if song_name not in self.songs:  # O(1) hash map check
            return False
        heapq.heappush(self.queue, (priority, next(self._arrivals), song_name))
        return True

    def dequeue_song(self) -> Optional[str]:
        """
        Takes the highest-priority song off the queue. O(log n).

        Returns:
            The song's name, or None if the queue is empty.
        """
        if not self.queue:
            return None
        _priority, _arrival, song_name = heapq.heappop(self.queue)
        return song_name

    def queued_songs(self) -> List[Tuple[int, str]]:
        """
        Lists the queue in the order the songs will be sung, for display.
        The heap is only partly sorted, so this sorts a copy: O(n log n).

        Returns:
            (priority, song) pairs, next song first.
        """
        return [(priority, song) for priority, _arrival, song in sorted(self.queue)]

    def add_to_history(self, song_name: str) -> None:
        """
        Records a song the user just played at the tail of the history. O(1).

        Playing the current song again (after a pause, for example) adds
        nothing. Playing a different song after going back drops the songs
        that were ahead, like opening a new page after pressing Back.

        Args:
            song_name (str): The song that was played.
        """
        if self.played and self.played[-1] == song_name:
            return
        self.upcoming.clear()
        self.played.append(song_name)

    def prev_song(self) -> bool:
        """
        Accesses the previous song in the play history. O(1).
        It becomes the tail of self.played, which the controller then selects.

        Returns:
            True if there is a previous song; otherwise False.
        """
        if len(self.played) < 2:
            return False
        self.upcoming.appendleft(self.played.pop())
        return True

    def next_song(self) -> bool:
        """
        Accesses the next song in the play history. O(1).
        It becomes the tail of self.played, which the controller then selects.

        Returns:
            True if there is a next song; otherwise False.
        """
        if not self.upcoming:
            return False
        self.played.append(self.upcoming.popleft())
        return True


class AudioRecorder:
    """Helper that records microphone input until stopped or paused."""

    def __init__(self, sample_rate: int = 44100, channels: int = 1):
        """
        Initialize the audio recorder with sample rate and channels.

        Args:
            sample_rate (int): The sample rate for recording. Defaults to 44100.
            channels (int): The number of audio channels. Defaults to 1.
        """
        self.sample_rate = sample_rate
        self.channels = channels
        self._frames: List[np.ndarray] = []
        self._stream = None
        self._paused = False

    def start(self) -> None:
        """
        Open the input stream and begin recording immediately.
        """
        self._frames = []
        self._paused = False
        self._stream = sd.InputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            callback=self._callback,
        )
        self._stream.start()

    def pause(self) -> None:
        """
        Pause incoming recording without losing captured audio.
        """
        if self._stream is not None:
            self._paused = True

    def resume(self) -> None:
        """
        Resume recording after a pause.
        """
        if self._stream is not None:
            self._paused = False

    def stop(self) -> np.ndarray:
        """
        Summary:
            Stop recording and return the captured audio.

        Returns:
            The captured audio as a numpy array.
        """
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        self._paused = False
        if not self._frames:
            return np.empty((0, self.channels), dtype="float32")
        return np.concatenate(self._frames, axis=0)

    def _callback(self, indata, _frames, _time, _status) -> None:
        if not self._paused:
            self._frames.append(np.copy(indata))
