#!/usr/bin/env python3
"""Validation GUI for trsproc transcription review.

Provides a PyQt6-based graphical interface for reviewing and validating
transcription segments with audio playback, error counting, and progress
tracking. The main entry point is :class:`TranscriptionValidatorGUI`.
"""

from __future__ import annotations

import shutil
import time

import pandas as pd
from PyQt6.QtCore import QSignalBlocker, QSize, Qt, QTimer, QUrl
from PyQt6.QtGui import (
    QCloseEvent,
    QCursor,
    QGuiApplication,
    QKeySequence,
    QMouseEvent,
    QShortcut,
    QShowEvent,
)
from PyQt6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)
from typing_extensions import override

from trsproc.validation.io import (
    COL_FILE,
    COL_VALIDATED,
    compute_totals,
    load_validation_tsv,
    save_validated_tsv_atomic,
)


class DirtyAction:
    """Constants for dirty-state handling during navigation.

    Attributes:
        CLEAN: No unsaved changes.
        SAVED: Changes were saved by the user.
        DISCARDED: Changes were discarded.
        CANCELLED: The operation was cancelled.
    """

    CLEAN = "clean"
    SAVED = "saved"
    DISCARDED = "discarded"
    CANCELLED = "cancelled"


APP_BG = "#F5F6F8"
PANEL_BG = "#FFFFFF"
BORDER = "#E0E3E7"
TEXT = "#333333"

COMMON_BUTTON_STYLE = """
QPushButton {
    background-color: #F2F3F5;
    border: 1px solid #DADDE1;
    border-radius: 6px;
    padding: 8px 14px;
    font-weight: 600;
    color: #333333;
}
QPushButton:hover { background-color: #E8EAED; }
QPushButton:pressed { background-color: #DDE1E6; }
QPushButton:disabled {
    background-color: #F2F3F5;
    color: #9AA0A6;
    border: 1px solid #E6E8EB;
}
"""

PRIMARY_BUTTON_STYLE = """
QPushButton {
    background-color: #E7ECF5;
    border: 1px solid #C9D2E3;
    border-radius: 6px;
    padding: 8px 14px;
    font-weight: 600;
    color: #2F3A4A;
}
QPushButton:hover { background-color: #DCE3F0; }
QPushButton:pressed { background-color: #CFD9EA; }
QPushButton:disabled {
    background-color: #EEF2F8;
    color: #8B93A1;
    border: 1px solid #DCE3F0;
}
"""

ICON_BUTTON_STYLE = """
QPushButton {
    background-color: #F2F3F5;
    border: 1px solid #DADDE1;
    border-radius: 6px;
    padding: 0px;
    font-size: 18px;
    font-weight: 700;
    color: #333333;
    text-align: center;
}
QPushButton:hover { background-color: #E8EAED; }
QPushButton:pressed { background-color: #DDE1E6; }
QPushButton:disabled {
    background-color: #F2F3F5;
    color: #9AA0A6;
    border: 1px solid #E6E8EB;
}
"""

LIST_STYLE = f"""
QListWidget {{
    background-color: {PANEL_BG};
    border: 1px solid {BORDER};
    outline: none;
}}
QListWidget::item {{
    padding: 6px 8px;
    border: none;
}}
QListWidget::item:selected {{
    background-color: #EEF1F5;
    color: {TEXT};
    border: none;
}}
QListWidget::item:focus {{ outline: none; }}
"""

SEEK_BAR_STYLE = """
QSlider::groove:horizontal {
    height: 4px;
    background: #F0F0EE;
}
QSlider::sub-page:horizontal { background: #D2D8E0; }
QSlider::handle:horizontal {
    background: #D2D8E0;
    width: 10px;
    margin: -4px 0;
    border-radius: 5px;
}
"""

TRANSCRIPT_STYLE = """
font-family: 'DejaVu Sans Mono';
font-size: 16px;
background-color: #FDFDFD;
padding: 10px;
border: 1px solid #DDD;
color: #333333;
"""

CONTEXT_STYLE = """
font-family: 'DejaVu Sans Mono';
font-size: 13px;
background-color: #F0F1F3;
padding: 6px 10px;
border: 1px solid #E3E5E8;
color: #7A7F87;
"""


ENTITY_STYLE = """
font-size: 15px;
font-weight: 600;
color: #1F3A5F;
background-color: #E7ECF5;
border: 1px solid #C9D2E3;
border-radius: 6px;
padding: 8px 10px;
"""

# keyboard hint shown next to the first counters (see _init_shortcuts)
HOTKEY_HINTS = ("← / →", "↓ / ↑")

# Save/Next calls arriving this soon after the previous one finished are
# clicks or Enter presses queued while the GUI was busy, not new decisions.
SAVE_COOLDOWN_S = 0.3


