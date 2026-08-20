from __future__ import annotations

import sys
import shutil
import subprocess
import tempfile
import time
import os
from datetime import datetime
from pathlib import Path

from .exporters import write_docx, write_srt, write_text
from .models import TranscriptSegment
from .services import (
    AmazonTranscriptionService,
    AssemblyAITranscriptionService,
    MediaService,
    RecordingService,
    SummaryService,
    TranscriptionService,
    load_media_metadata,
    move_media_structure,
    safe_project_name,
    save_media_metadata,
)

try:
    from PySide6.QtCore import QSettings, QSharedMemory, QThread, QTimer, Qt, Signal, QUrl
    from PySide6.QtGui import QAction, QFont
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QFileDialog,
        QFormLayout,
        QFrame,
        QHBoxLayout,
        QLabel,
        QListWidget,
        QMainWindow,
        QMessageBox,
        QInputDialog,
        QLineEdit,
        QPushButton,
        QProgressBar,
        QSlider,
        QStackedWidget,
        QTabWidget,
        QTextEdit,
        QVBoxLayout,
        QWidget,
    )
except ImportError:
    QApplication = None
    QThread = object
    QMainWindow = object

    def Signal(*_args):
        return None


class TranscriptionThread(QThread):
    segment_ready = Signal(object)
    status_changed = Signal(str)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, path: Path, model: str, language: str | None, provider: str, provider_keys: dict[str, str]) -> None:
        super().__init__()
        self.path = path
        self.model = model
        self.language = language
        self.provider = provider
        self.provider_keys = provider_keys

    def run(self) -> None:
        try:
            if self.provider.lower() == "amazon":
                service = AmazonTranscriptionService()
                segments = service.transcribe(
                    self.path,
                    language_code=None if str(self.provider_keys.get("aws_detect_language", "")).lower() == "true" else self.language,
                    access_key=self.provider_keys.get("aws_access_key", ""),
                    secret_key=self.provider_keys.get("aws_secret_key", ""),
                    session_token=self.provider_keys.get("aws_session_token", ""),
                    region=self.provider_keys.get("aws_region", ""),
                    bucket=self.provider_keys.get("aws_bucket", ""),
                    on_status=self.status_changed.emit,
                )
            elif self.provider.lower() == "assemblyai":
                service = AssemblyAITranscriptionService()
                segments = service.transcribe(
                    self.path,
                    language_code=self.language,
                    api_key=self.provider_keys.get("assemblyai_api_key", ""),
                    on_segment=self.segment_ready.emit,
                    on_status=self.status_changed.emit,
                )
            else:
                segments = TranscriptionService().transcribe(
                    self.path,
                    self.model,
                    self.segment_ready.emit,
                    self.status_changed.emit,
                    language=self.language,
                    api_key=self.provider_keys.get("openai_api_key", ""),
                )
            self.completed.emit(segments)
        except Exception as error:
            self.failed.emit(str(error))


class DeviceDiscoveryThread(QThread):
    devices_ready = Signal(object)

    def run(self) -> None:
        self.devices_ready.emit(RecordingService.list_input_devices())


