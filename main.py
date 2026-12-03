from io import BytesIO
import os
from pathlib import Path
import queue
import re
import sys
import threading
from urllib.request import Request, urlopen

from PIL import Image
from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QIcon, QImage, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from download_util import (
    DownloadCancelledError,
    build_base_ydl_opts,
    check_cancelled,
    cleanup_partial_downloads,
    emit_log,
    make_progress_hook,
    prepare_output_dir,
    run_yt_dlp,
    snapshot_directory_files,
)
from downloader import MediaDownloader, QualityLevel
from locale_manager import LocaleManager

try:
    from build_meta import BUILD_TIMESTAMP
except ImportError:
    BUILD_TIMESTAMP = "dev"


def resolve_base_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


BASE_DIR = resolve_base_dir()
BIN_DIR = BASE_DIR / "bin"
ASSETS_DIR = BASE_DIR / "assets"
DEFAULT_ICON_PATH = ASSETS_DIR / "app_icon.ico"
DEFAULT_OUTPUT_DIR = str(Path.home() / "Downloads" / "YT_Archive")
FFMPEG_LOCATION: str | None = str(BIN_DIR) if BIN_DIR.exists() else None

LABEL_WIDTH = 84
ACTION_BTN_WIDTH = 92
LANG_COMBO_WIDTH = 112
ACTION_BTN_HEIGHT = 28
THUMB_SIZE = (160, 90)

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    dwmapi = ctypes.windll.dwmapi

    WM_NCCALCSIZE = 0x0083
    WM_NCHITTEST = 0x0084

    HTCLIENT = 1
    HTCAPTION = 2
    HTLEFT = 10
    HTRIGHT = 11
    HTTOP = 12
    HTTOPLEFT = 13
    HTTOPRIGHT = 14
    HTBOTTOM = 15
    HTBOTTOMLEFT = 16
    HTBOTTOMRIGHT = 17

    class MARGINS(ctypes.Structure):
        _fields_ = [
            ("cxLeftWidth", ctypes.c_int),
            ("cxRightWidth", ctypes.c_int),
            ("cyTopHeight", ctypes.c_int),
            ("cyBottomHeight", ctypes.c_int),
        ]


