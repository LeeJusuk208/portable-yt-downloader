from io import BytesIO
import os
from pathlib import Path
import queue
import re
import sys
import threading
import tkinter as tk
from tkinter import filedialog
from urllib.request import Request, urlopen

import customtkinter as ctk
from PIL import Image

from downloader import MediaDownloader, QualityLevel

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
DEFAULT_OUTPUT_DIR = str(Path.home() / "Downloads" / "YT_Archive")
FFMPEG_LOCATION: str | None = str(BIN_DIR) if BIN_DIR.exists() else None

ACTION_BTN_WIDTH = 90
ACTION_BTN_HEIGHT = 28
THUMB_SIZE = (160, 90)


class DownloaderUI(ctk.CTk):
    def __init__(self, downloader: MediaDownloader) -> None:
        super().__init__()
        self.downloader = downloader

        self.title(f"YouTube Archiver ver.[{BUILD_TIMESTAMP}]")
        self.geometry("800x470")
        self.minsize(680, 400)

        ctk.set_appearance_mode("System")
        ctk.set_default_color_theme("blue")

        self.format_var = tk.StringVar(value="mp3")
        self.folder_var = tk.StringVar(value=DEFAULT_OUTPUT_DIR)
        self.thumbnail_img: ctk.CTkImage | None = None
        self.last_completed_dir: Path | None = None
        self.ui_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.is_downloading = False
        self._preview_seq = 0
        self._preview_after_id: str | None = None
        self._cached_info: dict | None = None
        self._cached_url: str = ""

        icon_path = ASSETS_DIR / "app_icon.ico"
        if icon_path.exists():
            self.iconbitmap(str(icon_path))

        self._build_layout()
        self.after(50, self._poll_ui_queue)

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        # 1. URL 입력 영역 + 초기화 버튼 + 우측 다운로드 버튼
        url_frame = ctk.CTkFrame(self, fg_color="transparent")
        url_frame.grid(row=0, column=0, padx=16, pady=(14, 6), sticky="ew")
        url_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(url_frame, text="유튜브 URL", width=72, anchor="w").grid(
            row=0, column=0, padx=(0, 8)
        )
        self.url_entry = ctk.CTkEntry(
            url_frame,
            height=ACTION_BTN_HEIGHT,
            placeholder_text="https://www.youtube.com/watch?v=... 또는 재생목록 URL",
        )
        self.url_entry.grid(row=0, column=1, padx=(0, 6), sticky="ew")
        self.url_entry.bind("<<Paste>>", self._on_paste_url)
        self.url_entry.bind("<Control-v>", self._on_paste_url)
        self.url_entry.bind("<Control-V>", self._on_paste_url)
        self.url_entry.bind("<Return>", lambda _e: self._start_preview_from_entry())

        self.clear_url_btn = ctk.CTkButton(
            url_frame,
            text="×",
            width=ACTION_BTN_HEIGHT,
            height=ACTION_BTN_HEIGHT,
            fg_color=("gray75", "gray30"),
            hover_color=("gray65", "gray40"),
            text_color=("gray10", "gray90"),
            command=self._clear_url,
        )
        self.clear_url_btn.grid(row=0, column=2, padx=(0, 8))

        self.start_btn = ctk.CTkButton(
            url_frame,
            text="다운로드",
            width=ACTION_BTN_WIDTH,
            height=ACTION_BTN_HEIGHT,
            command=self._on_start,
        )
        self.start_btn.grid(row=0, column=3)

        # 2. 포맷 선택 영역
        opt_frame = ctk.CTkFrame(self, fg_color="transparent")
        opt_frame.grid(row=1, column=0, padx=16, pady=6, sticky="ew")
        opt_frame.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(opt_frame, text="저장 포맷", width=72, anchor="w").grid(
            row=0, column=0, padx=(0, 8)
        )
        ctk.CTkRadioButton(
            opt_frame, text="MP3 (음성)", variable=self.format_var, value="mp3"
        ).grid(row=0, column=1, padx=(0, 12))
        ctk.CTkRadioButton(
            opt_frame, text="MP4 (영상)", variable=self.format_var, value="mp4"
        ).grid(row=0, column=2, sticky="w")

        # 3. 저장 경로 영역
        folder_frame = ctk.CTkFrame(self, fg_color="transparent")
        folder_frame.grid(row=2, column=0, padx=16, pady=6, sticky="ew")
        folder_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(folder_frame, text="저장 폴더", width=72, anchor="w").grid(
            row=0, column=0, padx=(0, 8)
        )
        self.folder_entry = ctk.CTkEntry(
            folder_frame,
            height=ACTION_BTN_HEIGHT,
            textvariable=self.folder_var,
        )
        self.folder_entry.grid(row=0, column=1, padx=(0, 6), sticky="ew")
        ctk.CTkButton(
            folder_frame,
            text="폴더 선택",
            width=ACTION_BTN_WIDTH,
            height=ACTION_BTN_HEIGHT,
            command=self._select_folder,
        ).grid(row=0, column=2, padx=(0, 6))
        self.open_folder_btn = ctk.CTkButton(
            folder_frame,
            text="폴더 열기",
            width=ACTION_BTN_WIDTH,
            height=ACTION_BTN_HEIGHT,
            command=self._open_completed_folder,
        )
        self.open_folder_btn.grid(row=0, column=3)

        # 4. 상태 출력부 (썸네일/정보 카드 + 진행률/핵심 로그)
        status_frame = ctk.CTkFrame(self, fg_color="transparent")
        status_frame.grid(row=3, column=0, padx=16, pady=(6, 14), sticky="nsew")
        status_frame.grid_columnconfigure(1, weight=1)
        status_frame.grid_rowconfigure(0, weight=1)

        preview_card = ctk.CTkFrame(status_frame, width=220)
        preview_card.grid(row=0, column=0, padx=(0, 12), sticky="ns")
        preview_card.grid_propagate(False)

        self.thumb_label = ctk.CTkLabel(
            preview_card,
            text="썸네일 없음",
            width=THUMB_SIZE[0],
            height=THUMB_SIZE[1],
        )
        self.thumb_label.pack(padx=14, pady=(14, 8))

        self.info_textbox = ctk.CTkTextbox(preview_card, wrap="word", state="disabled")
        self.info_textbox.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self._set_info_text("대기 중인 영상 없음")

        right_panel = ctk.CTkFrame(status_frame, fg_color="transparent")
        right_panel.grid(row=0, column=1, sticky="nsew")
        right_panel.grid_columnconfigure(0, weight=1)
        right_panel.grid_rowconfigure(2, weight=1)

        self.progress_status_label = ctk.CTkLabel(
            right_panel,
            text="대기 중",
            anchor="w",
        )
        self.progress_status_label.grid(row=0, column=0, pady=(0, 4), sticky="ew")

        self.progress_bar = ctk.CTkProgressBar(right_panel, height=12)
        self.progress_bar.grid(row=1, column=0, pady=(0, 8), sticky="ew")
        self.progress_bar.set(0.0)

        self.log_box = ctk.CTkTextbox(right_panel, state="disabled")
        self.log_box.grid(row=2, column=0, sticky="nsew")

    def _set_info_text(self, text: str) -> None:
        self.info_textbox.configure(state="normal")
        self.info_textbox.delete("1.0", "end")
        self.info_textbox.insert("1.0", text)
        self.info_textbox.configure(state="disabled")

    @staticmethod
    def _format_playlist_summary(info: dict, items: list[tuple[str, str]]) -> str:
        pl_title = info.get("title") or info.get("playlist_title") or "재생목록"
        lines = [f"[재생목록] {pl_title}", f"총 {len(items)}개 항목", "-" * 22]
        for idx, (_item_url, item_title) in enumerate(items, start=1):
            lines.append(f"{idx}. {item_title}")
        return "\n".join(lines)

    def _on_paste_url(self, _event: object = None) -> None:
        if self._preview_after_id:
            self.after_cancel(self._preview_after_id)
            self._preview_after_id = None
        self._preview_after_id = self.after_idle(self._run_after_paste)

    def _run_after_paste(self) -> None:
        self._preview_after_id = None
        self._start_preview_from_entry()

    def _start_preview_from_entry(self) -> None:
        if self.is_downloading:
            return
        url = self.url_entry.get().strip()
        if not url:
            self._reset_preview_state("대기 중인 영상 없음", "썸네일 없음")
            return

        if not (url.startswith("http://") or url.startswith("https://")):
            return

        self._preview_seq += 1
        seq = self._preview_seq
        self._cached_info = None
        self._cached_url = ""

        is_pl = self.downloader.is_playlist_url(url)
        if is_pl:
            self._apply_thumbnail_bytes(None, placeholder="목록 모드\n(썸네일 미표시)")
            self._set_info_text("재생목록 기본 정보 확인 중...")
            self.progress_status_label.configure(text="재생목록 제목/목록 확인 중...")
        else:
            self._apply_thumbnail_bytes(None, placeholder="썸네일 없음")
            self._set_info_text("영상 정보 불러오는 중...")

        threading.Thread(
            target=self._preview_worker,
            args=(url, seq, is_pl),
            daemon=True,
        ).start()

    def _preview_worker(self, url: str, seq: int, is_pl: bool) -> None:
        try:
            if is_pl:
                info = self.downloader.get_playlist_quick_info(url)
                if seq != self._preview_seq:
                    return

                items = self.downloader.extract_playlist_items(info)
                pl_title = info.get("title") or info.get("playlist_title") or "재생목록"
                if items:
                    summary = self._format_playlist_summary(info, items)
                    status = f"재생목록 확인됨: {pl_title} ({len(items)}개)"
                else:
                    summary = f"[재생목록] {pl_title}\n목록 정보를 확인했습니다."
                    status = f"재생목록 확인됨: {pl_title}"

                self._enqueue(
                    "preview_loaded",
                    {
                        "seq": seq,
                        "url": url,
                        "info": info,
                        "info_text": summary,
                        "thumb_bytes": None,
                        "placeholder": "목록 모드\n(썸네일 미표시)",
                        "status": status,
                    },
                )
                return

            info = self.downloader.get_video_info(url, noplaylist=True, extract_flat=False)
            if seq != self._preview_seq:
                return

            title = info.get("title") or "제목 확인 불가"
            thumb_url = self.downloader.extract_thumbnail_url(info)
            thumb_bytes = self._fetch_thumbnail_bytes(thumb_url)
            if seq != self._preview_seq:
                return

            self._enqueue(
                "preview_loaded",
                {
                    "seq": seq,
                    "url": url,
                    "info": info,
                    "info_text": title,
                    "thumb_bytes": thumb_bytes,
                    "placeholder": "썸네일 없음",
                    "status": "대기 중",
                },
            )
        except Exception:
            if seq == self._preview_seq:
                self._enqueue(
                    "preview_loaded",
                    {
                        "seq": seq,
                        "url": url,
                        "info": None,
                        "info_text": "정보를 불러오지 못했습니다.",
                        "thumb_bytes": None,
                        "placeholder": "목록 모드\n(썸네일 미표시)" if is_pl else "썸네일 없음",
                        "status": "대기 중",
                    },
                )

    def _reset_preview_state(self, info_text: str, placeholder: str = "썸네일 없음") -> None:
        self._cached_info = None
        self._cached_url = ""
        self.last_completed_dir = None
        self.progress_bar.set(0.0)
        self.progress_status_label.configure(text="대기 중")
        self._apply_thumbnail_bytes(None, placeholder=placeholder)
        self._set_info_text(info_text)

    def _clear_url(self) -> None:
        if self._preview_after_id:
            self.after_cancel(self._preview_after_id)
            self._preview_after_id = None
        self._preview_seq += 1
        self.url_entry.delete(0, "end")
        self._reset_preview_state("대기 중인 영상 없음", "썸네일 없음")
        self.url_entry.focus_set()

    def _select_folder(self) -> None:
        selected = filedialog.askdirectory(initialdir=self.folder_var.get())
        if selected:
            self.folder_var.set(selected)
            self._append_log(f"저장 폴더 변경: {selected}")

    def _open_completed_folder(self) -> None:
        raw_dir = self.folder_var.get().strip()
        target = Path(raw_dir) if raw_dir else self.last_completed_dir
        if target and target.exists():
            os.startfile(target)
        else:
            self._append_log("[안내] 열 수 있는 저장 폴더를 찾지 못했습니다.")

    def _enqueue(self, event_type: str, payload: object) -> None:
        self.ui_queue.put((event_type, payload))

    def _poll_ui_queue(self) -> None:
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
                    current_url = self.url_entry.get().strip()
                    if seq == self._preview_seq and payload.get("url") == current_url and current_url:
                        self._cached_url = str(payload.get("url") or "")
                        self._cached_info = (
                            payload.get("info") if isinstance(payload.get("info"), dict) else None
                        )
                        self._set_info_text(str(payload.get("info_text") or ""))
                        placeholder = str(payload.get("placeholder") or "썸네일 없음")
                        self._apply_thumbnail_bytes(
                            payload.get("thumb_bytes")
                            if isinstance(payload.get("thumb_bytes"), bytes)
                            else None,
                            placeholder=placeholder,
                        )
                        if not self.is_downloading and payload.get("status"):
                            self.progress_status_label.configure(text=str(payload["status"]))
                elif event_type == "progress" and isinstance(payload, dict):
                    ratio = float(payload.get("ratio", 0.0))
                    status = str(payload.get("status", ""))
                    self.progress_bar.set(max(0.0, min(1.0, ratio)))
                    if status:
                        self.progress_status_label.configure(text=status)
                elif event_type == "completed_dir":
                    if isinstance(payload, Path):
                        self.last_completed_dir = payload
                elif event_type == "finished":
                    self.is_downloading = False
                    self.start_btn.configure(state="normal", text="다운로드")
                    self.clear_url_btn.configure(state="normal")
        except queue.Empty:
            pass
        finally:
            self.after(50, self._poll_ui_queue)

    def _fetch_thumbnail_bytes(self, thumb_url: str | None) -> bytes | None:
        if not thumb_url:
            return None
        req = Request(thumb_url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=8) as resp:
            return resp.read()

    def _apply_thumbnail_bytes(
        self, raw_bytes: bytes | None, placeholder: str = "썸네일 없음"
    ) -> None:
        if not raw_bytes:
            self.thumbnail_img = None
            self.thumb_label.configure(image="", text=placeholder)
            return

        pil_img = Image.open(BytesIO(raw_bytes)).convert("RGB")
        pil_img.thumbnail(THUMB_SIZE, Image.Resampling.LANCZOS)

        self.thumbnail_img = ctk.CTkImage(
            light_image=pil_img,
            dark_image=pil_img,
            size=pil_img.size,
        )
        self.thumb_label.configure(image=self.thumbnail_img, text="")

    def _append_log(self, message: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert("end", message + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    @staticmethod
    def _parse_percent(text: str) -> float | None:
        match = re.search(r"(\d{1,3}(?:\.\d+)?)%", text)
        if not match:
            return None
        val = float(match.group(1))
        return max(0.0, min(1.0, val / 100.0))

    def _download_single(
        self,
        target_url: str,
        fmt: str,
        out_dir: str,
        item_index: int = 1,
        item_total: int = 1,
        item_label: str = "",
    ) -> Path:
        prefix = f"[{item_index}/{item_total}] " if item_total > 1 else ""

        def item_hook_log(msg: str) -> None:
            pct = self._parse_percent(msg)
            if pct is not None:
                overall = ((item_index - 1) + pct) / item_total
                self._enqueue(
                    "progress",
                    {
                        "ratio": overall,
                        "status": f"{prefix}{item_label} ({pct * 100:.1f}%)",
                    },
                )
            elif "변환 중" in msg or "병합 중" in msg:
                overall = ((item_index - 1) + 0.95) / item_total
                self._enqueue(
                    "progress",
                    {
                        "ratio": overall,
                        "status": f"{prefix}{msg}",
                    },
                )

        if fmt == "mp3":
            return self.downloader.download_mp3(
                url=target_url,
                output_dir=out_dir,
                on_log=item_hook_log,
                noplaylist=True,
            )
        if fmt == "mp4":
            return self.downloader.download_mp4(
                url=target_url,
                output_dir=out_dir,
                on_log=item_hook_log,
                noplaylist=True,
            )
        raise ValueError(f"지원하지 않는 포맷입니다: {fmt}")

    def _worker_task(self, url: str, fmt: str, out_dir: str) -> None:
        try:
            self._enqueue("progress", {"ratio": 0.0, "status": "다운로드 준비 중..."})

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

            playlist_items = self.downloader.extract_playlist_items(info) if is_pl else []
            if playlist_items:
                self._enqueue("thumb_bytes", None)
                pl_title = info.get("title") or info.get("playlist_title") or "재생목록"
                total = len(playlist_items)
                summary = self._format_playlist_summary(info, playlist_items)
                self._enqueue("info_text", summary)
                self._enqueue("log", f"재생목록 시작: {pl_title} ({total}개, {fmt.upper()})")

                last_dir: Path | None = None
                success_count = 0

                for idx, (item_url, item_title) in enumerate(playlist_items, start=1):
                    self._enqueue(
                        "progress",
                        {
                            "ratio": (idx - 1) / total,
                            "status": f"[{idx}/{total}] {item_title} 준비 중",
                        },
                    )
                    try:
                        last_dir = self._download_single(
                            target_url=item_url,
                            fmt=fmt,
                            out_dir=out_dir,
                            item_index=idx,
                            item_total=total,
                            item_label=item_title,
                        )
                        success_count += 1
                        self._enqueue("log", f"완료 [{idx}/{total}]: {item_title}")
                    except Exception as item_exc:
                        self._enqueue("log", f"실패 [{idx}/{total}]: {item_title} ({item_exc})")

                if last_dir:
                    self._enqueue("completed_dir", last_dir)
                self._enqueue(
                    "progress",
                    {"ratio": 1.0, "status": f"완료 ({success_count}/{total}개)"},
                )
                self._enqueue("log", f"재생목록 완료: {success_count}/{total}개 저장됨")
            else:
                single_title = info.get("title") or url
                self._enqueue("info_text", single_title)
                thumb_url = self.downloader.extract_thumbnail_url(info)
                self._enqueue("thumb_bytes", self._fetch_thumbnail_bytes(thumb_url))
                self._enqueue("log", f"다운로드 시작 ({fmt.upper()}): {single_title}")

                completed_dir = self._download_single(
                    target_url=url,
                    fmt=fmt,
                    out_dir=out_dir,
                    item_index=1,
                    item_total=1,
                    item_label=single_title,
                )
                self._enqueue("completed_dir", completed_dir)
                self._enqueue("progress", {"ratio": 1.0, "status": "다운로드 완료"})
                self._enqueue("log", f"완료: {single_title}")

        except Exception as exc:
            self._enqueue("progress", {"ratio": 0.0, "status": "오류 발생"})
            self._enqueue("log", f"오류: {exc}")
        finally:
            self._enqueue("finished", None)

    def _on_start(self) -> None:
        if self.is_downloading:
            return

        if self._preview_after_id:
            self.after_cancel(self._preview_after_id)
            self._preview_after_id = None

        url = self.url_entry.get().strip()
        fmt = self.format_var.get()
        out_dir = self.folder_var.get().strip()

        if not url:
            self._append_log("유튜브 URL을 입력해 주세요.")
            return

        if not out_dir:
            self._append_log("저장 폴더를 지정해 주세요.")
            return

        self.is_downloading = True
        self.last_completed_dir = None
        self.progress_bar.set(0.0)
        self.progress_status_label.configure(text="다운로드 준비 중...")
        self.clear_url_btn.configure(state="disabled")
        self.start_btn.configure(state="disabled", text="진행 중")

        threading.Thread(
            target=self._worker_task,
            args=(url, fmt, out_dir),
            daemon=True,
        ).start()


if __name__ == "__main__":
    media_downloader = MediaDownloader(
        ffmpeg_location=FFMPEG_LOCATION,
        audio_quality=QualityLevel.HIGH,
        video_quality=QualityLevel.HIGH,
    )
    app = DownloaderUI(downloader=media_downloader)
    app.mainloop()
