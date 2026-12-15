# -*- coding: utf-8 -*-
"""
Karaoke app view layer for song selection, video display, and playback controls.
"""
# pylint: disable=invalid-name,import-error

from pathlib import Path
from typing import List, Tuple

import cv2
import numpy as np
from PyQt5.QtCore import QTimer, Qt, pyqtSignal
from PyQt5.QtGui import QFont, QImage, QPixmap
from PyQt5.QtWidgets import (
    QComboBox,
    QLabel,
    QListWidget,
    QPushButton,
    QProgressBar,
    QSpinBox,
    QVBoxLayout,
    QHBoxLayout,
    QWidget,
)

class KaraokeView(QWidget):  # pylint: disable=too-many-instance-attributes
    """
    View layer that displays the song list, video widget, and player controls.

    Attributes:
        play_pressed, 
        record_pressed,
        stop_pressed,
        playback_pressed,
        song_selected,
        score_pressed,
        prev_pressed,
        next_pressed,
        queue_add_pressed (song name, priority),
        queue_next_pressed,
    """

    play_pressed = pyqtSignal()
    record_pressed = pyqtSignal()
    stop_pressed = pyqtSignal()
    playback_pressed = pyqtSignal()
    song_selected = pyqtSignal(str)
    plot_pressed = pyqtSignal(int)
    prev_pressed = pyqtSignal()
    next_pressed = pyqtSignal()
    queue_add_pressed = pyqtSignal(str, int)
    queue_next_pressed = pyqtSignal()

    def __init__(self, model) -> None:
        """
        Initialize the karaoke view with the model.

        Args:
            model: The model instance for the view.

        """
        super().__init__()
        self.model = model
        self.setWindowTitle("Karaoke")
        self.setGeometry(100, 100, 1200, 900)
        self.video_label = QLabel("Select a song to load video")
        self.video_label.setAlignment(Qt.AlignCenter)
        self.video_label.setStyleSheet("background-color: black; color: white;")
        self._build_ui()
        self.timer = QTimer(self)

    def _build_ui(self) -> None:
        """
        Create the main user interface widgets.
        """
        self.song_list = QListWidget()
        self.song_list.currentItemChanged.connect(self._on_song_selection)

        heading = QLabel("Choose a song from the list and press Play")
        heading.setFont(QFont("Arial", 20, QFont.Bold))
        heading.setAlignment(Qt.AlignCenter)

        self.play_button = QPushButton("Play")
        self.record_button = QPushButton("Record")
        self.stop_button = QPushButton("Stop")
        self.playback_button = QPushButton("Playback Recording")
        self.score_label = QLabel("Score: --")
        self.plot_button = QPushButton("Show Pitch Plot")

        self.prev_button = QPushButton("Prev Song")
        self.next_button = QPushButton("Next Song")

        self.play_button.clicked.connect(self.play_pressed.emit)
        self.record_button.clicked.connect(self.record_pressed.emit)
        self.stop_button.clicked.connect(self.stop_pressed.emit)
        self.playback_button.clicked.connect(self.playback_pressed.emit)
        self.plot_button.clicked.connect(self.plot_pressed.emit)
        self.plot_button.setEnabled(False)
        self.prev_button.clicked.connect(self.prev_pressed.emit)
        self.next_button.clicked.connect(self.next_pressed.emit)

        # Song queue: pick a song and a priority, then add it to the queue.
        # A separate drop-down lets the user queue songs while another plays,
        # because clicking the main song list switches songs.
        self.queue_list = QListWidget()
        self.queue_song_box = QComboBox()
        self.queue_song_box.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon
        )
        self.queue_song_box.setMinimumContentsLength(12)
        self.priority_box = QSpinBox()
        self.priority_box.setRange(1, 5)
        self.priority_box.setPrefix("Priority ")
        self.queue_add_button = QPushButton("Add to Queue")
        self.queue_next_button = QPushButton("Next in Queue")
        self.queue_add_button.clicked.connect(self._on_queue_add)
        self.queue_next_button.clicked.connect(self.queue_next_pressed.emit)

        control_layout = QHBoxLayout()
        for button in [
            self.prev_button,
            self.play_button,
            self.record_button,
            self.stop_button,
            self.next_button,
            self.playback_button,
            self.score_label,
            self.plot_button,
        ]:
            button.setMinimumHeight(50)
            control_layout.addWidget(button)

        self.status_label = QLabel("Ready")
        self.status_label.setAlignment(Qt.AlignCenter)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)

        video_layout = QVBoxLayout()
        video_layout.addWidget(self.video_label)

        list_layout = QVBoxLayout()
        list_layout.addWidget(QLabel("Available Songs"))
        list_layout.addWidget(self.song_list)
        list_layout.addWidget(QLabel("Song Queue (priority 1 sings first)"))
        list_layout.addWidget(self.queue_list)
        queue_pick_layout = QHBoxLayout()
        queue_pick_layout.addWidget(self.queue_song_box, 1)
        queue_pick_layout.addWidget(self.priority_box)
        list_layout.addLayout(queue_pick_layout)
        queue_button_layout = QHBoxLayout()
        queue_button_layout.addWidget(self.queue_add_button)
        queue_button_layout.addWidget(self.queue_next_button)
        list_layout.addLayout(queue_button_layout)

        main_layout = QVBoxLayout()
        main_layout.addWidget(heading)

        top_layout = QHBoxLayout()
        top_layout.addLayout(list_layout, 1)
        top_layout.addLayout(video_layout, 3)
        main_layout.addLayout(top_layout)

        main_layout.addLayout(control_layout)
        main_layout.addWidget(self.progress)
        main_layout.addWidget(self.status_label)
        self.setLayout(main_layout)

    def _on_song_selection(self, _current, _previous=None) -> None:
        """
        Handle song selection from the view.

        Args:
            current: The currently selected item.
            previous: The previously selected item.
        """
        item = self.song_list.currentItem()
        if item is not None:
            self.song_selected.emit(item.text())

    def set_song_list(self, songs: List[str]) -> None:
        """
        Populate the song list with available MP4 titles.

        Args:
            songs (List[str]): List of song filenames.
        """
        self.song_list.clear()
        for song in songs:
            self.song_list.addItem(song)
        self.queue_song_box.clear()
        self.queue_song_box.addItems(songs)

    def set_queue_list(self, queue: List[Tuple[int, str]]) -> None:
        """
        Show the queued songs in the order they will be sung.

        Args:
            queue (List[Tuple[int, str]]): (priority, song) pairs, next song first.
        """
        self.queue_list.clear()
        for priority, song in queue:
            self.queue_list.addItem(f"[{priority}] {song}")

    def highlight_song(self, song_name: str) -> None:
        """
        Highlight a song in the song list without emitting song_selected.

        Args:
            song_name (str): The song to highlight.
        """
        matches = self.song_list.findItems(song_name, Qt.MatchExactly)
        if matches:
            self.song_list.blockSignals(True)
            self.song_list.setCurrentItem(matches[0])
            self.song_list.blockSignals(False)

    def _on_queue_add(self, _checked=False) -> None:
        """
        Send the song and priority chosen in the queue controls.
        """
        self.queue_add_pressed.emit(
            self.queue_song_box.currentText(), self.priority_box.value()
        )

    def get_selected_song_name(self) -> str:
        """
        Return the currently selected song title.

        Returns:
            The selected song name or empty string if none.
        """
        item = self.song_list.currentItem()
        return item.text() if item is not None else ""

    def set_status(self, text: str) -> None:
        """
        Update the status label text.

        Args:
            text (str): The status text to display.

        """
        self.status_label.setText(text)

    def load_video(self, path: str) -> None:
        """
        Show a placeholder for the selected video file.

        Args:
            path (str): The path to the video file.

        """
        self.video_label.setText(f"Loaded: {Path(path).name}")
        self.video_label.setStyleSheet("background-color: black; color: white;")

    def set_video_frame(self, frame: np.ndarray) -> None:
        """
        Render a video frame into the video display widget.

        Args:
            frame (np.ndarray): The video frame as a numpy array.

        """
        target_width = self.video_label.width() or frame.shape[1]
        target_height = self.video_label.height() or frame.shape[0]
        if frame.shape[1] != target_width or frame.shape[0] != target_height:
            frame = cv2.resize(
                frame, (target_width, target_height), interpolation=cv2.INTER_AREA
            )
        height, width, channels = frame.shape
        bytes_per_line = channels * width
        image = QImage(
            frame.data, width, height, bytes_per_line, QImage.Format.Format_BGR888
        )
        pixmap = QPixmap.fromImage(image)
        self.video_label.setPixmap(pixmap)

    def clear_video(self) -> None:
        """
        Clear the video display and show the default placeholder.
        """
        self.video_label.setPixmap(QPixmap())
        self.video_label.setText("Select a song to load video")
        self.video_label.setStyleSheet("background-color: black; color: white;")

    def update_progress(self, position_ms: int, duration_ms: int) -> None:
        """
        Update the progress bar using media position and duration.

        Args:
            position_ms (int): Current position in milliseconds.
            duration_ms (int): Total duration in milliseconds.

        """
        if duration_ms <= 0:
            return
        ratio = min(max(position_ms / duration_ms, 0.0), 1.0)
        self.progress.setValue(int(ratio * 100))
        current_seconds = position_ms // 1000
        duration_seconds = duration_ms // 1000
        time_str = (
            f"{current_seconds // 60:02d}:{current_seconds % 60:02d} / "
            f"{duration_seconds // 60:02d}:{duration_seconds % 60:02d}"
        )
        self.status_label.setText(time_str)
    
    def display_score(self, score: float = None):
        """
        Updates the UI to show the user's pitch score.
        
        Args:
            score (float): The calculated score, or None to reset the display.
        """
        if score is None:
            self.score_label.setText("Score: --")
            self.plot_button.setEnabled(False)
        else:
            # Format the float to one decimal place for a cleaner UI
            self.score_label.setText(f"Score: {score:.1f} / 100")
            self.plot_button.setEnabled(True)