def format_ms(ms):
    """Convert a duration in milliseconds to a ``MM:SS`` formatted string.

    Args:
        ms: Duration in milliseconds.

    Returns:
        A string in ``"MM:SS"`` format, or ``"00:00"`` if the input is invalid.
    """
    if ms is None or ms < 0:
        return "00:00"
    sec = ms // 1000

    return f"{sec // 60:02d}:{sec % 60:02d}"


class ClickableSlider(QSlider):
    """A QSlider that responds to mouse clicks to jump to a position."""

    @override
    def mousePressEvent(self, ev: QMouseEvent | None) -> None:  # ty: ignore[invalid-method-override]
        """Handle mouse press events to allow click-to-seek behavior.

        Computes the slider ratio from the click position and sets the value
        accordingly.
        """
        # ev is never None,
        # the stubs are typed generated this way from cpp because a pointer can be null
        if ev is None:
            return

        if ev.button() == Qt.MouseButton.LeftButton:
            if self.orientation() == Qt.Orientation.Horizontal:
                ratio = ev.position().x() / max(1, self.width())
            else:
                ratio = 1.0 - (ev.position().y() / max(1, self.height()))

            ratio = max(0.0, min(1.0, ratio))
            new_value = int(self.minimum() + ratio * (self.maximum() - self.minimum()))
            self.setValue(new_value)
            self.sliderMoved.emit(new_value)
            ev.accept()
            return
        super().mousePressEvent(ev)


class ElidedLabel(QLabel):
    """A QLabel that shortens its text with "…" instead of widening the window.

    The middle of the text is elided so the start and the segment id at the
    end stay visible. The full text is shown as a tooltip.
    """

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._full_text = ""
        # ignore the text width when computing the window's minimum size
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(80)
        self.setText(text)

    @override
    def setText(self, a0: str | None) -> None:
        self._full_text = a0 or ""
        self.setToolTip(self._full_text)
        self._update_elided()

    @override
    def minimumSizeHint(self) -> QSize:
        return QSize(80, super().minimumSizeHint().height())

    @override
    def resizeEvent(self, a0) -> None:
        super().resizeEvent(a0)
        self._update_elided()

    def _update_elided(self) -> None:
        elided = self.fontMetrics().elidedText(
            self._full_text, Qt.TextElideMode.ElideMiddle, max(0, self.width())
        )
        super().setText(elided)