class DynamicTooltipFilter(QObject):
    """위젯에 마우스를 올렸을 때 LocaleManager 툴팁을 띄우는 가벼운 팝업 필터."""

    def __init__(self, widget: QWidget, text_provider) -> None:
        super().__init__(widget)
        self.widget = widget
        self.text_provider = text_provider
        self._popup: QLabel | None = None
        self.widget.installEventFilter(self)

    def hide_popup(self) -> None:
        if self._popup is not None:
            self._popup.hide()
            self._popup.deleteLater()
            self._popup = None

    def _show_popup(self, global_pos: QPoint) -> None:
        self.hide_popup()
        text = self.text_provider() if callable(self.text_provider) else str(self.text_provider)
        if not text:
            return

        label = QLabel(text)
        label.setWindowFlags(
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        label.setStyleSheet(
            """
            QLabel {
                background-color: #2B2B2B;
                color: #F3F4F6;
                border: 1px solid #4B5563;
                padding: 5px 8px;
                font-family: "Malgun Gothic";
                font-size: 12px;
            }
            """
        )
        label.adjustSize()
        label.move(global_pos + QPoint(12, 20))
        label.show()
        self._popup = label

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.widget:
            etype = event.type()
            if etype == QEvent.Type.Enter:
                self._show_popup(self.widget.mapToGlobal(self.widget.rect().bottomLeft()))
            elif etype in (
                QEvent.Type.Leave,
                QEvent.Type.MouseButtonPress,
                QEvent.Type.Hide,
            ):
                self.hide_popup()
        return super().eventFilter(watched, event)


class UrlLineEdit(QLineEdit):
    """Ctrl+V 및 붙여넣기 동작 시 콜백을 호출하는 입력창."""

    paste_triggered = Signal()

    def keyPressEvent(self, event) -> None:
        is_paste = event.matches(QKeySequence.StandardKey.Paste) or (
            bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            and event.key() == Qt.Key.Key_V
        )
        super().keyPressEvent(event)
        if is_paste:
            self.paste_triggered.emit()


class CustomTitleBar(QFrame):
    def __init__(self, parent: "DownloaderUI") -> None:
        super().__init__(parent)
        self._window = parent
        self.setFixedHeight(36)
        self.setObjectName("CustomTitleBar")
        self.setStyleSheet(
            """
            QFrame#CustomTitleBar {
                background-color: #20232A;
                border-bottom: 1px solid #323741;
            }
            QLabel#TitleText {
                color: #F3F4F6;
                font-family: "Malgun Gothic";
                font-size: 12px;
                font-weight: 600;
            }
            QComboBox#LangCombo {
                background-color: #2B303B;
                color: #F3F4F6;
                border: 1px solid #434A57;
                border-radius: 5px;
                padding: 2px 8px;
                min-width: 104px;
                font-family: "Malgun Gothic";
                font-size: 12px;
            }
            QComboBox#LangCombo:hover {
                border-color: #6B778D;
            }
            QComboBox#LangCombo::drop-down {
                border: none;
                width: 18px;
            }
            QComboBox#LangCombo QAbstractItemView {
                background-color: #252932;
                color: #F3F4F6;
                border: 1px solid #434A57;
                selection-background-color: #3B82F6;
            }
            QPushButton.WinBtn {
                background-color: transparent;
                color: #E5E7EB;
                border: none;
                border-radius: 4px;
                font-family: "Malgun Gothic";
                font-size: 13px;
                min-width: 34px;
                max-width: 34px;
                min-height: 26px;
                max-height: 26px;
            }
            QPushButton.WinBtn:hover {
                background-color: #353B48;
            }
            QPushButton#CloseBtn:hover {
                background-color: #C42B1C;
                color: #FFFFFF;
            }
            """
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 8, 0)
        layout.setSpacing(6)

        self.icon_label = QLabel(self)
        if DEFAULT_ICON_PATH.exists():
            pm = QPixmap(str(DEFAULT_ICON_PATH)).scaled(
                18,
                18,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.icon_label.setPixmap(pm)
        self.icon_label.setFixedSize(20, 20)
        layout.addWidget(self.icon_label)

        self.title_label = QLabel("YT_Archiver", self)
        self.title_label.setObjectName("TitleText")
        layout.addWidget(self.title_label)

        layout.addStretch(1)

        self.lang_combo = QComboBox(self)
        self.lang_combo.setObjectName("LangCombo")
        self.lang_combo.setFixedWidth(LANG_COMBO_WIDTH)
        self.lang_combo.setFixedHeight(26)
        layout.addWidget(self.lang_combo)

        self.min_btn = QPushButton("−", self)
        self.min_btn.setProperty("class", "WinBtn")
        self.min_btn.clicked.connect(self._window.showMinimized)
        layout.addWidget(self.min_btn)

        self.max_btn = QPushButton("□", self)
        self.max_btn.setProperty("class", "WinBtn")
        self.max_btn.clicked.connect(self._window.toggle_maximize)
        layout.addWidget(self.max_btn)

        self.close_btn = QPushButton("×", self)
        self.close_btn.setObjectName("CloseBtn")
        self.close_btn.setProperty("class", "WinBtn")
        self.close_btn.clicked.connect(self._window.close)
        layout.addWidget(self.close_btn)

    def is_drag_region(self, global_pos: QPoint) -> bool:
        local_pos = self.mapFromGlobal(global_pos)
        if not self.rect().contains(local_pos):
            return False
        child = self.childAt(local_pos)
        if child is None or child in (self, self.icon_label, self.title_label):
            return True
        return False

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.is_drag_region(
            event.globalPosition().toPoint()
        ):
            self._window.toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class DownloaderUI(QMainWindow):
    def __init__(self, downloader: MediaDownloader, locale: LocaleManager) -> None:
        super().__init__()
        self.downloader = downloader
        self.locale = locale

        self.resize(820, 535)
        self.setMinimumSize(700, 460)

        if DEFAULT_ICON_PATH.exists():
            self.setWindowIcon(QIcon(str(DEFAULT_ICON_PATH)))

        self._dwm_installed = False
        self._format_value = "mp3"
        self._quality_value = QualityLevel.HIGH.value
        self.last_completed_dir: Path | None = None
        self.ui_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.is_downloading = False
        self._exiting = False
        self._prompting_exit = False
        self._cancel_event = threading.Event()
        self._worker_thread: threading.Thread | None = None
        self._active_output_dir: Path | None = None
        self._session_before_files: set[Path] = set()
        self._completed_files: set[Path] = set()
        self._tooltip_filters: list[DynamicTooltipFilter] = []

        self._preview_seq = 0
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._start_preview_from_entry)

        self._cached_info: dict | None = None
        self._cached_url: str = ""
        self._lang_display_to_code: dict[str, str] = {}
        self._lang_code_to_display: dict[str, str] = {}
        self._updating_lang_combo = False

        self._build_layout()
        self._apply_locale()

        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._poll_ui_queue)
        self._poll_timer.start(50)

    def _locale_text(self, key: str, fallback: str, **kwargs) -> str:
        resolved = self.locale.t(key, **kwargs)
        if resolved == key:
            return fallback.format(**kwargs) if kwargs else fallback
        return resolved

    def showEvent(self, event: QEvent) -> None:
        super().showEvent(event)
        if sys.platform == "win32" and not self._exiting:
            QTimer.singleShot(0, self._enable_native_frameless)
            QTimer.singleShot(30, self._refresh_nonclient_frame)

    def _attach_tooltip(self, widget: QWidget, key: str) -> None:
        flt = DynamicTooltipFilter(
            widget,
            lambda k=key: self.locale.get_tooltip_text(k, fmt=self._format_value),
        )
        self._tooltip_filters.append(flt)

    def toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "title_bar"):
            self.title_bar.max_btn.setText("❐" if self.isMaximized() else "□")

    def _refresh_nonclient_frame(self) -> None:
        if sys.platform != "win32" or not self._dwm_installed or self._exiting:
            return
        try:
            hwnd = int(self.winId())
            swp_framechanged = 0x0020
            swp_nomove = 0x0002
            swp_nosize = 0x0001
            swp_nozorder = 0x0004
            user32.SetWindowPos(
                hwnd,
                0,
                0,
                0,
                0,
                0,
                swp_framechanged | swp_nomove | swp_nosize | swp_nozorder,
            )
        except Exception:
            pass

    def _enable_native_frameless(self) -> None:
        if sys.platform != "win32" or self._exiting:
            return
        try:
            hwnd = int(self.winId())
            gwl_style = -16
            ws_thickframe = 0x00040000
            ws_caption = 0x00C00000
            ws_minimizebox = 0x00020000
            ws_maximizebox = 0x00010000
            ws_sysmenu = 0x00080000

            style = user32.GetWindowLongW(hwnd, gwl_style)
            new_style = (
                style
                | ws_thickframe
                | ws_caption
                | ws_minimizebox
                | ws_maximizebox
                | ws_sysmenu
            )
            user32.SetWindowLongW(hwnd, gwl_style, new_style)

            margins = MARGINS(1, 1, 1, 1)
            dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))

            self._dwm_installed = True
            self._refresh_nonclient_frame()
        except Exception:
            self._dwm_installed = False

    def nativeEvent(self, eventType, message):
        if (
            sys.platform == "win32"
            and self._dwm_installed
            and not self._exiting
            and eventType == b"windows_generic_MSG"
        ):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_NCCALCSIZE and msg.wParam:
                return True, 0

            if msg.message == WM_NCHITTEST:
                x = ctypes.c_short(msg.lParam & 0xFFFF).value
                y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value

                border_x = 6
                border_y = 6

                if not self.isMaximized():
                    rect = self.frameGeometry()
                    left = rect.left()
                    right = rect.right()
                    top = rect.top()
                    bottom = rect.bottom()

                    on_left = left <= x < left + border_x
                    on_right = right - border_x <= x <= right
                    on_top = top <= y < top + border_y
                    on_bottom = bottom - border_y <= y <= bottom

                    if on_top and on_left:
                        return True, HTTOPLEFT
                    if on_top and on_right:
                        return True, HTTOPRIGHT
                    if on_bottom and on_left:
                        return True, HTBOTTOMLEFT
                    if on_bottom and on_right:
                        return True, HTBOTTOMRIGHT
                    if on_left:
                        return True, HTLEFT
                    if on_right:
                        return True, HTRIGHT
                    if on_top:
                        return True, HTTOP
                    if on_bottom:
                        return True, HTBOTTOM

                if self.title_bar.is_drag_region(QPoint(x, y)):
                    return True, HTCAPTION

                return True, HTCLIENT

        return super().nativeEvent(eventType, message)

    def _confirm_exit_during_download(self) -> bool:
        title = self._locale_text(
            "dialogs.confirm_exit_title",
            "다운로드 종료 확인",
        )
        message = self._locale_text(
            "dialogs.confirm_exit_message",
            "현재 다운로드가 진행 중입니다.\n중단하고 임시 파일을 정리한 뒤 종료하시겠습니까?",
        )
        reply = QMessageBox.question(
            self,
            title,
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._exiting:
            event.accept()
            return

        if self._prompting_exit:
            event.ignore()
            return

        if self.is_downloading:
            self._prompting_exit = True
            try:
                confirmed = self._confirm_exit_during_download()
            finally:
                self._prompting_exit = False

            if not confirmed:
                event.ignore()
                return

        self._finalize_exit(event)

    def _finalize_exit(self, event: QCloseEvent) -> None:
        self._exiting = True
        self._cancel_event.set()
        self._preview_seq += 1

        self._poll_timer.stop()
        self._preview_timer.stop()
        for flt in self._tooltip_filters:
            flt.hide_popup()

        self.setEnabled(False)
        self.hide()

        worker = self._worker_thread
        if worker is not None and worker.is_alive():
            worker.join(timeout=4.0)

        if self._active_output_dir is not None:
            cleanup_partial_downloads(
                output_dir=self._active_output_dir,
                before_files=self._session_before_files,
                completed_paths=self._completed_files,
            )

        event.accept()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _refresh_language_options(self) -> None:
        display_values: list[str] = []
        self._lang_display_to_code.clear()
        self._lang_code_to_display.clear()

        for entry in self.locale.available_languages:
            if not entry.enabled:
                continue
            label = entry.native_name or entry.name or entry.code
            if label in self._lang_display_to_code:
                label = f"{label} ({entry.code})"
            display_values.append(label)
            self._lang_display_to_code[label] = entry.code
            self._lang_code_to_display[entry.code] = label

        if not display_values:
            code = self.locale.current_language_code or "ko"
            display_values = [code]
            self._lang_display_to_code[code] = code
            self._lang_code_to_display[code] = code

        self._updating_lang_combo = True
        try:
            self.title_bar.lang_combo.clear()
            self.title_bar.lang_combo.addItems(display_values)
            current_display = self._lang_code_to_display.get(
                self.locale.current_language_code, display_values[0]
            )
            idx = self.title_bar.lang_combo.findText(current_display)
            if idx >= 0:
                self.title_bar.lang_combo.setCurrentIndex(idx)
        finally:
            self._updating_lang_combo = False

    def _on_language_selected(self, selected_display: str) -> None:
        if self._updating_lang_combo:
            return
        target_code = self._lang_display_to_code.get(selected_display)
        if not target_code or target_code == self.locale.current_language_code:
            return
        self.locale.reload(language_code=target_code)
        self._apply_locale()

    def _apply_locale(self) -> None:
        title_str = self.locale.t("window.title_template", timestamp=BUILD_TIMESTAMP)
        self.setWindowTitle(title_str)
        self.title_bar.title_label.setText(title_str)

        self.url_label.setText(self.locale.t("labels.url"))
        self.url_entry.setPlaceholderText(self.locale.t("placeholders.url_entry"))
        self.clear_url_btn.setText(self.locale.t("buttons.clear_url"))
        self.start_btn.setText(
            self.locale.t("buttons.downloading" if self.is_downloading else "buttons.download")
        )

        self.format_label.setText(self.locale.t("labels.format"))
        self.mp3_rb.setText(self.locale.t("labels.mp3"))
        self.mp4_rb.setText(self.locale.t("labels.mp4"))

        self.quality_label.setText(self.locale.t("labels.quality"))
        self.quality_rbs[QualityLevel.HIGH.value].setText(
            self.locale.t("labels.quality_high")
        )
        self.quality_rbs[QualityLevel.MEDIUM.value].setText(
            self.locale.t("labels.quality_medium")
        )
        self.quality_rbs[QualityLevel.LOW.value].setText(
            self.locale.t("labels.quality_low")
        )

        self.folder_label.setText(self.locale.t("labels.folder"))
        self.select_folder_btn.setText(self.locale.t("buttons.select_folder"))
        self.open_folder_btn.setText(self.locale.t("buttons.open_folder"))

        self._refresh_language_options()

        if not self.url_entry.text().strip():
            self._apply_thumbnail_bytes(None, placeholder=self.locale.t("placeholders.thumb_empty"))
            self._set_info_text(self.locale.t("placeholders.info_idle"))
        elif self.downloader.is_playlist_url(self.url_entry.text().strip()):
            self._apply_thumbnail_bytes(
                None, placeholder=self.locale.t("placeholders.thumb_playlist")
            )

        if not self.is_downloading:
            self.progress_status_label.setText(self.locale.t("status.idle"))

    def _build_layout(self) -> None:
        central = QWidget(self)
        central.setStyleSheet(
            """
            QWidget {
                font-family: "Malgun Gothic";
                font-size: 12px;
                color: #E5E7EB;
            }
            QWidget#RootBody {
                background-color: #181A1F;
            }
            QLineEdit, QTextEdit {
                background-color: #22262E;
                border: 1px solid #373D49;
                border-radius: 5px;
                padding: 4px 8px;
                color: #F3F4F6;
            }
            QLineEdit:focus, QTextEdit:focus {
                border-color: #3B82F6;
            }
            QPushButton {
                background-color: #2563EB;
                color: #FFFFFF;
                border: none;
                border-radius: 5px;
                padding: 4px 10px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #1D4ED8;
            }
            QPushButton:disabled {
                background-color: #374151;
                color: #9CA3AF;
            }
            QPushButton#ClearUrlBtn {
                background-color: #374151;
                color: #F3F4F6;
            }
            QPushButton#ClearUrlBtn:hover {
                background-color: #4B5563;
            }
            QFrame#PreviewCard {
                background-color: #20242C;
                border: 1px solid #2E3440;
                border-radius: 8px;
            }
            QProgressBar {
                background-color: #262B35;
                border: 1px solid #373D49;
                border-radius: 5px;
                text-align: center;
                color: #E5E7EB;
            }
            QProgressBar::chunk {
                background-color: #2563EB;
                border-radius: 4px;
            }
            """
        )
        self.setCentralWidget(central)

        outer_layout = QVBoxLayout(central)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        self.title_bar = CustomTitleBar(self)
        self.title_bar.lang_combo.currentTextChanged.connect(self._on_language_selected)
        outer_layout.addWidget(self.title_bar)

        body = QWidget(central)
        body.setObjectName("RootBody")
        outer_layout.addWidget(body, 1)

        root_grid = QVBoxLayout(body)
        root_grid.setContentsMargins(16, 12, 16, 14)
        root_grid.setSpacing(10)

        url_row = QHBoxLayout()
        url_row.setSpacing(6)

        self.url_label = QLabel(self.locale.t("labels.url"), body)
        self.url_label.setFixedWidth(LABEL_WIDTH)
        self._attach_tooltip(self.url_label, "url_label")
        url_row.addWidget(self.url_label)

        self.url_entry = UrlLineEdit(body)
        self.url_entry.setFixedHeight(ACTION_BTN_HEIGHT)
        self.url_entry.setPlaceholderText(self.locale.t("placeholders.url_entry"))
        self.url_entry.returnPressed.connect(self._start_preview_from_entry)
        self.url_entry.paste_triggered.connect(self._schedule_preview_after_paste)
        self._attach_tooltip(self.url_entry, "url_entry")
        url_row.addWidget(self.url_entry, 1)

        self.clear_url_btn = QPushButton(self.locale.t("buttons.clear_url"), body)
        self.clear_url_btn.setObjectName("ClearUrlBtn")
        self.clear_url_btn.setFixedSize(ACTION_BTN_HEIGHT, ACTION_BTN_HEIGHT)
        self.clear_url_btn.clicked.connect(self._clear_url)
        self._attach_tooltip(self.clear_url_btn, "clear_url")
        url_row.addWidget(self.clear_url_btn)

        self.start_btn = QPushButton(self.locale.t("buttons.download"), body)
        self.start_btn.setFixedSize(ACTION_BTN_WIDTH, ACTION_BTN_HEIGHT)
        self.start_btn.clicked.connect(self._on_start)
        self._attach_tooltip(self.start_btn, "download_btn")
        url_row.addWidget(self.start_btn)

        root_grid.addLayout(url_row)

        fmt_row = QHBoxLayout()
        fmt_row.setSpacing(18)

        self.format_label = QLabel(self.locale.t("labels.format"), body)
        self.format_label.setFixedWidth(LABEL_WIDTH)
        self._attach_tooltip(self.format_label, "format_label")
        fmt_row.addWidget(self.format_label)

        self.format_group = QButtonGroup(self)
        self.mp3_rb = QRadioButton(self.locale.t("labels.mp3"), body)
        self.mp3_rb.setChecked(True)
        self.mp3_rb.toggled.connect(lambda checked: self._on_format_changed("mp3", checked))
        self._attach_tooltip(self.mp3_rb, "format_mp3")
        self.format_group.addButton(self.mp3_rb)
        fmt_row.addWidget(self.mp3_rb)

        self.mp4_rb = QRadioButton(self.locale.t("labels.mp4"), body)
        self.mp4_rb.toggled.connect(lambda checked: self._on_format_changed("mp4", checked))
        self._attach_tooltip(self.mp4_rb, "format_mp4")
        self.format_group.addButton(self.mp4_rb)
        fmt_row.addWidget(self.mp4_rb)

        fmt_row.addStretch(1)
        root_grid.addLayout(fmt_row)

        qual_row = QHBoxLayout()
        qual_row.setSpacing(18)

        self.quality_label = QLabel(self.locale.t("labels.quality"), body)
        self.quality_label.setFixedWidth(LABEL_WIDTH)
        self._attach_tooltip(self.quality_label, "quality_label")
        qual_row.addWidget(self.quality_label)

        self.quality_group = QButtonGroup(self)
        self.quality_rbs: dict[str, QRadioButton] = {}
        quality_options = [
            ("labels.quality_high", QualityLevel.HIGH.value, "quality_high"),
            ("labels.quality_medium", QualityLevel.MEDIUM.value, "quality_medium"),
            ("labels.quality_low", QualityLevel.LOW.value, "quality_low"),
        ]
        for label_key, level_val, tip_key in quality_options:
            rb = QRadioButton(self.locale.t(label_key), body)
            if level_val == self._quality_value:
                rb.setChecked(True)
            rb.toggled.connect(
                lambda checked, val=level_val: self._on_quality_changed(val, checked)
            )
            self._attach_tooltip(rb, tip_key)
            self.quality_group.addButton(rb)
            self.quality_rbs[level_val] = rb
            qual_row.addWidget(rb)

        qual_row.addStretch(1)
        root_grid.addLayout(qual_row)

        folder_row = QHBoxLayout()
        folder_row.setSpacing(6)

        self.folder_label = QLabel(self.locale.t("labels.folder"), body)
        self.folder_label.setFixedWidth(LABEL_WIDTH)
        self._attach_tooltip(self.folder_label, "folder_label")
        folder_row.addWidget(self.folder_label)

        self.folder_entry = QLineEdit(DEFAULT_OUTPUT_DIR, body)
        self.folder_entry.setFixedHeight(ACTION_BTN_HEIGHT)
        self._attach_tooltip(self.folder_entry, "folder_label")
        folder_row.addWidget(self.folder_entry, 1)

        self.select_folder_btn = QPushButton(self.locale.t("buttons.select_folder"), body)
        self.select_folder_btn.setFixedSize(ACTION_BTN_WIDTH, ACTION_BTN_HEIGHT)
        self.select_folder_btn.clicked.connect(self._select_folder)
        self._attach_tooltip(self.select_folder_btn, "select_folder")
        folder_row.addWidget(self.select_folder_btn)

        self.open_folder_btn = QPushButton(self.locale.t("buttons.open_folder"), body)
        self.open_folder_btn.setFixedSize(ACTION_BTN_WIDTH, ACTION_BTN_HEIGHT)
        self.open_folder_btn.clicked.connect(self._open_completed_folder)
        self._attach_tooltip(self.open_folder_btn, "open_folder")
        folder_row.addWidget(self.open_folder_btn)

        root_grid.addLayout(folder_row)

        status_row = QHBoxLayout()
        status_row.setSpacing(12)

        preview_card = QFrame(body)
        preview_card.setObjectName("PreviewCard")
        preview_card.setFixedWidth(220)
        card_layout = QVBoxLayout(preview_card)
        card_layout.setContentsMargins(12, 14, 12, 12)
        card_layout.setSpacing(8)

        self.thumb_label = QLabel(self.locale.t("placeholders.thumb_empty"), preview_card)
        self.thumb_label.setFixedSize(THUMB_SIZE[0], THUMB_SIZE[1])
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_label.setStyleSheet(
            "background-color: #16191F; border: 1px solid #2C323D; border-radius: 6px;"
        )
        card_layout.addWidget(self.thumb_label, 0, Qt.AlignmentFlag.AlignHCenter)

        self.info_textbox = QTextEdit(preview_card)
        self.info_textbox.setReadOnly(True)
        card_layout.addWidget(self.info_textbox, 1)
        self._set_info_text(self.locale.t("placeholders.info_idle"))

        status_row.addWidget(preview_card)

        right_layout = QVBoxLayout()
        right_layout.setSpacing(6)

        self.progress_status_label = QLabel(self.locale.t("status.idle"), body)
        right_layout.addWidget(self.progress_status_label)

        self.progress_bar = QProgressBar(body)
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(14)
        right_layout.addWidget(self.progress_bar)

        self.log_box = QTextEdit(body)
        self.log_box.setReadOnly(True)
        right_layout.addWidget(self.log_box, 1)

        status_row.addLayout(right_layout, 1)
        root_grid.addLayout(status_row, 1)

    def _on_format_changed(self, fmt: str, checked: bool) -> None:
        if checked:
            self._format_value = fmt

    def _on_quality_changed(self, val: str, checked: bool) -> None:
        if checked:
            self._quality_value = val

    def _set_progress_ratio(self, ratio: float) -> None:
        clamped = max(0.0, min(1.0, ratio))
        self.progress_bar.setValue(int(round(clamped * 1000)))

    def _set_info_text(self, text: str) -> None:
        self.info_textbox.setPlainText(text)

    def _format_playlist_summary(self, info: dict, items: list[tuple[str, str]]) -> str:
        pl_title = (
            info.get("title")
            or info.get("playlist_title")
            or self.locale.t("placeholders.playlist_default_title")
        )
        lines = [
            self.locale.t("playlist_summary.header", title=pl_title),
            self.locale.t("playlist_summary.count", count=len(items)),
            self.locale.t("playlist_summary.divider"),
        ]
        for idx, (_item_url, item_title) in enumerate(items, start=1):
            lines.append(
                self.locale.t(
                    "playlist_summary.item_line",
                    index=idx,
                    title=item_title,
                )
            )
        return "\n".join(lines)

    def _schedule_preview_after_paste(self) -> None:
        if not self._exiting:
            self._preview_timer.start(0)

    def _start_preview_from_entry(self) -> None:
        if self.is_downloading or self._exiting:
            return
        url = self.url_entry.text().strip()
        if not url:
            self._reset_preview_state(
                self.locale.t("placeholders.info_idle"),
                self.locale.t("placeholders.thumb_empty"),
            )
            return

        if not (url.startswith("http://") or url.startswith("https://")):
            return

        self._preview_seq += 1
        seq = self._preview_seq
        self._cached_info = None
        self._cached_url = ""

        is_pl = self.downloader.is_playlist_url(url)
        if is_pl:
            self._apply_thumbnail_bytes(
                None,
                placeholder=self.locale.t("placeholders.thumb_playlist"),
            )
            self._set_info_text(self.locale.t("placeholders.info_loading_playlist"))
            self.progress_status_label.setText(self.locale.t("status.checking_playlist"))
        else:
            self._apply_thumbnail_bytes(
                None, placeholder=self.locale.t("placeholders.thumb_empty")
            )
            self._set_info_text(self.locale.t("placeholders.info_loading_video"))

        threading.Thread(
            target=self._preview_worker,
            args=(url, seq, is_pl),
            daemon=True,
        ).start()

    def _preview_worker(self, url: str, seq: int, is_pl: bool) -> None:
        try:
            check_cancelled(self._cancel_event)
            if is_pl:
                info = self.downloader.get_playlist_quick_info(url)
                if seq != self._preview_seq or self._cancel_event.is_set():
                    return

                items = self.downloader.extract_playlist_items(info)
                pl_title = (
                    info.get("title")
                    or info.get("playlist_title")
                    or self.locale.t("placeholders.playlist_default_title")
                )
                if items:
                    summary = self._format_playlist_summary(info, items)
                    status = self.locale.t(
                        "status.playlist_found_with_count",
                        title=pl_title,
                        count=len(items),
                    )
                else:
                    summary = (
                        f"{self.locale.t('playlist_summary.header', title=pl_title)}\n"
                        f"{self.locale.t('playlist_summary.empty_items')}"
                    )
                    status = self.locale.t("status.playlist_found", title=pl_title)

                self._enqueue(
                    "preview_loaded",
                    {
                        "seq": seq,
                        "url": url,
                        "info": info,
                        "info_text": summary,
                        "thumb_bytes": None,
                        "placeholder": self.locale.t("placeholders.thumb_playlist"),
                        "status": status,
                    },
                )
                return

            info = self.downloader.get_video_info(url, noplaylist=True, extract_flat=False)
            if seq != self._preview_seq or self._cancel_event.is_set():
                return

            title = info.get("title") or self.locale.t("placeholders.title_unknown")
            thumb_url = self.downloader.extract_thumbnail_url(info)
            thumb_bytes = self._fetch_thumbnail_bytes(thumb_url)
            if seq != self._preview_seq or self._cancel_event.is_set():
                return

            self._enqueue(
                "preview_loaded",
                {
                    "seq": seq,
                    "url": url,
                    "info": info,
                    "info_text": title,
                    "thumb_bytes": thumb_bytes,
                    "placeholder": self.locale.t("placeholders.thumb_empty"),
                    "status": self.locale.t("status.idle"),
                },
            )
        except Exception:
            if seq == self._preview_seq and not self._cancel_event.is_set():
                self._enqueue(
                    "preview_loaded",
                    {
                        "seq": seq,
                        "url": url,
                        "info": None,
                        "info_text": self.locale.t("placeholders.info_load_failed"),
                        "thumb_bytes": None,
                        "placeholder": (
                            self.locale.t("placeholders.thumb_playlist")
                            if is_pl
                            else self.locale.t("placeholders.thumb_empty")
                        ),
                        "status": self.locale.t("status.idle"),
                    },
                )

    def _reset_preview_state(self, info_text: str, placeholder: str | None = None) -> None:
        resolved_placeholder = placeholder or self.locale.t("placeholders.thumb_empty")
        self._cached_info = None
        self._cached_url = ""
        self.last_completed_dir = None
        self._set_progress_ratio(0.0)
        self.progress_status_label.setText(self.locale.t("status.idle"))
        self._apply_thumbnail_bytes(None, placeholder=resolved_placeholder)
        self._set_info_text(info_text)

    def _clear_url(self) -> None:
        self._preview_timer.stop()
        self._preview_seq += 1
        self.url_entry.clear()
        self._reset_preview_state(
            self.locale.t("placeholders.info_idle"),
            self.locale.t("placeholders.thumb_empty"),
        )
        self.url_entry.setFocus()

    def _select_folder(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, "", self.folder_entry.text())
        if selected:
            self.folder_entry.setText(selected)
            self._append_log(self.locale.t("logs.folder_changed", path=selected))

    def _open_completed_folder(self) -> None:
        raw_dir = self.folder_entry.text().strip()
        target = Path(raw_dir) if raw_dir else self.last_completed_dir
        if target and target.exists():
            os.startfile(target)
        else:
            self._append_log(self.locale.t("logs.folder_not_found"))

    def _enqueue(self, event_type: str, payload: object) -> None:
        if not self._exiting and not self._cancel_event.is_set():
            self.ui_queue.put((event_type, payload))

    def _poll_ui_queue(self) -> None:
        if self._exiting:
            return
        try:
            while True:
                event_type, payload = self.ui_queue.get_nowait()
                if event_type == "log":
                    self._append_log(str(payload))
                elif event_type == "info_text":
                    self._set_info_text(str(payload))
                elif event_type == "thumb_bytes":
                    self._apply_thumbnail_bytes(payload if isinstance(payload, bytes) else None)
                elif event_type == "preview_loaded" and isinstance(payload, dict):
                    seq = payload.get("seq")
                    current_url = self.url_entry.text().strip()
                    if (
                        seq == self._preview_seq
                        and payload.get("url") == current_url
                        and current_url
                    ):
                        self._cached_url = str(payload.get("url") or "")
                        self._cached_info = (
                            payload.get("info") if isinstance(payload.get("info"), dict) else None
                        )
                        self._set_info_text(str(payload.get("info_text") or ""))
                        placeholder = str(
                            payload.get("placeholder")
                            or self.locale.t("placeholders.thumb_empty")
                        )
                        self._apply_thumbnail_bytes(
                            payload.get("thumb_bytes")
                            if isinstance(payload.get("thumb_bytes"), bytes)
                            else None,
                            placeholder=placeholder,
                        )
                        if not self.is_downloading and payload.get("status"):
                            self.progress_status_label.setText(str(payload["status"]))
                elif event_type == "progress" and isinstance(payload, dict):
                    ratio = float(payload.get("ratio", 0.0))
                    status = str(payload.get("status", ""))
                    self._set_progress_ratio(ratio)
                    if status:
                        self.progress_status_label.setText(status)
                elif event_type == "completed_dir":
                    if isinstance(payload, Path):
                        self.last_completed_dir = payload
                elif event_type == "finished":
                    self.is_downloading = False
                    self.start_btn.setEnabled(True)
                    self.start_btn.setText(self.locale.t("buttons.download"))
                    self.clear_url_btn.setEnabled(True)
        except queue.Empty:
            pass

    def _fetch_thumbnail_bytes(self, thumb_url: str | None) -> bytes | None:
        if not thumb_url:
            return None
        req = Request(thumb_url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=8) as resp:
            return resp.read()

    def _apply_thumbnail_bytes(
        self, raw_bytes: bytes | None, placeholder: str | None = None
    ) -> None:
        resolved_placeholder = placeholder or self.locale.t("placeholders.thumb_empty")
        if not raw_bytes:
            self.thumb_label.setPixmap(QPixmap())
            self.thumb_label.setText(resolved_placeholder)
            return

        pil_img = Image.open(BytesIO(raw_bytes)).convert("RGB")
        pil_img.thumbnail(THUMB_SIZE, Image.Resampling.LANCZOS)
        w, h = pil_img.size
        qimg = QImage(pil_img.tobytes(), w, h, w * 3, QImage.Format.Format_RGB888)
        self.thumb_label.setText("")
        self.thumb_label.setPixmap(QPixmap.fromImage(qimg))

    def _append_log(self, message: str) -> None:
        self.log_box.append(message)
        sb = self.log_box.verticalScrollBar()
        sb.setValue(sb.maximum())

    @staticmethod
    def _parse_percent(text: str) -> float | None:
        match = re.search(r"(\d{1,3}(?:\.\d+)?)%", text)
        if not match:
            return None
        val = float(match.group(1))
        return max(0.0, min(1.0, val / 100.0))

    def _run_cancellable_download(
        self,
        target_url: str,
        fmt: str,
        quality_level: QualityLevel,
        out_dir: str,
        item_index: int = 1,
        item_total: int = 1,
        item_label: str = "",
    ) -> Path:
        check_cancelled(self._cancel_event)
        prefix = f"[{item_index}/{item_total}] " if item_total > 1 else ""
        postprocess_msgs = {
            self.locale.t("progress_hooks.audio_converting"),
            self.locale.t("progress_hooks.video_merging"),
        }

        def item_hook_log(msg: str) -> None:
            check_cancelled(self._cancel_event)
            pct = self._parse_percent(msg)
            if pct is not None:
                overall = ((item_index - 1) + pct) / item_total
                percent_val = pct * 100.0
                self._enqueue(
                    "progress",
                    {
                        "ratio": overall,
                        "status": self.locale.t(
                            "status.item_percent",
                            prefix=prefix,
                            label=item_label,
                            percent=percent_val,
                        ),
                    },
                )
            elif msg in postprocess_msgs:
                overall = ((item_index - 1) + 0.95) / item_total
                self._enqueue(
                    "progress",
                    {
                        "ratio": overall,
                        "status": self.locale.t(
                            "status.item_postprocess_prefix",
                            prefix=prefix,
                            message=msg,
                        ),
                    },
                )

        out_path = prepare_output_dir(out_dir)
        before_item = snapshot_directory_files(out_path)
        try:
            if fmt == "mp3":
                spec = self.downloader.quality_selector.resolve_audio_spec(quality_level)
                hook = make_progress_hook(
                    downloading_key="progress_hooks.audio_downloading",
                    finished_key="progress_hooks.audio_converting",
                    on_log=item_hook_log,
                    locale=self.locale,
                    cancel_event=self._cancel_event,
                )
                ydl_opts = build_base_ydl_opts(
                    out_path=out_path,
                    progress_hook=hook,
                    ffmpeg_location=self.downloader.ffmpeg_location,
                )
                ydl_opts.update(
                    {
                        "format": spec.yt_format,
                        "noplaylist": True,
                        "postprocessors": [
                            {
                                "key": "FFmpegExtractAudio",
                                "preferredcodec": "mp3",
                                "preferredquality": spec.mp3_bitrate,
                            }
                        ],
                    }
                )
                emit_log(
                    item_hook_log,
                    self.locale.t(
                        "logs.mp3_started",
                        quality=quality_level.value,
                        bitrate=spec.mp3_bitrate,
                        url=target_url,
                    ),
                )
                run_yt_dlp(target_url, ydl_opts, cancel_event=self._cancel_event)
            elif fmt == "mp4":
                spec = self.downloader.quality_selector.resolve_video_spec(quality_level)
                hook = make_progress_hook(
                    downloading_key="progress_hooks.video_downloading",
                    finished_key="progress_hooks.video_merging",
                    on_log=item_hook_log,
                    locale=self.locale,
                    cancel_event=self._cancel_event,
                )
                ydl_opts = build_base_ydl_opts(
                    out_path=out_path,
                    progress_hook=hook,
                    ffmpeg_location=self.downloader.ffmpeg_location,
                )
                ydl_opts.update(
                    {
                        "format": spec.yt_format,
                        "merge_output_format": spec.merge_output_format,
                        "noplaylist": True,
                    }
                )
                emit_log(
                    item_hook_log,
                    self.locale.t(
                        "logs.mp4_started",
                        quality=quality_level.value,
                        url=target_url,
                    ),
                )
                run_yt_dlp(target_url, ydl_opts, cancel_event=self._cancel_event)
            else:
                raise ValueError(self.locale.t("logs.unsupported_format", fmt=fmt))

            check_cancelled(self._cancel_event)
            after_item = snapshot_directory_files(out_path)
            self._completed_files.update(after_item - before_item)
            return out_path
        except DownloadCancelledError:
            cleanup_partial_downloads(
                output_dir=out_path,
                before_files=before_item,
                completed_paths=self._completed_files,
            )
            raise

    def _worker_task(
        self, url: str, fmt: str, quality_level: QualityLevel, out_dir: str
    ) -> None:
        out_path = Path(out_dir)
        self._active_output_dir = out_path
        self._session_before_files = snapshot_directory_files(out_path)
        self._completed_files = set()

        try:
            check_cancelled(self._cancel_event)
            self._enqueue(
                "progress",
                {
                    "ratio": 0.0,
                    "status": self.locale.t("status.preparing_download"),
                },
            )

            is_pl = self.downloader.is_playlist_url(url)
            info: dict = {}

            if self._cached_url == url and isinstance(self._cached_info, dict):
                info = self._cached_info
            elif is_pl:
                try:
                    info = self.downloader.get_playlist_quick_info(url)
                except Exception:
                    info = {}
            else:
                try:
                    info = self.downloader.get_video_info(url, noplaylist=True, extract_flat=False)
                except Exception:
                    info = {}

            check_cancelled(self._cancel_event)
            playlist_items = self.downloader.extract_playlist_items(info) if is_pl else []
            if playlist_items:
                self._enqueue("thumb_bytes", None)
                pl_title = (
                    info.get("title")
                    or info.get("playlist_title")
                    or self.locale.t("placeholders.playlist_default_title")
                )
                total = len(playlist_items)
                summary = self._format_playlist_summary(info, playlist_items)
                self._enqueue("info_text", summary)
                self._enqueue(
                    "log",
                    self.locale.t(
                        "logs.playlist_started",
                        title=pl_title,
                        total=total,
                        fmt=fmt.upper(),
                        quality=quality_level.value,
                    ),
                )

                last_dir: Path | None = None
                success_count = 0

                for idx, (item_url, item_title) in enumerate(playlist_items, start=1):
                    check_cancelled(self._cancel_event)
                    self._enqueue(
                        "progress",
                        {
                            "ratio": (idx - 1) / total,
                            "status": self.locale.t(
                                "status.preparing_item",
                                index=idx,
                                total=total,
                                title=item_title,
                            ),
                        },
                    )
                    try:
                        last_dir = self._run_cancellable_download(
                            target_url=item_url,
                            fmt=fmt,
                            quality_level=quality_level,
                            out_dir=out_dir,
                            item_index=idx,
                            item_total=total,
                            item_label=item_title,
                        )
                        success_count += 1
                        self._enqueue(
                            "log",
                            self.locale.t(
                                "logs.item_completed",
                                index=idx,
                                total=total,
                                title=item_title,
                            ),
                        )
                    except DownloadCancelledError:
                        raise
                    except Exception as item_exc:
                        if self._cancel_event.is_set():
                            raise DownloadCancelledError() from item_exc
                        self._enqueue(
                            "log",
                            self.locale.t(
                                "logs.item_failed",
                                index=idx,
                                total=total,
                                title=item_title,
                                error=item_exc,
                            ),
                        )

                check_cancelled(self._cancel_event)
                if last_dir:
                    self._enqueue("completed_dir", last_dir)
                self._enqueue(
                    "progress",
                    {
                        "ratio": 1.0,
                        "status": self.locale.t(
                            "status.playlist_done",
                            success=success_count,
                            total=total,
                        ),
                    },
                )
                self._enqueue(
                    "log",
                    self.locale.t(
                        "logs.playlist_completed",
                        success=success_count,
                        total=total,
                    ),
                )
            else:
                single_title = info.get("title") or url
                self._enqueue("info_text", single_title)
                thumb_url = self.downloader.extract_thumbnail_url(info)
                thumb_bytes = (
                    None if self._cancel_event.is_set() else self._fetch_thumbnail_bytes(thumb_url)
                )
                check_cancelled(self._cancel_event)
                self._enqueue("thumb_bytes", thumb_bytes)
                self._enqueue(
                    "log",
                    self.locale.t(
                        "logs.single_started",
                        fmt=fmt.upper(),
                        quality=quality_level.value,
                        title=single_title,
                    ),
                )

                completed_dir = self._run_cancellable_download(
                    target_url=url,
                    fmt=fmt,
                    quality_level=quality_level,
                    out_dir=out_dir,
                    item_index=1,
                    item_total=1,
                    item_label=single_title,
                )
                check_cancelled(self._cancel_event)
                self._enqueue("completed_dir", completed_dir)
                self._enqueue(
                    "progress",
                    {
                        "ratio": 1.0,
                        "status": self.locale.t("status.single_done"),
                    },
                )
                self._enqueue("log", self.locale.t("logs.single_completed", title=single_title))

        except DownloadCancelledError:
            cleanup_partial_downloads(
                output_dir=out_path,
                before_files=self._session_before_files,
                completed_paths=self._completed_files,
            )
        except Exception as exc:
            if self._cancel_event.is_set():
                cleanup_partial_downloads(
                    output_dir=out_path,
                    before_files=self._session_before_files,
                    completed_paths=self._completed_files,
                )
                return
            self._enqueue(
                "progress",
                {"ratio": 0.0, "status": self.locale.t("status.error")},
            )
            self._enqueue("log", self.locale.t("logs.error", error=exc))
        finally:
            if not self._exiting:
                self._enqueue("finished", None)

    def _on_start(self) -> None:
        if self.is_downloading or self._exiting:
            return

        self._preview_timer.stop()

        url = self.url_entry.text().strip()
        fmt = self._format_value
        quality_level = QualityLevel(self._quality_value)
        out_dir = self.folder_entry.text().strip()

        if not url:
            self._append_log(self.locale.t("logs.url_required"))
            return

        if not out_dir:
            self._append_log(self.locale.t("logs.folder_required"))
            return

        self._cancel_event.clear()
        self.is_downloading = True
        self.last_completed_dir = None
        self._set_progress_ratio(0.0)
        self.progress_status_label.setText(self.locale.t("status.preparing_download"))
        self.clear_url_btn.setEnabled(False)
        self.start_btn.setEnabled(False)
        self.start_btn.setText(self.locale.t("buttons.downloading"))

        self._worker_thread = threading.Thread(
            target=self._worker_task,
            args=(url, fmt, quality_level, out_dir),
            daemon=True,
        )
        self._worker_thread.start()


def main() -> None:
    app = QApplication(sys.argv)
    if DEFAULT_ICON_PATH.exists():
        app.setWindowIcon(QIcon(str(DEFAULT_ICON_PATH)))

    locale_manager = LocaleManager(base_dir=BASE_DIR)
    media_downloader = MediaDownloader(
        ffmpeg_location=FFMPEG_LOCATION,
        audio_quality=QualityLevel.HIGH,
        video_quality=QualityLevel.HIGH,
        locale=locale_manager,
    )
    win = DownloaderUI(downloader=media_downloader, locale=locale_manager)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
