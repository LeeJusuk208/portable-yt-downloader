from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog
from urllib.request import Request, urlopen
from io import BytesIO
import os
import customtkinter as ctk
from PIL import Image
from downloader import MediaDownloader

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
        self.geometry("760x410")
        self.minsize(640, 340)

        ctk.set_appearance_mode("System")
        ctk.set_default_color_theme("blue")

        self.format_var = tk.StringVar(value="mp3")
        self.folder_var = tk.StringVar(value=DEFAULT_OUTPUT_DIR)
        self.thumbnail_img: ctk.CTkImage | None = None
        self.last_completed_dir: Path | None = None

        icon_path = ASSETS_DIR / "app_icon.ico"
        if icon_path.exists():
            self.iconbitmap(str(icon_path))

        self._build_layout()

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        # 1. URL 입력 영역 + 우측 다운로드 버튼
        url_frame = ctk.CTkFrame(self, fg_color="transparent")
        url_frame.grid(row=0, column=0, padx=16, pady=(16, 8), sticky="ew")
        url_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(url_frame, text="유튜브 URL", width=72, anchor="w").grid(
            row=0, column=0, padx=(0, 8)
        )
        self.url_entry = ctk.CTkEntry(
            url_frame,
            height=ACTION_BTN_HEIGHT,
            placeholder_text="https://www.youtube.com/watch?v=...",
        )
        self.url_entry.grid(row=0, column=1, padx=(0, 8), sticky="ew")

        self.start_btn = ctk.CTkButton(
            url_frame,
            text="다운로드",
            width=ACTION_BTN_WIDTH,
            height=ACTION_BTN_HEIGHT,
            command=self._on_start,
        )
        self.start_btn.grid(row=0, column=2)

        # 2. 포맷 선택 영역
        opt_frame = ctk.CTkFrame(self, fg_color="transparent")
        opt_frame.grid(row=1, column=0, padx=16, pady=8, sticky="ew")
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
        folder_frame.grid(row=2, column=0, padx=16, pady=8, sticky="ew")
        folder_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(folder_frame, text="저장 폴더", width=72, anchor="w").grid(
            row=0, column=0, padx=(0, 8)
        )
        self.folder_entry = ctk.CTkEntry(
            folder_frame,
            height=ACTION_BTN_HEIGHT,
            textvariable=self.folder_var,
        )
        self.folder_entry.grid(row=0, column=1, padx=(0, 8), sticky="ew")
        ctk.CTkButton(
            folder_frame,
            text="폴더 선택",
            width=ACTION_BTN_WIDTH,
            height=ACTION_BTN_HEIGHT,
            command=self._select_folder,
        ).grid(row=0, column=2)

        # 4. 다운로드 상태 출력부 (썸네일/제목 카드 + 로그 + 완료 후 폴더 열기)
        status_frame = ctk.CTkFrame(self, fg_color="transparent")
        status_frame.grid(row=3, column=0, padx=16, pady=(8, 16), sticky="nsew")
        status_frame.grid_columnconfigure(1, weight=1)
        status_frame.grid_rowconfigure(0, weight=1)

        preview_card = ctk.CTkFrame(status_frame, width=196)
        preview_card.grid(row=0, column=0, padx=(0, 12), sticky="ns")
        preview_card.grid_propagate(False)

        self.thumb_label = ctk.CTkLabel(
            preview_card,
            text="썸네일 없음",
            width=THUMB_SIZE[0],
            height=THUMB_SIZE[1],
        )
        self.thumb_label.pack(padx=14, pady=(14, 8))

        self.video_title_label = ctk.CTkLabel(
            preview_card,
            text="대기 중인 영상 없음",
            wraplength=168,
            justify="left",
            anchor="nw",
        )
        self.video_title_label.pack(fill="both", expand=True, padx=14, pady=(0, 8))

        self.open_folder_btn = ctk.CTkButton(
            preview_card,
            text="폴더 열기",
            height=ACTION_BTN_HEIGHT,
            state="disabled",
            command=self._open_completed_folder,
        )
        self.open_folder_btn.pack(fill="x", padx=14, pady=(0, 14))

        self.log_box = ctk.CTkTextbox(status_frame, state="disabled")
        self.log_box.grid(row=0, column=1, sticky="nsew")

    def _select_folder(self) -> None:
        selected = filedialog.askdirectory(initialdir=self.folder_var.get())
        if selected:
            self.folder_var.set(selected)
            self._append_log(f"저장 폴더 변경: {selected}")

    def _open_completed_folder(self) -> None:
        target = self.last_completed_dir or Path(self.folder_var.get().strip())
        if target and target.exists():
            os.startfile(target)
        else:
            self._append_log("[안내] 열 수 있는 저장 폴더를 찾지 못했습니다.")

    def _load_thumbnail(self, thumb_url: str | None) -> None:
        if not thumb_url:
            self.thumbnail_img = None
            self.thumb_label.configure(image=None, text="썸네일 없음")
            return

        req = Request(thumb_url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=10) as resp:
            raw_bytes = resp.read()

        pil_img = Image.open(BytesIO(raw_bytes)).convert("RGB")
        pil_img.thumbnail(THUMB_SIZE, Image.Resampling.LANCZOS)

        self.thumbnail_img = ctk.CTkImage(
            light_image=pil_img,
            dark_image=pil_img,
            size=pil_img.size,
        )
        self.thumb_label.configure(image=self.thumbnail_img, text="")

    def _update_video_preview(self, url: str) -> None:
        self.video_title_label.configure(text="영상 정보 불러오는 중...")
        self.update_idletasks()

        try:
            info = self.downloader.get_video_info(url)
            title = info.get("title") or "제목 확인 불가"
            thumb_url = info.get("thumbnail")
            self.video_title_label.configure(text=title)
            self._load_thumbnail(thumb_url)
        except Exception as exc:
            self.video_title_label.configure(text="정보 조회 실패")
            self._append_log(f"[안내] 썸네일/제목 조회 실패: {exc}")

    def _append_log(self, message: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert("end", message + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
        self.update_idletasks()

    def _on_start(self) -> None:
        url = self.url_entry.get().strip()
        fmt = self.format_var.get()
        out_dir = self.folder_var.get().strip()

        if not url:
            self._append_log("[안내] 유튜브 URL을 입력해 주세요.")
            return

        if not out_dir:
            self._append_log("[안내] 저장 폴더를 지정해 주세요.")
            return

        self.last_completed_dir = None
        self.open_folder_btn.configure(state="disabled")
        self.start_btn.configure(state="disabled", text="진행 중")
        self.update()

        try:
            self._update_video_preview(url)
            if fmt == "mp3":
                completed_dir = self.downloader.download_mp3(
                    url=url,
                    output_dir=out_dir,
                    on_log=self._append_log,
                )
            elif fmt == "mp4":
                completed_dir = self.downloader.download_mp4(
                    url=url,
                    output_dir=out_dir,
                    on_log=self._append_log,
                )
            else:
                raise ValueError(f"지원하지 않는 포맷입니다: {fmt}")

            self.last_completed_dir = completed_dir
            self.open_folder_btn.configure(state="normal")
        except Exception as exc:
            self._append_log(f"[오류] {exc}")
        finally:
            self.start_btn.configure(state="normal", text="다운로드")


if __name__ == "__main__":
    media_downloader = MediaDownloader(
        ffmpeg_location=FFMPEG_LOCATION,
        mp3_quality="192",
    )
    app = DownloaderUI(downloader=media_downloader)
    app.mainloop()