class TranscriptionValidatorGUI(QWidget):
    """PyQt6 GUI for validating audio transcription segments.

    Displays a segment list, transcript viewer, audio player, and error
    counters. Supports keyboard shortcuts for efficient navigation.

    Hotkeys:
        - ``Space``: Play / Pause
        - ``R``: Replay from start
        - ``Enter``: Save and Next
        - ``Left / Right``: first error counter -1 / +1
        - ``Down / Up``: second error counter -1 / +1
    """

    def __init__(self, paths):
        """Initialize the validation GUI.

        Args:
            paths: A :class:`~trsproc.validation.io.ValidationPaths` instance
                containing the input TSV path, audio directory, and output path.

        Raises:
            FileNotFoundError: If the input TSV file does not exist.
        """
        super().__init__()
        self.paths = paths
        self.mode = paths.mode

        if not self.paths.input_path.exists():
            raise FileNotFoundError(f"TSV not found: {self.paths.input_path}")

        self.df: pd.DataFrame = load_validation_tsv(self.paths.input_path, self.mode)
        self.current_index = 0
        self.dirty = False
        self._is_user_seeking = False
        self._last_save_end = 0.0
        self._placed = False
        self._init_ui()

    def _init_ui(self):
        """Build and initialize the main window layout.

        Sets up the left/right panels, populates the segment list, and
        connects signal/slot handlers. Shows an information dialog if the
        data is empty.
        """
        self.setWindowTitle(self.mode.window_title)
        self.resize(1050, 650)  # final size and position are set in showEvent
        self.setStyleSheet(f"background-color: {APP_BG};")

        root = QHBoxLayout(self)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter)

        splitter.addWidget(self._build_left_panel())
        splitter.addWidget(self._build_right_panel())
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([340, 710])

        self._init_shortcuts()
        self._populate_list()
        self.list_widget.currentRowChanged.connect(self.jump_to_index)

        if len(self.df) == 0:
            QMessageBox.information(self, "Empty file", "No data rows found.")
            self._set_controls_enabled(False)
            return

        self._refresh_ui()
        self.list_widget.blockSignals(True)
        self.list_widget.setCurrentRow(self.current_index)
        self.list_widget.blockSignals(False)

        return

    def _fit_to_screen(self, width, height):
        """Resize the window to ``width`` x ``height``, shrunk to fit the screen.

        Sizes are logical pixels, so on a 1920x1080 screen at 150% scaling
        only about 1280x672 is available once the taskbar is removed.
        The title bar is not part of the widget's size: keep a margin for it.
        """
        # before the first show, self.screen() is the primary screen, which
        # may not be the monitor the user works on: use the one under the mouse
        screen = QGuiApplication.screenAt(QCursor.pos()) or self.screen()
        if screen is None:
            self.resize(width, height)
            return
        avail = screen.availableGeometry()
        w = min(width, avail.width() - 20)
        h = min(height, avail.height() - 60)
        self.resize(w, h)
        self.move(avail.x() + (avail.width() - w) // 2, avail.y() + (avail.height() - h - 40) // 2)

    def _build_left_panel(self):
        """Create the segment list panel.

        Returns:
            A :class:`QListWidget` styled for segment navigation.
        """
        self.list_widget = QListWidget()
        self.list_widget.setMinimumWidth(260)
        self.list_widget.setStyleSheet(LIST_STYLE)

        return self.list_widget

    def _build_right_panel(self):
        """Create the right-side validation controls panel.

        Returns:
            A :class:`QWidget` containing the header, transcript viewer,
            audio player, error counters, and navigation buttons.
        """
        widget = QWidget()
        layout = QVBoxLayout(widget)

        layout.addLayout(self._build_header())
        # a long audio path must not widen the window
        self.hint_label = ElidedLabel("")
        self.hint_label.setStyleSheet("color: #B71C1C;")
        layout.addWidget(self.hint_label)
        layout.addLayout(self._build_transcript())
        layout.addLayout(self._build_player())
        layout.addSpacing(10)
        layout.addLayout(self._build_counters())
        layout.addSpacing(10)
        layout.addLayout(self._build_nav())

        return widget

    def _build_header(self):
        """Create the progress and file-info header.

        Returns:
            A :class:`QHBoxLayout` with progress status and current file labels.
        """
        layout = QHBoxLayout()
        self.status_label = QLabel("")
        self.file_label = ElidedLabel("")
        self.file_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.status_label.setStyleSheet("font-weight: 600; color: #333333;")

        layout.addWidget(self.status_label)
        layout.addSpacing(20)
        layout.addWidget(self.file_label, 1)

        return layout

    def _build_transcript(self):
        """Create the transcript text viewer.

        Depending on the validation mode, also creates the named entity line
        and the Before/After context boxes.

        Returns:
            A :class:`QVBoxLayout` with a label and a read-only
            :class:`QTextBrowser` for displaying the current transcript.
        """
        layout = QVBoxLayout()

        title_row = QHBoxLayout()
        label = QLabel("Transcript:")
        label.setStyleSheet("font-size: 14px; font-weight: 600; color: #333333;")
        self.speaker_label = QLabel("")
        self.speaker_label.setStyleSheet("font-size: 14px; color: #555555;")
        title_row.addWidget(label)
        title_row.addStretch()
        title_row.addWidget(self.speaker_label)
        layout.addLayout(title_row)

        self.entity_label: QLabel | None = None
        if self.mode.show_entity:
            self.entity_label = QLabel("")
            self.entity_label.setTextFormat(Qt.TextFormat.PlainText)
            self.entity_label.setWordWrap(True)
            self.entity_label.setStyleSheet(ENTITY_STYLE)
            layout.addWidget(self.entity_label)

        self.transcript_view = QTextBrowser()
        self.transcript_view.setStyleSheet(TRANSCRIPT_STYLE)

        self.prev_view: QTextBrowser | None = None
        self.next_view: QTextBrowser | None = None
        if self.mode.show_context:
            self.transcript_view.setMinimumHeight(70)
            self.prev_view = self._make_context_view()
            self.next_view = self._make_context_view()
            layout.addWidget(self._context_label("Before"))
            # extra height is shared 1:2:1 instead of going to the transcript only
            layout.addWidget(self.prev_view, 1)
            layout.addWidget(self.transcript_view, 2)
            layout.addWidget(self._context_label("After"))
            layout.addWidget(self.next_view, 1)
        else:
            self.transcript_view.setMinimumHeight(120)
            layout.addWidget(self.transcript_view)

        return layout

    def _make_context_view(self):
        """Create a small read-only box showing the neighbouring segment text."""
        view = QTextBrowser()
        view.setStyleSheet(CONTEXT_STYLE)
        view.setMinimumHeight(48)
        # keep arrow keys / space for the global shortcuts
        view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return view

    @staticmethod
    def _context_label(text):
        """Create the small caption placed above/below a context box."""
        lbl = QLabel(text)
        lbl.setStyleSheet("font-size: 12px; color: #888888;")
        return lbl

    def _build_player(self):
        """Create the audio playback section.

        Returns:
            A :class:`QVBoxLayout` containing the media player buttons,
            seek slider, and time label.
        """
        layout = QVBoxLayout()

        self._init_media_player()
        layout.addLayout(self._build_device_selector())
        layout.addLayout(self._build_player_buttons())
        layout.addWidget(self._build_seek_slider())
        layout.addWidget(self._build_time_label())
        self._connect_player_signals()

        return layout

    def _init_media_player(self):
        """Initialize the QMediaPlayer and QAudioOutput for audio playback."""
        self.media_player = QMediaPlayer()
        self.audio_output = QAudioOutput()
        self.media_player.setAudioOutput(self.audio_output)

        return

    def _build_player_buttons(self):
        """Create the playback control buttons.

        Returns:
            A :class:`QHBoxLayout` with Play, Pause, and Replay buttons.
        """
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self.play_btn = QPushButton("▶")
        self.pause_btn = QPushButton("⏸")
        self.replay_btn = QPushButton("↻")

        for btn in (self.play_btn, self.pause_btn, self.replay_btn):
            btn.setMinimumHeight(36)
            btn.setStyleSheet(ICON_BUTTON_STYLE)
            btn_row.addWidget(btn, 1)

        self.play_btn.clicked.connect(self.play_audio)
        self.pause_btn.clicked.connect(self.pause_audio)
        self.replay_btn.clicked.connect(self.replay_audio)

        return btn_row

    def _build_device_selector(self):
        self._follow_default = True
        row = QHBoxLayout()
        row.addWidget(QLabel("Output:"))
        self.device_combo = QComboBox()
        # a long device name must not widen the window: the combo elides it
        self.device_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.device_combo.setMinimumContentsLength(20)
        # an explicit minimum width overrides the combo's own minimumSizeHint,
        # which on Windows still follows the longest device name
        self.device_combo.setMinimumWidth(150)
        row.addWidget(self.device_combo, 1)
        self._refresh_output_devices(rebuild=False)
        self.device_combo.currentIndexChanged.connect(self._on_device_changed)

        self.media_devices = QMediaDevices(self)  # 참조를 유지해야 신호가 옴
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(800)
        self._refresh_timer.timeout.connect(self._refresh_output_devices)
        self.media_devices.audioOutputsChanged.connect(self._refresh_timer.start)

        return row

    @staticmethod
    def _dev_id(dev):
        return bytes(dev.id())

    def _refresh_output_devices(self, rebuild=True):
        available = QMediaDevices.audioOutputs()
        by_id = {self._dev_id(d): d for d in available}
        prev_ids = getattr(self, "_known_ids", set())
        default = QMediaDevices.defaultAudioOutput()
        current_id = self._dev_id(self.audio_output.device())

        # Follow the system default device unless the user picked one
        if self._follow_default or current_id not in by_id:
            wanted_id = self._dev_id(default)
        else:
            wanted_id = current_id
        if wanted_id not in by_id:
            wanted_id = None  # Default device info not updated yet: wait for the next signal

        with QSignalBlocker(self.device_combo):
            self.device_combo.clear()
            for dev in available:
                self.device_combo.addItem(dev.description(), dev)
            index = -1
            for i in range(self.device_combo.count()):
                if self._dev_id(self.device_combo.itemData(i)) == wanted_id:
                    index = i
                    break
            self.device_combo.setCurrentIndex(index)

        is_new = wanted_id is not None and wanted_id not in prev_ids
        self._known_ids = set(by_id)
        if rebuild and wanted_id is not None and wanted_id != current_id:
            self._rebuild_audio_output(by_id[wanted_id], settle=is_new)

    def _on_device_changed(self, index):
        dev = self.device_combo.itemData(index)
        if dev is not None:
            self._follow_default = self._dev_id(dev) == self._dev_id(
                QMediaDevices.defaultAudioOutput()
            )
            self._rebuild_audio_output(dev)

    def _rebuild_audio_output(self, device, settle=False):
        old = self.audio_output
        self.audio_output = QAudioOutput(device)
        self.audio_output.setVolume(old.volume())
        self.audio_output.setMuted(old.isMuted())

        src = self.media_player.source()
        self.media_player.setAudioOutput(self.audio_output)
        if not src.isEmpty():
            self.media_player.setSource(QUrl())
            self.media_player.setSource(src)

        if settle:
            dev_id = self._dev_id(device)
            QTimer.singleShot(1500, lambda: self._settle_output(dev_id))

    def _settle_output(self, dev_id):
        if self._dev_id(self.audio_output.device()) != dev_id:
            return  # The device changed again in the meantime
        was_playing = self.media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        for d in QMediaDevices.audioOutputs():  # Use the freshly fetched device object
            if self._dev_id(d) == dev_id:
                self._rebuild_audio_output(d)
                if was_playing:
                    self.media_player.play()
                return

    def _ensure_valid_output(self):
        self._refresh_output_devices()

    def _build_seek_slider(self):
        """Create the seek/progress slider.

        Returns:
            A :class:`ClickableSlider` configured for horizontal audio seeking.
        """
        self.position_slider = ClickableSlider(Qt.Orientation.Horizontal)
        self.position_slider.setRange(0, 0)
        self.position_slider.setEnabled(False)
        self.position_slider.setStyleSheet(SEEK_BAR_STYLE)

        return self.position_slider

    def _build_time_label(self):
        """Create the playback time display label.

        Returns:
            A :class:`QLabel` showing the current position and total duration.
        """
        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setStyleSheet("color: #555;")

        return self.time_label

    def _connect_player_signals(self):
        """Connect media player and slider signals to their handlers.

        Wires ``durationChanged``, ``positionChanged``, and slider events
        to the corresponding slot methods.
        """
        self.media_player.durationChanged.connect(self._on_duration_changed)
        self.media_player.positionChanged.connect(self._on_position_changed)
        self.position_slider.sliderMoved.connect(self._on_slider_moved)
        self.position_slider.sliderPressed.connect(self._on_slider_pressed)
        self.position_slider.sliderReleased.connect(self._on_slider_released)

        return

    def _make_spin(self, maximum: int = 100) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(0, maximum)
        if maximum == 1:
            # yes/no flag: say which value is which
            spin.setSpecialValueText("0 · OK")
            spin.setSuffix(" · error")
            spin.setFixedSize(130, 38)
        else:
            spin.setFixedSize(90, 38)
        spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        spin.valueChanged.connect(self._mark_dirty)
        return spin

    def _build_counters(self):
        """Create the error counters of the current validation mode.

        Returns:
            A :class:`QHBoxLayout` with one labelled :class:`QSpinBox` per
            counter of the mode.
        """
        layout = QHBoxLayout()
        self.spins: list[QSpinBox] = []

        for i, counter in enumerate(self.mode.counters):
            spin = self._make_spin(counter.max_value)
            self.spins.append(spin)

            text = counter.label
            if i < len(HOTKEY_HINTS):
                text = f"{text} ({HOTKEY_HINTS[i]})"

            box = QVBoxLayout()
            lbl = QLabel(text)
            lbl.setStyleSheet("font-weight: 500; color: #333333;")
            box.addWidget(lbl, alignment=Qt.AlignmentFlag.AlignHCenter)
            box.addWidget(spin, alignment=Qt.AlignmentFlag.AlignHCenter)
            layout.addLayout(box, 1)

        return layout

    def _build_nav(self):
        """Create the navigation controls.

        Returns:
            A :class:`QHBoxLayout` with Previous and Save/Next buttons.
        """
        layout = QHBoxLayout()

        self.prev_btn = QPushButton("Previous")
        self.prev_btn.setMinimumHeight(38)
        self.prev_btn.setStyleSheet(COMMON_BUTTON_STYLE)
        self.prev_btn.clicked.connect(self.prev_item)

        self.save_next_btn = QPushButton("Save / Next (Enter)")
        self.save_next_btn.setMinimumHeight(38)
        self.save_next_btn.setStyleSheet(PRIMARY_BUTTON_STYLE)
        self.save_next_btn.clicked.connect(self.save_and_next)

        layout.addWidget(self.prev_btn)
        layout.addWidget(self.save_next_btn)

        return layout

    def _init_shortcuts(self):
        """Register keyboard shortcuts for playback and navigation.

        Shortcuts:
            - ``Space``: toggle play/pause
            - ``R``: replay from start
            - ``Return/Enter``: save and next
            - ``Left/Right``: decrease/increase the first error counter
            - ``Down/Up``: decrease/increase the second error counter
        """
        QShortcut(QKeySequence("Space"), self).activated.connect(self.toggle_play_pause)
        QShortcut(QKeySequence("R"), self).activated.connect(self.replay_audio)
        QShortcut(QKeySequence("Return"), self).activated.connect(self.save_and_next)
        QShortcut(QKeySequence("Enter"), self).activated.connect(self.save_and_next)
        QShortcut(QKeySequence("Left"), self).activated.connect(lambda: self._adjust_counter(0, -1))
        QShortcut(QKeySequence("Right"), self).activated.connect(
            lambda: self._adjust_counter(0, +1)
        )
        QShortcut(QKeySequence("Down"), self).activated.connect(lambda: self._adjust_counter(1, -1))
        QShortcut(QKeySequence("Up"), self).activated.connect(lambda: self._adjust_counter(1, +1))

        return

    def _set_controls_enabled(self, enabled):
        """Enable or disable all player and navigation controls.

        Args:
            enabled: ``True`` to enable controls, ``False`` to disable.
        """
        for w in (
            self.play_btn,
            self.pause_btn,
            self.replay_btn,
            self.save_next_btn,
            self.prev_btn,
            self.position_slider,
        ):
            w.setEnabled(enabled)

        return

    def _wav_name(self, idx):
        """Build the WAV filename for a row at the given index.

        Args:
            idx: Row index in the DataFrame.

        Returns:
            The WAV filename as ``"<file_name>_<id>.wav"``. A trailing
            ``.trs`` of the file name is dropped (named entity samples keep it).
        """
        row = self.df.iloc[idx]
        file_part = str(row[COL_FILE]).removesuffix(".trs")

        return f"{file_part}_{str(row[self.mode.id_col]).strip()}.wav"

    def _audio_path(self, idx):
        """Build the full path to the WAV file for a segment.

        Args:
            idx: Row index in the DataFrame.

        Returns:
            The full :class:`Path` to the WAV audio file.
        """

        return self.paths.audio_dir / self._wav_name(idx)

    def _is_done(self, idx):
        """Check whether a segment has already been validated.

        Args:
            idx: Row index in the DataFrame.

        Returns:
            ``True`` if the segment's ``validated`` column equals 1.
        """

        return int(self.df.iloc[idx].get(COL_VALIDATED, 0)) == 1

    def _list_label(self, idx):
        """Create a formatted list item label with a status icon.

        Args:
            idx: Row index in the DataFrame.

        Returns:
            A string with ``✓`` for validated segments, ``⚠`` for missing
            audio, or the plain WAV filename.
        """
        wav = self._wav_name(idx)
        if not self._audio_path(idx).exists():
            return f"⚠ {wav}"
        if self._is_done(idx):
            return f"✓ {wav}"

        return wav

    def _populate_list(self):
        """Populate the list widget with segment labels from the DataFrame."""
        self.list_widget.clear()
        for i in range(len(self.df)):
            self.list_widget.addItem(QListWidgetItem(self._list_label(i)))

        return

    def _update_list_item(self, idx):
        """Refresh the label of a single list item after validation changes.

        Args:
            idx: Row index of the segment to update.
        """
        item = self.list_widget.item(idx)
        if item:
            item.setText(self._list_label(idx))

        return

    def _go_to(self, idx):
        """Navigate the UI to a specific segment index.

        Args:
            idx: Target row index in the DataFrame.
        """
        self.current_index = idx
        self._refresh_ui()
        self.list_widget.blockSignals(True)
        self.list_widget.setCurrentRow(idx)
        self.list_widget.blockSignals(False)

        return

    def _mark_dirty(self):
        """Set the dirty flag to indicate unsaved changes."""
        self.dirty = True

        return

    def _handle_dirty(self):
        """Resolve unsaved changes before navigation.

        If the dirty flag is set, prompts the user to save, discard, or
        cancel. Saves the row if the user agrees.

        Returns:
            A :attr:`DirtyAction` constant indicating the outcome.
        """
        if not self.dirty:
            return DirtyAction.CLEAN

        r = self._ask_save_before_continue()

        if r == QMessageBox.StandardButton.Cancel:
            return DirtyAction.CANCELLED

        if r == QMessageBox.StandardButton.Yes:
            self._save_row()
            self._update_list_item(self.current_index)
            return DirtyAction.SAVED

        self.dirty = False

        return DirtyAction.DISCARDED

    def _ask_save_before_continue(self):
        """Show a confirmation dialog for unsaved changes.

        Returns:
            The :class:`QMessageBox.StandardButton` chosen by the user
            (Yes, No, or Cancel).
        """
        return QMessageBox.question(
            self,
            "Unsaved changes",
            "You have unsaved changes.\nSave before continuing?",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No
            | QMessageBox.StandardButton.Cancel,
        )

    def _save_row(self):
        """Save the current row's error counts to the DataFrame and disk.

        Marks the row as validated and writes the output TSV atomically.
        """
        for spin, counter in zip(self.spins, self.mode.counters, strict=True):
            self.df.at[self.current_index, counter.column] = int(spin.value())
        self.df.at[self.current_index, COL_VALIDATED] = 1
        save_validated_tsv_atomic(self.df, self.paths.output_path, self.mode)
        self.dirty = False

        return

    def _refresh_ui(self):
        """Refresh the UI to display the current segment's data.

        Updates the header, transcript, audio player, and error counters.
        Resets the dirty flag.
        """
        row = self.df.iloc[self.current_index]

        self._update_header()
        self._update_transcript(row)
        self._load_current_audio()
        self._restore_spin_values(row)

        self.dirty = False

        return

    def _update_header(self):
        """Update the progress and current-file labels for the current index."""
        self.status_label.setText(f"Progress: {self.current_index + 1} / {len(self.df)}")
        self.file_label.setText(f"Current File: {self._wav_name(self.current_index)}")

        return

    def _update_transcript(self, row):
        """Display the transcript text for the current row.

        Args:
            row: The current pandas Series row from the DataFrame.
        """
        speaker = str(row.get("speaker", "")).strip()
        sex = str(row.get("speaker_sex", "")).strip()
        self.speaker_label.setText(f"Speaker: {speaker or '?'} ({sex or '?'})")
        self.transcript_view.setPlainText(str(row[self.mode.text_col]))

        if self.entity_label is not None:
            ne_class = str(row.get("ne_class", "")).strip()
            ne_content = str(row.get("ne_content", "")).strip()
            self.entity_label.setText(f"Named entity: [{ne_class}] {ne_content}")

        if self.prev_view is not None and self.next_view is not None:
            self.prev_view.setPlainText(str(row.get("prev_content", "")))
            self.next_view.setPlainText(str(row.get("next_content", "")))

        return

    def _load_current_audio(self):
        """Load the audio file for the current segment into the media player.

        If the audio file is missing, disables controls and shows a warning hint.
        """
        audio_path = self._audio_path(self.current_index)

        if audio_path.exists():
            self.hint_label.setText("")
            self._set_controls_enabled(True)
            self._ensure_valid_output()
            self.media_player.setSource(QUrl.fromLocalFile(str(audio_path)))
        else:
            self.hint_label.setText(f"⚠ Audio file not found: {audio_path}")
            self._set_controls_enabled(False)
            self.media_player.setSource(QUrl())
            with QSignalBlocker(self.position_slider):
                self.position_slider.setRange(0, 0)
                self.position_slider.setValue(0)
            self.time_label.setText("00:00 / 00:00")

        return

    def _restore_spin_values(self, row):
        """Restore the spinbox values from the DataFrame row.

        Signals are blocked during restoration to avoid triggering the
        dirty-state handler.

        Args:
            row: The current pandas Series row from the DataFrame.
        """
        for spin, counter in zip(self.spins, self.mode.counters, strict=True):
            with QSignalBlocker(spin):
                spin.setValue(int(row[counter.column]))

        return

    def _on_duration_changed(self, duration_ms):
        """Handle audio duration changes (Qt slot).

        Updates the seek bar range and enables/disables it based on
        whether a source is loaded.

        Args:
            duration_ms: New audio duration in milliseconds.
        """
        duration_ms = max(0, int(duration_ms))
        with QSignalBlocker(self.position_slider):
            self.position_slider.setRange(0, duration_ms)
        self.position_slider.setEnabled(
            duration_ms > 0 and not self.media_player.source().isEmpty()
        )
        self._update_time_label(self.media_player.position(), duration_ms)

        return

    def _on_position_changed(self, position_ms):
        """Handle playback position changes (Qt slot).

        Updates the seek bar position unless the user is currently dragging it.

        Args:
            position_ms: Current playback position in milliseconds.
        """
        position_ms = max(0, int(position_ms))
        if not self._is_user_seeking:
            with QSignalBlocker(self.position_slider):
                self.position_slider.setValue(position_ms)
        self._update_time_label(position_ms, self.media_player.duration())

        return

    def _on_slider_pressed(self):
        """Handle slider press: enable user-seeking state."""
        self._is_user_seeking = True

        return

    def _on_slider_released(self):
        """Handle slider release: disable user-seeking state and seek to position."""
        self._is_user_seeking = False
        self.media_player.setPosition(int(self.position_slider.value()))

        return

    def _on_slider_moved(self, value_ms):
        """Handle slider drag: seek the audio to the slider value.

        Args:
            value_ms: New slider position in milliseconds.
        """
        self.media_player.setPosition(int(value_ms))

        return

    def _update_time_label(self, pos_ms, dur_ms):
        """Update the time label with the current position and duration.

        Args:
            pos_ms: Current playback position in milliseconds.
            dur_ms: Total audio duration in milliseconds.
        """
        self.time_label.setText(
            f"{format_ms(max(0, int(pos_ms)))} / {format_ms(max(0, int(dur_ms)))}"
        )

        return

    def play_audio(self):
        """Start audio playback from the current position."""
        if not self.media_player.source().isEmpty():
            self._ensure_valid_output()
            if self.media_player.position() >= self.media_player.duration():
                self.media_player.setPosition(0)
            self.media_player.play()

        return

    def pause_audio(self):
        """Pause audio playback."""
        if not self.media_player.source().isEmpty():
            self.media_player.pause()

        return

    def toggle_play_pause(self):
        """Toggle between play and pause states."""
        if self.media_player.source().isEmpty():
            return
        if self.media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.media_player.pause()
        else:
            self._ensure_valid_output()
            self.media_player.play()

        return

    def replay_audio(self):
        """Restart audio playback from the beginning."""
        if not self.media_player.source().isEmpty():
            self._ensure_valid_output()
            self.media_player.setPosition(0)
            self.media_player.play()

        return

    def _adjust_counter(self, index, delta):
        """Adjust an error counter by a delta value.

        Args:
            index: Position of the counter in the mode's counter list.
            delta: Integer amount to add to the counter (positive or negative).
        """
        if index >= len(self.spins):
            return
        spin = self.spins[index]
        spin.setValue(max(spin.minimum(), min(spin.maximum(), spin.value() + delta)))

        return

    def jump_to_index(self, new_idx):
        """Jump to a segment selected from the list (Qt slot).

        Handles dirty-state resolution before navigating.

        Args:
            new_idx: Target row index in the DataFrame.
        """
        if new_idx < 0 or new_idx >= len(self.df):
            return

        result = self._handle_dirty()
        if result == DirtyAction.CANCELLED:
            self.list_widget.blockSignals(True)
            self.list_widget.setCurrentRow(self.current_index)
            self.list_widget.blockSignals(False)
            return

        self._go_to(new_idx)

        return

    def save_and_next(self):
        """Save the current segment and move to the next one.

        If this is the last segment, triggers the validation summary.

        Clicks or Enter presses queued while the previous call was running
        are ignored, so an unseen segment is never saved by accident.
        """
        if time.monotonic() - self._last_save_end < SAVE_COOLDOWN_S:
            return

        # Immediate feedback. repaint() only draws the button; unlike
        # processEvents() it does not handle queued input (no re-entry).
        self.save_next_btn.setEnabled(False)
        self.save_next_btn.setText("Saving...")
        self.save_next_btn.repaint()

        try:
            self._save_row()
            self._update_list_item(self.current_index)

            if self.current_index >= len(self.df) - 1:
                self._finish_validation()
            else:
                self._go_to(self.current_index + 1)
        finally:
            self.save_next_btn.setText("Save / Next (Enter)")
            # keep it disabled when the segment's audio is missing
            self.save_next_btn.setEnabled(self._audio_path(self.current_index).exists())
            self._last_save_end = time.monotonic()

        return

    def _finish_validation(self):
        """Show the final validation summary and offer optional audio cleanup.

        Displays the total of each error counter, then asks whether to delete
        the temporary audio files.
        """
        totals = compute_totals(self.df, self.mode)
        summary = "\n".join(
            f"Total {counter.label}: {total}"
            for counter, total in zip(self.mode.counters, totals, strict=True)
        )

        QMessageBox.information(
            self,
            "Final Summary",
            f"All data saved!\n\nOutput: {self.paths.output_path}\n\n{summary}",
        )

        r = QMessageBox.question(
            self,
            "Clean up",
            f"Delete audio segments from {self.paths.audio_dir.name} folder?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,  # a stray Enter must not delete
        )

        if r == QMessageBox.StandardButton.Yes:
            self._cleanup_audio_dir()

        return

    def _cleanup_audio_dir(self):
        """Stop playback and remove the temporary audio directory."""
        self.media_player.stop()
        self.media_player.setSource(QUrl())

        if self.paths.audio_dir.exists() and self.paths.audio_dir.is_dir():
            shutil.rmtree(self.paths.audio_dir)

        return

    def prev_item(self):
        """Navigate to the previous segment.

        Handles dirty-state resolution before moving.
        """
        if self.current_index <= 0:
            return
        if self._handle_dirty() == DirtyAction.CANCELLED:
            return
        self._go_to(self.current_index - 1)

        return

    @override
    def showEvent(self, a0: QShowEvent | None) -> None:
        """Fit the window to its screen the first time it is shown."""
        super().showEvent(a0)
        if not self._placed:
            self._placed = True
            self._fit_to_screen(1050, 650)

    @override
    def closeEvent(self, a0: QCloseEvent | None) -> None:
        """Handle window close event: resolve unsaved changes before closing.

        If the user cancels, the close event is ignored.
        """

        # a0 is never None,
        # the stubs are typed generated this way from cpp because a pointer can be null
        if a0 is None:
            return

        result = self._handle_dirty()
        if result == DirtyAction.CANCELLED:
            a0.ignore()
            return
        if result == DirtyAction.SAVED:
            pass  # already saved inside _handle_dirty
        a0.accept()