class MediaImportThread(QThread):
    completed = Signal(object)
    status_changed = Signal(str)
    failed = Signal(str)

    def __init__(self, source: Path, target: Path) -> None:
        super().__init__()
        self.source = source
        self.target = target

    def run(self) -> None:
        temporary_path = None
        source_path = None
        try:
            self.status_changed.emit("Preparing media import")
            self.target.parent.mkdir(parents=True, exist_ok=True)
            if self.source.suffix.lower() in MediaService.video_extensions:
                self.status_changed.emit("Extracting voice from video")
                temporary_path = MediaService.extract_audio(self.source)
                source_path = temporary_path
            else:
                self.status_changed.emit("Copying audio")
                source_path = self.source
            if source_path.suffix.lower() != ".mp3":
                self.status_changed.emit("Converting to MP3")
                ffmpeg = MediaService.ffmpeg_path()
                if ffmpeg is None:
                    raise RuntimeError("FFmpeg is required to convert media to MP3.")
                mp3_target = self.target.with_suffix(".mp3")
                subprocess.run(
                    [
                        ffmpeg,
                        "-y",
                        "-i",
                        str(source_path),
                        "-ac",
                        "1",
                        "-ar",
                        "16000",
                        "-c:a",
                        "libmp3lame",
                        "-q:a",
                        "2",
                        str(mp3_target),
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                self.target = mp3_target
            else:
                shutil.copy2(source_path, self.target)
            self.status_changed.emit("Media import complete")
            self.completed.emit(self.target)
        except Exception as error:
            self.failed.emit(str(error))
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)


class MomThread(QThread):
    completed = Signal(str)
    failed = Signal(str)

    def __init__(self, segments: list[TranscriptSegment]) -> None:
        super().__init__()
        self.segments = segments

    def run(self) -> None:
        try:
            self.completed.emit(SummaryService.generate_mom(self.segments))
        except Exception as error:
            self.failed.emit(str(error))


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("AI Transcription Studio")
        self._set_app_icon()
        self.resize(1180, 760)
        self.recording = RecordingService()
        self.recording_path: Path | None = None
        self.media_path: Path | None = None
        self.settings_store = QSettings("AITranscriptionStudio", "AITranscriptionStudio")
        saved_api_key = str(self.settings_store.value("openai_api_key", "")).strip()
        if saved_api_key:
            os.environ["OPENAI_API_KEY"] = saved_api_key
        # Hydrate AWS settings into environment for Amazon Transcribe use
        saved_region = str(self.settings_store.value("aws_region", "")).strip()
        if saved_region:
            os.environ["AWS_REGION"] = saved_region
            os.environ["AWS_DEFAULT_REGION"] = saved_region
        saved_bucket = str(self.settings_store.value("aws_transcribe_bucket", "")).strip()
        if saved_bucket:
            os.environ["AWS_TRANSCRIBE_BUCKET"] = saved_bucket
        saved_language = str(self.settings_store.value("aws_transcribe_language", "")).strip()
        if saved_language:
            os.environ["AWS_TRANSCRIBE_LANGUAGE_CODE"] = saved_language
        saved_access_key = str(self.settings_store.value("aws_access_key_id", "")).strip()
        if saved_access_key:
            os.environ["AWS_ACCESS_KEY_ID"] = saved_access_key
        saved_secret_key = str(self.settings_store.value("aws_secret_access_key", "")).strip()
        if saved_secret_key:
            os.environ["AWS_SECRET_ACCESS_KEY"] = saved_secret_key
        saved_session_token = str(self.settings_store.value("aws_session_token", "")).strip()
        if saved_session_token:
            os.environ["AWS_SESSION_TOKEN"] = saved_session_token
        saved_aai_key = str(self.settings_store.value("assemblyai_api_key", "")).strip()
        if saved_aai_key:
            os.environ["ASSEMBLYAI_API_KEY"] = saved_aai_key
        self.segments: list[TranscriptSegment] = []
        configured_media_root = str(self.settings_store.value("media_directory", "")).strip()
        self.media_root = Path(configured_media_root) if configured_media_root else Path.cwd() / "MEDIA"
        self.media_root.mkdir(parents=True, exist_ok=True)
        self.projects: list[str] = []
        self.current_project = "Default"
        self.audio_output = QAudioOutput(self)
        self.media_player = QMediaPlayer(self)
        self.media_player.setAudioOutput(self.audio_output)
        self.media_player.playbackStateChanged.connect(self.playback_state_changed)
        self.media_player.errorOccurred.connect(self.playback_error)
        self.media_player.positionChanged.connect(self.playback_position_changed)
        self.media_player.durationChanged.connect(self.playback_duration_changed)
        self.started_at = 0.0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_elapsed)
        self.build_ui()
        self.load_projects()
        self.start_device_discovery()
        self.update_capability_status()

    def build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(28, 24, 28, 22)
        outer.setSpacing(18)

        header = QHBoxLayout()
        title = QLabel("AI Transcription Studio")
        title.setObjectName("title")
        subtitle = QLabel("Local capture, transcription, and export")
        subtitle.setObjectName("subtitle")
        header.addWidget(title)
        header.addSpacing(18)
        header.addWidget(subtitle)
        header.addStretch()
        self.status_pill = QLabel("READY")
        self.status_pill.setObjectName("statusPill")
        header.addWidget(self.status_pill)
        outer.addLayout(header)

        tabs = QTabWidget()
        tabs.addTab(self.capture_page(), "Capture")
        tabs.addTab(self.workspace_page(), "Workspace")
        tabs.addTab(self.settings_page(), "Settings")
        outer.addWidget(tabs)

        self.status_bar = QLabel()
        self.status_bar.setObjectName("statusBar")
        self.copyright_label = QLabel("© AVAKIO SOFTWARE")
        self.copyright_label.setObjectName("copyright")
        footer = QHBoxLayout()
        footer.addWidget(self.status_bar, 1)
        footer.addWidget(self.copyright_label, 0, Qt.AlignmentFlag.AlignRight)
        outer.addLayout(footer)
        self.apply_style()

    def capture_page(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(0, 18, 0, 0)
        layout.setSpacing(18)

        panel = QFrame()
        panel.setObjectName("panel")
        form = QFormLayout(panel)
        form.setContentsMargins(24, 22, 24, 22)
        form.setVerticalSpacing(16)
        self.source_combo = QComboBox()
        self.source_combo.addItems(["Microphone", "System audio (loopback)", "Microphone + system audio"])
        form.addRow("Input source", self.source_combo)
        self.device_combo = QComboBox()
        self.device_combo.addItem("Default microphone")
        form.addRow("Microphone", self.device_combo)
        form.addRow("Output language", QLabel("English (translated by OpenAI Whisper)"))
        self.project_combo = QComboBox()
        self.project_combo.currentTextChanged.connect(self.select_project)
        self.new_project_button = QPushButton("New project")
        self.new_project_button.clicked.connect(self.create_project)
        project_row = QHBoxLayout()
        project_row.setSpacing(10)
        project_row.setContentsMargins(0, 0, 0, 0)
        project_row.addWidget(self.project_combo)
        project_row.addWidget(self.new_project_button)
        form.addRow("Project", project_row)
        self.start_button = QPushButton("Start recording")
        self.start_button.clicked.connect(self.start_recording)
        self.stop_button = QPushButton("Stop and save")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_recording)
        self.pause_button = QPushButton("Pause")
        self.pause_button.setEnabled(False)
        self.pause_button.clicked.connect(self.toggle_pause)
        button_row = QHBoxLayout()
        button_row.setSpacing(10)
        button_row.setContentsMargins(0, 0, 0, 0)
        button_row.addWidget(self.start_button)
        button_row.addWidget(self.pause_button)
        button_row.addWidget(self.stop_button)
        form.addRow("", button_row)
        layout.addWidget(panel, 1)

        summary = QFrame()
        summary.setObjectName("summaryPanel")
        summary_layout = QVBoxLayout(summary)
        summary_layout.setContentsMargins(28, 26, 28, 26)
        summary_layout.addWidget(QLabel("Session overview"), alignment=Qt.AlignmentFlag.AlignTop)
        self.elapsed_label = QLabel("00:00:00")
        self.elapsed_label.setObjectName("elapsed")
        summary_layout.addWidget(self.elapsed_label)
        self.recording_label = QLabel("No active recording")
        self.recording_label.setObjectName("muted")
        summary_layout.addWidget(self.recording_label)
        summary_layout.addWidget(QLabel("Input level"))
        self.level_meter = QProgressBar()
        self.level_meter.setRange(0, 100)
        self.level_meter.setValue(0)
        summary_layout.addWidget(self.level_meter)
        summary_layout.addSpacing(18)
        summary_layout.addWidget(QLabel("Capture directly from your microphone or Windows system output. Browser tabs, meetings, and media players work through loopback capture."))
        summary_layout.addStretch()
        layout.addWidget(summary, 2)
        return page

    def workspace_page(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(0, 18, 0, 0)
        layout.setSpacing(18)
        sidebar = QFrame()
        sidebar.setObjectName("panel")
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(18, 18, 18, 18)
        self.import_button = QPushButton("Import media")
        self.import_button.clicked.connect(self.import_media)
        side_layout.addWidget(self.import_button)
        self.workspace_project_combo = QComboBox()
        self.workspace_project_combo.currentTextChanged.connect(self.select_project)
        side_layout.addWidget(self.workspace_project_combo)
        self.media_list = QListWidget()
        self.media_list.currentRowChanged.connect(self.media_selected)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search recordings or comments...")
        self.search_input.textChanged.connect(self.refresh_media_list)
        side_layout.addWidget(self.search_input)
        side_layout.addWidget(self.media_list)
        self.delete_button = QPushButton("Delete recording")
        self.delete_button.setEnabled(False)
        self.delete_button.clicked.connect(self.delete_selected_media)
        side_layout.addWidget(self.delete_button)
        self.export_text_button = QPushButton("Export transcript")
        self.export_text_button.clicked.connect(self.export_transcript)
        self.export_srt_button = QPushButton("Export subtitles (.srt)")
        self.export_srt_button.clicked.connect(self.export_subtitles)
        side_layout.addWidget(self.export_text_button)
        side_layout.addWidget(self.export_srt_button)
        self.export_docx_button = QPushButton("Export document (.docx)")
        self.export_docx_button.clicked.connect(self.export_docx)
        side_layout.addWidget(self.export_docx_button)
        layout.addWidget(sidebar, 1)

        transcript_panel = QFrame()
        transcript_panel.setObjectName("panel")
        transcript_layout = QVBoxLayout(transcript_panel)
        transcript_layout.setContentsMargins(22, 18, 22, 18)
        heading = QHBoxLayout()
        heading.addWidget(QLabel("Transcript"))
        heading.addStretch()
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        heading.addWidget(self.progress)
        self.transcribe_button = QPushButton("Generate Transcript")
        self.transcribe_button.clicked.connect(self.transcribe_selected)
        heading.addWidget(self.transcribe_button)
        self.mom_button = QPushButton("Generate MoM")
        self.mom_button.setEnabled(False)
        self.mom_button.clicked.connect(self.generate_summary)
        heading.addWidget(self.mom_button)
        transcript_layout.addLayout(heading)
        self.transcript = QTextEdit()
        self.transcript.setPlaceholderText("Your local transcript will appear here...")
        self.transcript.setReadOnly(True)
        self.summary = QTextEdit()
        self.summary.setPlaceholderText("The offline MoM will appear here...")
        self.summary.setReadOnly(True)
        self.comment = QTextEdit()
        self.comment.setPlaceholderText("The selected media comment will appear here...")
        comment_page = QWidget()
        comment_layout = QVBoxLayout(comment_page)
        comment_layout.setContentsMargins(0, 0, 0, 0)
        self.comment_dates = QLabel("Created: none  |  Updated: none")
        self.comment_dates.setObjectName("muted")
        comment_layout.addWidget(self.comment_dates)
        comment_layout.addWidget(self.comment)
        save_comment_button = QPushButton("Save comment")
        save_comment_button.clicked.connect(self.save_comment)
        comment_layout.addWidget(save_comment_button, alignment=Qt.AlignmentFlag.AlignRight)
        self.workspace_tabs = QTabWidget()
        self.workspace_tabs.addTab(self.transcript, "Transcript")
        self.workspace_tabs.addTab(self.summary, "MoM")
        self.workspace_tabs.addTab(comment_page, "Comment")
        self.workspace_tabs.setEnabled(False)
        transcript_layout.addWidget(self.workspace_tabs)
        playback_row = QHBoxLayout()
        self.play_button = QPushButton("Play")
        self.play_button.setEnabled(False)
        self.play_button.clicked.connect(self.toggle_playback)
        self.stop_playback_button = QPushButton("Stop")
        self.stop_playback_button.setEnabled(False)
        self.stop_playback_button.clicked.connect(self.stop_playback)
        self.position_slider = QSlider(Qt.Orientation.Horizontal)
        self.position_slider.setEnabled(False)
        self.position_slider.sliderMoved.connect(self.media_player.setPosition)
        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setObjectName("muted")
        playback_row.addWidget(self.play_button)
        playback_row.addWidget(self.stop_playback_button)
        playback_row.addWidget(self.position_slider, 1)
        playback_row.addWidget(self.time_label)
        transcript_layout.addLayout(playback_row)
        self.set_media_actions_enabled(False)
        layout.addWidget(transcript_panel, 3)
        return page

    def settings_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 18, 0, 0)
        panel = QFrame()
        panel.setObjectName("panel")
        form = QFormLayout(panel)
        form.setContentsMargins(24, 24, 24, 24)
        self.service_combo = QComboBox()
        self.service_combo.addItems(["OpenAI", "Amazon", "AssemblyAI"])
        self.service_combo.setCurrentText(self.settings_store.value("transcription_service", "OpenAI"))
        self.service_combo.currentTextChanged.connect(self.on_service_changed)
        form.addRow("Transcription service", self.service_combo)
        form.addRow("Privacy", QLabel("Audio is uploaded to the selected provider"))
        self.api_key_input = QLineEdit()
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_input.setPlaceholderText("sk-...")
        self.api_key_input.setText(self.settings_store.value("openai_api_key", os.getenv("OPENAI_API_KEY", "")))
        save_key_button = QPushButton("Save API key")
        save_key_button.clicked.connect(self.save_api_key)
        key_row_widget = QWidget()
        key_row = QHBoxLayout(key_row_widget)
        key_row.setContentsMargins(0, 0, 0, 0)
        key_row.addWidget(self.api_key_input)
        key_row.addWidget(save_key_button)
        self.openai_row = key_row_widget
        form.addRow("OpenAI API key", key_row_widget)

        self.aws_region_input = QLineEdit(self.settings_store.value("aws_region", os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", ""))))
        self.aws_bucket_input = QLineEdit(self.settings_store.value("aws_transcribe_bucket", os.getenv("AWS_TRANSCRIBE_BUCKET", "")))
        self.aws_language_input = QLineEdit(self.settings_store.value("aws_transcribe_language", os.getenv("AWS_TRANSCRIBE_LANGUAGE_CODE", "en-US")))
        self.aws_language_options_input = QLineEdit(self.settings_store.value("aws_language_options", ""))
        self.aws_key_input = QLineEdit(self.settings_store.value("aws_access_key_id", os.getenv("AWS_ACCESS_KEY_ID", "")))
        self.aws_secret_input = QLineEdit(self.settings_store.value("aws_secret_access_key", os.getenv("AWS_SECRET_ACCESS_KEY", "")))
        self.aws_secret_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.aws_token_input = QLineEdit(self.settings_store.value("aws_session_token", os.getenv("AWS_SESSION_TOKEN", "")))
        self.aws_token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.aws_detect_checkbox = QCheckBox("Enable multi-language detection")
        self.aws_detect_checkbox.setStyleSheet("QCheckBox { color: #f7c873; }")
        detect_saved = self.settings_store.value("aws_detect_language", "false")
        self.aws_detect_checkbox.setChecked(str(detect_saved).lower() == "true")
        save_aws_button = QPushButton("Save Amazon config")
        save_aws_button.clicked.connect(self.save_amazon_config)
        aws_widget = QWidget()
        aws_row = QVBoxLayout(aws_widget)
        aws_row.setContentsMargins(0, 0, 0, 0)
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Region"))
        row1.addWidget(self.aws_region_input)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Bucket"))
        row2.addWidget(self.aws_bucket_input)
        row3 = QHBoxLayout()
        row3.addWidget(QLabel("Language"))
        row3.addWidget(self.aws_language_input)
        row3b = QHBoxLayout()
        row3b.addWidget(QLabel("Language options (comma-separated codes)"))
        row3b.addWidget(self.aws_language_options_input)
        row4 = QHBoxLayout()
        row4.addWidget(QLabel("Access Key"))
        row4.addWidget(self.aws_key_input)
        row5 = QHBoxLayout()
        row5.addWidget(QLabel("Secret Key"))
        row5.addWidget(self.aws_secret_input)
        row6 = QHBoxLayout()
        row6.addWidget(QLabel("Session Token"))
        row6.addWidget(self.aws_token_input)
        aws_row.addLayout(row1)
        aws_row.addLayout(row2)
        aws_row.addLayout(row3)
        aws_row.addLayout(row3b)
        aws_row.addWidget(self.aws_detect_checkbox)
        aws_row.addLayout(row4)
        aws_row.addLayout(row5)
        aws_row.addLayout(row6)
        aws_row.addWidget(save_aws_button, alignment=Qt.AlignmentFlag.AlignRight)
        self.aws_row = aws_widget
        form.addRow("Amazon Transcribe", aws_widget)

        self.aai_key_input = QLineEdit(self.settings_store.value("assemblyai_api_key", os.getenv("ASSEMBLYAI_API_KEY", "")))
        self.aai_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        save_aai_button = QPushButton("Save AssemblyAI API key")
        save_aai_button.clicked.connect(self.save_assemblyai_config)
        aai_widget = QWidget()
        aai_row = QHBoxLayout(aai_widget)
        aai_row.setContentsMargins(0, 0, 0, 0)
        aai_row.addWidget(self.aai_key_input)
        aai_row.addWidget(save_aai_button)
        self.aai_row = aai_widget
        form.addRow("AssemblyAI API key", aai_widget)
        self.media_directory_input = QLineEdit(str(self.media_root))
        browse_media_button = QPushButton("Browse")
        browse_media_button.clicked.connect(self.browse_media_directory)
        save_media_button = QPushButton("Save directory")
        save_media_button.clicked.connect(self.save_media_directory)
        media_row = QHBoxLayout()
        media_row.addWidget(self.media_directory_input)
        media_row.addWidget(browse_media_button)
        media_row.addWidget(save_media_button)
        form.addRow("MEDIA directory", media_row)
        layout.addWidget(panel)
        layout.addStretch()

        # capture labels for toggling
        self.openai_label = form.labelForField(self.openai_row)
        self.aws_label = form.labelForField(self.aws_row)
        self.aai_label = form.labelForField(self.aai_row)
        self.settings_form = form

        self.on_service_changed(self.service_combo.currentText())
        return page

    def save_transcription_service(self, value: str) -> None:
        self.settings_store.setValue("transcription_service", value)

    def on_service_changed(self, value: str) -> None:
        self.save_transcription_service(value)
        provider = value.lower()
        if hasattr(self, "openai_row"):
            vis = provider == "openai"
            self.openai_row.setVisible(vis)
            if getattr(self, "openai_label", None):
                self.openai_label.setVisible(vis)
        if hasattr(self, "aws_row"):
            vis = provider == "amazon"
            self.aws_row.setVisible(vis)
            if getattr(self, "aws_label", None):
                self.aws_label.setVisible(vis)
            if hasattr(self, "aws_detect_checkbox"):
                self.aws_detect_checkbox.setVisible(vis)
        if hasattr(self, "aai_row"):
            vis = provider == "assemblyai"
            self.aai_row.setVisible(vis)
            if getattr(self, "aai_label", None):
                self.aai_label.setVisible(vis)

    def save_amazon_config(self) -> None:
        region = self.aws_region_input.text().strip()
        bucket = self.aws_bucket_input.text().strip()
        language = self.aws_language_input.text().strip() or "en-US"
        language_options = [code.strip() for code in self.aws_language_options_input.text().split(",") if code.strip()]
        access_key = self.aws_key_input.text().strip()
        secret_key = self.aws_secret_input.text().strip()
        session_token = self.aws_token_input.text().strip()
        detect_language = self.aws_detect_checkbox.isChecked()
        self.settings_store.setValue("aws_region", region)
        self.settings_store.setValue("aws_transcribe_bucket", bucket)
        self.settings_store.setValue("aws_transcribe_language", language)
        self.settings_store.setValue("aws_language_options", ",".join(language_options))
        self.settings_store.setValue("aws_access_key_id", access_key)
        self.settings_store.setValue("aws_secret_access_key", secret_key)
        self.settings_store.setValue("aws_session_token", session_token)
        self.settings_store.setValue("aws_detect_language", "true" if detect_language else "false")
        if region:
            os.environ["AWS_REGION"] = region
            os.environ["AWS_DEFAULT_REGION"] = region
        if bucket:
            os.environ["AWS_TRANSCRIBE_BUCKET"] = bucket
        if language:
            os.environ["AWS_TRANSCRIBE_LANGUAGE_CODE"] = language
        if access_key:
            os.environ["AWS_ACCESS_KEY_ID"] = access_key
        if secret_key:
            os.environ["AWS_SECRET_ACCESS_KEY"] = secret_key
        if session_token:
            os.environ["AWS_SESSION_TOKEN"] = session_token
        QMessageBox.information(self, "Settings", "Amazon Transcribe configuration saved.")

    def save_assemblyai_config(self) -> None:
        key = self.aai_key_input.text().strip()
        self.settings_store.setValue("assemblyai_api_key", key)
        if key:
            os.environ["ASSEMBLYAI_API_KEY"] = key
        QMessageBox.information(self, "Settings", "AssemblyAI API key saved.")

    def _set_app_icon(self) -> None:
        from PySide6.QtGui import QIcon
        icon_path = Path(sys.executable).parent / "app_icon.ico"
        if not icon_path.exists():
            icon_path = Path(__file__).resolve().parent.parent / "app_icon.ico"
        if icon_path.exists():
            icon = QIcon(str(icon_path))
            self.setWindowIcon(icon)
            QApplication.instance().setWindowIcon(icon)

    def update_capability_status(self) -> None:
        ffmpeg = "available" if MediaService.ffmpeg_available() else "missing"
        self.status_bar.setText(f"OpenAI Whisper API  |  FFmpeg: {ffmpeg}  |  Media: {self.media_root}")

    def load_projects(self) -> None:
        self.projects = sorted(path.name for path in self.media_root.iterdir() if path.is_dir()) or ["Default"]
        for combo in (self.project_combo, self.workspace_project_combo):
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(self.projects)
            combo.setCurrentText(self.current_project)
            combo.blockSignals(False)
        self.refresh_media_list()

    def select_project(self, project: str) -> None:
        if not project:
            return
        self.current_project = safe_project_name(project)
        self.project_combo.blockSignals(True)
        self.workspace_project_combo.blockSignals(True)
        self.project_combo.setCurrentText(self.current_project)
        self.workspace_project_combo.setCurrentText(self.current_project)
        self.project_combo.blockSignals(False)
        self.workspace_project_combo.blockSignals(False)
        self.refresh_media_list()

    def create_project(self) -> None:
        name, accepted = QInputDialog.getText(self, "New project", "Project name:")
        project = safe_project_name(name) if accepted else ""
        if project:
            (self.media_root / project).mkdir(parents=True, exist_ok=True)
            self.current_project = project
            self.load_projects()

    def refresh_media_list(self) -> None:
        if not hasattr(self, "media_list"):
            return
        self.media_list.clear()
        project_dir = self.media_root / self.current_project
        project_dir.mkdir(parents=True, exist_ok=True)
        query = self.search_input.text().strip().lower() if hasattr(self, "search_input") else ""
        for path in sorted(project_dir.iterdir()):
            if path.is_file() and MediaService.is_supported(path):
                comment = str(load_media_metadata(path).get("comments", ""))
                if not query or query in path.name.lower() or query in comment.lower():
                    self.media_list.addItem(path.name)

    def save_api_key(self) -> None:
        key = self.api_key_input.text().strip()
        if key:
            os.environ["OPENAI_API_KEY"] = key
            self.settings_store.setValue("openai_api_key", key)
            self.status_bar.setText("OpenAI API key loaded for this session.")
            QMessageBox.information(self, "Settings", "OpenAI API key saved.")

    def browse_media_directory(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, "Select MEDIA directory", str(self.media_root))
        if selected:
            self.media_directory_input.setText(selected)

    def save_media_directory(self) -> None:
        configured = self.media_directory_input.text().strip()
        new_root = Path(configured) if configured else Path.cwd() / "MEDIA"
        try:
            old_root = self.media_root
            move_media_structure(old_root, new_root)
            new_root.mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError) as error:
            self.show_error(f"Unable to move MEDIA structure: {error}")
            return
        self.media_root = new_root
        self.settings_store.setValue("media_directory", str(new_root) if configured else "")
        self.load_projects()
        self.update_capability_status()
        self.status_bar.setText(f"MEDIA directory set to {new_root}")
        QMessageBox.information(self, "Settings", "Media directory saved.")

    def media_selected(self, row: int) -> None:
        if row < 0:
            self.media_player.stop()
            self.media_path = None
            self.segments.clear()
            self.transcript.clear()
            self.summary.clear()
            self.comment.clear()
            self.comment_dates.setText("Created: none  |  Updated: none")
            self.set_media_actions_enabled(False)
            self.play_button.setEnabled(False)
            self.stop_playback_button.setEnabled(False)
            self.position_slider.setEnabled(False)
            self.position_slider.setValue(0)
            self.time_label.setText("00:00 / 00:00")
            # Disable delete when nothing is selected
            try:
                self.delete_button.setEnabled(False)
            except Exception:
                pass
            return
        path = self.media_root / self.current_project / self.media_list.item(row).text()
        self.media_path = path
        self.media_player.stop()
        self.media_player.setSource(QUrl.fromLocalFile(str(path)))
        self.set_media_actions_enabled(True)
        self.play_button.setText("Play")
        self.play_button.setEnabled(True)
        self.stop_playback_button.setEnabled(True)
        self.position_slider.setEnabled(True)
        self.position_slider.setValue(0)
        self.time_label.setText("00:00 / 00:00")
        self.load_saved_transcript(path)
        # Enable delete when a recording is selected
        try:
            self.delete_button.setEnabled(True)
        except Exception:
            pass

    def set_media_actions_enabled(self, enabled: bool) -> None:
        self.workspace_tabs.setEnabled(enabled)
        self.transcribe_button.setEnabled(enabled and not bool(self.segments))
        self.mom_button.setEnabled(enabled and bool(self.segments) and not bool(self.summary.toPlainText().strip()))
        self.export_text_button.setEnabled(enabled)
        self.export_srt_button.setEnabled(enabled)
        self.export_docx_button.setEnabled(enabled)
        self.play_button.setEnabled(enabled)
        self.stop_playback_button.setEnabled(enabled)
        self.position_slider.setEnabled(enabled)

    def toggle_playback(self) -> None:
        if self.media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.media_player.pause()
            self.play_button.setText("Play")
        elif self.media_path:
            self.media_player.play()
            self.play_button.setText("Pause")

    def stop_playback(self) -> None:
        self.media_player.stop()
        self.play_button.setText("Play")

    def playback_position_changed(self, position: int) -> None:
        self.position_slider.setValue(position)
        self.update_playback_time(position, self.media_player.duration())

    def playback_duration_changed(self, duration: int) -> None:
        self.position_slider.setRange(0, max(0, duration))
        self.update_playback_time(self.media_player.position(), duration)

    def update_playback_time(self, position: int, duration: int) -> None:
        def display(milliseconds: int) -> str:
            seconds = max(0, milliseconds // 1000)
            return f"{seconds // 60:02d}:{seconds % 60:02d}"

        self.time_label.setText(f"{display(position)} / {display(duration)}")

    def playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        if state != QMediaPlayer.PlaybackState.PlayingState:
            self.play_button.setText("Play")

    def playback_error(self, _error: QMediaPlayer.Error, message: str) -> None:
        self.play_button.setText("Play")
        if message:
            self.show_error(f"Unable to play recording: {message}")

    def load_saved_transcript(self, path: Path) -> None:
        metadata = load_media_metadata(path)
        comment = str(metadata.get("comments", "")).strip()
        self.comment.setPlainText(comment)
        self.comment_dates.setText(
            f"Created: {metadata.get('created_at', 'none')}  |  Updated: {metadata.get('updated_at', 'none')}"
        )
        raw_segments = metadata.get("segments", [])
        self.segments = [TranscriptSegment(float(item["start"]), float(item["end"]), item["text"]) for item in raw_segments]
        self.transcript.setPlainText("\n".join(f"[{item.timestamp}]  {item.text}" for item in self.segments))
        self.transcribe_button.setEnabled(not bool(self.segments))
        self.set_media_actions_enabled(True)
        self.summary.setPlainText(str(metadata.get("mom", "")))
        self.mom_button.setEnabled(bool(self.segments) and not bool(str(metadata.get("mom", "")).strip()))

    def start_device_discovery(self) -> None:
        self.device_worker = DeviceDiscoveryThread()
        self.device_worker.devices_ready.connect(self.populate_input_devices)
        self.device_worker.start()

    def populate_input_devices(self, devices: object) -> None:
        names = [str(device) for device in devices]
        if names:
            self.device_combo.clear()
            self.device_combo.addItems(names)

    def start_recording(self) -> None:
        if not self.current_project:
            self.show_error("Select or create a project before recording.")
            return
        try:
            selected_device = self.device_combo.currentText()
            input_device = None if selected_device == "Default microphone" else selected_device
            self.recording.start(self.source_combo.currentText(), input_device)
        except Exception as error:
            self.recording.abort()
            self.reset_recording_controls()
            self.show_error(str(error))
            return
        self.started_at = time.monotonic()
        self.timer.start(1000)
        self.start_button.setEnabled(False)
        self.pause_button.setEnabled(True)
        self.stop_button.setEnabled(True)
        self.status_pill.setText("RECORDING")
        self.recording_label.setText(f"Capturing: {self.source_combo.currentText()}")

    def toggle_pause(self) -> None:
        if self.pause_button.text() == "Pause":
            self.recording.pause()
            self.pause_button.setText("Resume")
            self.status_pill.setText("PAUSED")
            self.recording_label.setText("Recording paused")
        else:
            self.recording.resume()
            self.pause_button.setText("Pause")
            self.status_pill.setText("RECORDING")
            self.recording_label.setText(f"Capturing: {self.source_combo.currentText()}")

    def stop_recording(self) -> None:
        descriptor, temporary_name = tempfile.mkstemp(prefix="transcription-studio-", suffix=".mp3")
        os.close(descriptor)
        temporary_path = Path(temporary_name)
        try:
            self.recording.stop(temporary_path)
        except RuntimeError as error:
            temporary_path.unlink(missing_ok=True)
            self.reset_recording_controls()
            self.show_error(str(error))
            return
        self.timer.stop()
        self.reset_recording_controls()
        self.status_pill.setText("READY")
        filename = f"Recording-{datetime.now():%Y_%m_%d-%H_%M_%S}.mp3"
        self.recording_path = self.media_root / self.current_project / filename
        self.recording_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(temporary_path, self.recording_path)
        self.media_path = self.recording_path
        comments, _accepted = QInputDialog.getMultiLineText(self, "Recording comments", "Comments:")
        save_media_metadata(self.recording_path, self.current_project, comments)
        self.recording_label.setText(f"Saved: {self.recording_path.name}")
        self.refresh_media_list()
        temporary_path.unlink(missing_ok=True)

    def reset_recording_controls(self) -> None:
        self.timer.stop()
        self.start_button.setEnabled(True)
        self.pause_button.setEnabled(False)
        self.pause_button.setText("Pause")
        self.stop_button.setEnabled(False)

    def update_elapsed(self) -> None:
        elapsed = int(time.monotonic() - self.started_at)
        hours, remainder = divmod(elapsed, 3600)
        minutes, seconds = divmod(remainder, 60)
        self.elapsed_label.setText(f"{hours:02d}:{minutes:02d}:{seconds:02d}")
        self.level_meter.setValue(int(self.recording.level * 100))

    def import_media(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import audio or video", "", "Media files (*.wav *.mp3 *.flac *.m4a *.aac *.ogg *.mp4 *.avi *.mov *.mkv *.webm)")
        if path:
            candidate = Path(path)
            if MediaService.is_supported(candidate):
                target = self.media_root / self.current_project / candidate.name
                if candidate.suffix.lower() in MediaService.video_extensions:
                    target = target.with_suffix(".mp3")
                self.progress.show()
                self.status_pill.setText("IMPORTING")
                self.import_button.setEnabled(False)
                self.import_worker = MediaImportThread(candidate, target)
                self.import_worker.status_changed.connect(self.transcription_status_changed)
                self.import_worker.completed.connect(self.media_import_finished)
                self.import_worker.failed.connect(self.media_import_failed)
                self.import_worker.start()

    def media_import_finished(self, target: object) -> None:
        imported_path = Path(target)
        comments, accepted = QInputDialog.getMultiLineText(self, "Media comment", "Comment:")
        if not accepted:
            comments = ""
        save_media_metadata(imported_path, self.current_project, comments)
        self.media_path = imported_path
        self.refresh_media_list()
        matches = self.media_list.findItems(imported_path.name, Qt.MatchFlag.MatchExactly)
        if matches:
            self.media_list.setCurrentRow(self.media_list.row(matches[0]))
        self.progress.hide()
        self.import_button.setEnabled(True)
        self.status_pill.setText("READY")
        self.status_bar.setText("Media imported as MP3.")

    def media_import_failed(self, message: str) -> None:
        self.progress.hide()
        self.import_button.setEnabled(True)
        self.status_pill.setText("READY")
        self.show_error(message)

    def transcribe_selected(self) -> None:
        selected = self.media_list.currentItem()
        if selected:
            self.media_path = self.media_root / self.current_project / selected.text()
        if not self.media_path:
            self.show_error("Import or record media before transcribing.")
            return
        self.segments.clear()
        self.transcript.clear()
        self.transcribe_button.setEnabled(False)
        self.mom_button.setEnabled(False)
        self.progress.show()
        self.status_pill.setText("PROCESSING")
        target_language = None
        provider = str(self.settings_store.value("transcription_service", "OpenAI"))
        self.worker = TranscriptionThread(self.media_path, "whisper-1", target_language, provider, self.collect_provider_keys(provider))
        self.worker.segment_ready.connect(self.append_segment)
        self.worker.status_changed.connect(self.transcription_status_changed)
        self.worker.completed.connect(self.transcription_finished)
        self.worker.failed.connect(self.transcription_failed)
        self.worker.start()

    def collect_provider_keys(self, provider: str) -> dict[str, str]:
        provider = provider.lower()
        if provider == "openai":
            return {
                "openai_api_key": str(self.settings_store.value("openai_api_key", "") or "").strip(),
            }
        if provider == "amazon":
            return {
                "aws_region": str(self.settings_store.value("aws_region", "") or "").strip(),
                "aws_bucket": str(self.settings_store.value("aws_transcribe_bucket", "") or "").strip(),
                "aws_language": str(self.settings_store.value("aws_transcribe_language", "") or "").strip(),
                "aws_access_key": str(self.settings_store.value("aws_access_key_id", "") or "").strip(),
                "aws_secret_key": str(self.settings_store.value("aws_secret_access_key", "") or "").strip(),
                "aws_detect_language": str(self.settings_store.value("aws_detect_language", "false") or "").strip(),
                "aws_language_options": str(self.settings_store.value("aws_language_options", "") or "").strip(),
            }
        if provider == "assemblyai":
            return {
                "assemblyai_api_key": str(self.settings_store.value("assemblyai_api_key", "") or "").strip(),
            }
        return {}

    def append_segment(self, segment: TranscriptSegment) -> None:
        self.segments.append(segment)
        self.transcript.append(f"[{segment.timestamp}]  {segment.text}")

    def generate_summary(self) -> None:
        if not self.segments or not self.media_path:
            self.show_error("Transcribe media before generating a MoM.")
            return
        self.mom_button.setEnabled(False)
        self.progress.show()
        self.status_pill.setText("PREPARING MOM")
        self.status_bar.setText("Preparing Minutes of Meeting with OpenAI...")
        self.mom_worker = MomThread(list(self.segments))
        self.mom_worker.completed.connect(self.mom_finished)
        self.mom_worker.failed.connect(self.mom_failed)
        self.mom_worker.start()

    def mom_finished(self, content: str) -> None:
        self.summary.setPlainText(content)
        metadata = load_media_metadata(self.media_path)
        save_media_metadata(
            self.media_path,
            self.current_project,
            str(metadata.get("comments", "")),
            self.segments,
            content,
        )
        self.workspace_tabs.setCurrentWidget(self.summary)
        self.progress.hide()
        self.mom_button.setEnabled(False)
        self.status_pill.setText("READY")
        self.status_bar.setText("Minutes of Meeting generated with OpenAI.")

    def mom_failed(self, message: str) -> None:
        self.progress.hide()
        self.mom_button.setEnabled(bool(self.segments))
        self.status_pill.setText("READY")
        self.show_error(message)

    def save_comment(self) -> None:
        if not self.media_path:
            self.show_error("Select a recording before saving a comment.")
            return
        metadata = load_media_metadata(self.media_path)
        save_media_metadata(
            self.media_path,
            self.current_project,
            self.comment.toPlainText().strip(),
            [TranscriptSegment(float(item["start"]), float(item["end"]), item["text"]) for item in metadata.get("segments", [])],
        )
        self.refresh_media_list()
        self.status_bar.setText("Comment saved.")

    def delete_selected_media(self) -> None:
        selected = self.media_list.currentItem()
        if not selected:
            self.show_error("Select a recording before attempting to delete.")
            return
        name = selected.text()
        reply = QMessageBox.question(
            self,
            "Confirm delete",
            f"Delete recording '{name}' and all associated data (comments, transcript, MoM)?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        path = self.media_root / self.current_project / name
        try:
            # If the media player currently has this file loaded, stop it and clear the source so
            # the filesystem handle is released on Windows.
            try:
                if hasattr(self, "media_path") and self.media_path is not None and self.media_path.resolve() == path.resolve():
                    self.media_player.stop()
                    # clear the media source
                    self.media_player.setSource(QUrl())
                    self.media_path = None
            except Exception:
                # Best-effort path compare; ignore any resolution errors.
                pass

            if path.exists():
                path.unlink()
            metadata_file = path.with_suffix(path.suffix + ".json")
            if metadata_file.exists():
                metadata_file.unlink()
        except OSError as error:
            self.show_error(f"Unable to delete recording: {error}")
            return
        # Refresh list and select the first item by default
        self.refresh_media_list()
        if self.media_list.count() > 0:
            self.media_list.setCurrentRow(0)
        else:
            # Clear the right-hand panel
            try:
                self.media_player.stop()
                self.media_player.setSource(QUrl())
            except Exception:
                pass
            self.media_path = None
            self.segments.clear()
            self.transcript.clear()
            self.summary.clear()
            self.comment.clear()
            self.comment_dates.setText("Created: none  |  Updated: none")
            self.set_media_actions_enabled(False)
        QMessageBox.information(self, "AI Transcription Studio", "Recording deleted.")

    def transcription_status_changed(self, message: str) -> None:
        self.status_bar.setText(f"{message}  |  Audio is processed by OpenAI")

    def transcription_finished(self, _segments: object) -> None:
        self.progress.hide()
        self.status_pill.setText("READY")
        self.transcribe_button.setEnabled(True)

        new_segments = list(_segments or [])
        if new_segments:
            self.segments = new_segments
            self.transcript.clear()
            for segment in self.segments:
                self.transcript.append(f"[{segment.timestamp}]  {segment.text}")
            self.workspace_tabs.setCurrentWidget(self.transcript)
            self.transcript.verticalScrollBar().setValue(self.transcript.verticalScrollBar().maximum())
            self.mom_button.setEnabled(True)
            self.status_bar.setText("Transcription complete")
        else:
            self.status_bar.setText("Transcription finished but returned no segments")
        self.mom_button.setEnabled(bool(self.segments))
        self.status_bar.setText("Transcription complete. Audio was processed by OpenAI Whisper API.")
        save_media_metadata(
            self.media_path,
            self.current_project,
            load_media_metadata(self.media_path).get("comments", ""),
            self.segments,
            "",
        )

    def transcription_failed(self, message: str) -> None:
        self.progress.hide()
        self.status_pill.setText("READY")
        self.transcribe_button.setEnabled(True)
        self.show_error(message)

    def export_transcript(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export transcript", "transcript.txt", "Text file (*.txt)")
        if path:
            write_text(self.segments, Path(path))

    def export_subtitles(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export subtitles", "captions.srt", "SubRip subtitles (*.srt)")
        if path:
            write_srt(self.segments, Path(path))

    def export_docx(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export document", "transcript.docx", "Word document (*.docx)")
        if path:
            try:
                write_docx(self.segments, Path(path))
            except RuntimeError as error:
                self.show_error(str(error))

    def show_error(self, message: str) -> None:
        QMessageBox.warning(self, "AI Transcription Studio", message)

    def apply_style(self) -> None:
        self.setStyleSheet("""
            QWidget#root { background: #101820; color: #e8eef2; }
            QLabel { color: #e8eef2; }
            QLabel#title { color: #f7c873; font-size: 26px; font-weight: 700; }
            QLabel#subtitle, QLabel#muted { color: #b4c4cc; }
            QLabel#statusPill { background: #204c4b; color: #9fe2c8; padding: 7px 13px; border-radius: 4px; font-weight: 700; }
            QLabel#statusBar { color: #8fa3ad; padding-top: 6px; }
            QLabel#copyright { color: #8fa3ad; padding-top: 6px; }
            QMessageBox { background: #182832; }
            QMessageBox QLabel { color: #f7c873; }
            QMessageBox QPushButton { background: #f7c873; color: #162027; padding: 8px 14px; border-radius: 4px; min-width: 72px; font-weight: 700; }
            QMessageBox QPushButton:hover { background: #ffde9a; }
            QTabWidget::pane { border: 0; }
            QTabBar::tab { color: #8fa3ad; padding: 10px 18px; border-bottom: 2px solid transparent; }
            QTabBar::tab:selected { color: #f7c873; border-bottom-color: #f7c873; }
            QFrame#panel, QFrame#summaryPanel { background: #182832; border: 1px solid #2b414b; border-radius: 6px; }
            QFrame#summaryPanel { background: #1c3432; border-color: #315754; }
            QPushButton { background: #f7c873; color: #162027; border: 0; border-radius: 4px; padding: 10px 14px; font-weight: 700; }
            QPushButton:disabled { background: #34434a; color: #81919a; }
            QComboBox, QTextEdit, QListWidget { background: #0e171d; border: 1px solid #2b414b; border-radius: 4px; padding: 8px; color: #e8eef2; }
            QListWidget::item { padding: 8px; border-radius: 3px; }
            QListWidget::item:selected { background: #28504f; color: #f7c873; border-left: 3px solid #f7c873; }
            QListWidget::item:hover { background: #1c3432; }
            QComboBox QAbstractItemView { background: #16242c; border: 1px solid #3b5661; color: #e8eef2; selection-background-color: #b98e3f; selection-color: #101820; outline: 0; }
            QComboBox QAbstractItemView::item { padding: 7px 10px; min-height: 24px; }
            QComboBox QAbstractItemView::item:hover { background: #28504f; color: #f7c873; }
            QTextEdit { font-size: 15px; line-height: 1.4; }
            QLabel#elapsed { color: #f7c873; font-size: 42px; font-weight: 700; }
            QProgressBar { min-width: 100px; max-width: 100px; }
            QSlider::groove:horizontal { height: 5px; background: #34434a; border-radius: 2px; }
            QSlider::sub-page:horizontal { background: #7041d9; border-radius: 2px; }
            QSlider::handle:horizontal { width: 15px; margin: -5px 0; background: #7041d9; border-radius: 8px; }
        """)


def run() -> int:
    if QApplication is None:
        print("PySide6 is not installed. Run: python -m pip install -e .")
        return 1
    single_instance = QSharedMemory("AITranscriptionStudioSingleton")
    if not single_instance.create(1):
        # Shared memory exists; try to detach stale segment from crashed instance
        if single_instance.attach():
            single_instance.detach()
        if not single_instance.create(1):
            print("AI Transcription Studio is already running.")
            return 0
    app = QApplication(sys.argv)
    app.setApplicationName("AI Transcription Studio")
    app.setFont(QFont("Segoe UI", 10))
    window = MainWindow()
    app.main_window = window
    window.setWindowFlag(Qt.WindowType.Window, True)
    window.setWindowState(Qt.WindowState.WindowActive)
    window.showNormal()
    window.show()
    window.raise_()
    window.activateWindow()
    return app.exec()
