from pathlib import Path
import threading
import time
from typing import Any, Callable
import yt_dlp

from locale_manager import LocaleManager

LogCallback = Callable[[str], None]

TEMP_SUFFIXES = (".part", ".ytdl", ".tmp", ".temp")


class DownloadCancelledError(Exception):
    """사용자 종료 요청으로 다운로드가 중단되었음을 나타내는 예외."""


def check_cancelled(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise DownloadCancelledError("Download cancelled by user.")


def emit_log(on_log: LogCallback | None, message: str) -> None:
    if on_log:
        on_log(message)


def prepare_output_dir(output_dir: str | Path) -> Path:
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    return out_path


def snapshot_directory_files(directory: Path) -> set[Path]:
    if not directory.exists():
        return set()
    try:
        return {p.resolve() for p in directory.iterdir() if p.is_file()}
    except OSError:
        return set()


def cleanup_partial_downloads(
    output_dir: str | Path,
    before_files: set[Path] | None = None,
    completed_paths: set[Path] | None = None,
    retries: int = 12,
    delay_sec: float = 0.15,
) -> list[Path]:
    """중단 시점에 생성된 미완성/임시 다운로드 파일만 선별 삭제."""
    out_path = Path(output_dir)
    if not out_path.exists():
        return []

    prior = before_files or set()
    completed = {p.resolve() for p in (completed_paths or set()) if p}
    removed: list[Path] = []

    try:
        candidates = [p for p in out_path.iterdir() if p.is_file()]
    except OSError:
        return []

    for file_path in candidates:
        resolved = file_path.resolve()
        if resolved in completed:
            continue

        name_lower = file_path.name.lower()
        is_part_or_temp = (
            ".part" in name_lower
            or any(name_lower.endswith(ext) for ext in TEMP_SUFFIXES)
        )
        is_newly_created = resolved not in prior

        if not (is_part_or_temp or is_newly_created):
            continue

        for attempt in range(retries):
            try:
                if file_path.exists():
                    file_path.unlink()
                    removed.append(resolved)
                break
            except OSError:
                if attempt + 1 < retries:
                    time.sleep(delay_sec)

    return removed


def fetch_video_info(
    url: str,
    ffmpeg_location: str | None = None,
    noplaylist: bool = True,
    extract_flat: bool | str = False,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    check_cancelled(cancel_event)
    opts: dict[str, Any] = {
        "noplaylist": noplaylist,
        "extract_flat": extract_flat,
        "quiet": True,
        "no_warnings": True,
    }
    if ffmpeg_location:
        opts["ffmpeg_location"] = ffmpeg_location

    with yt_dlp.YoutubeDL(opts) as ydl:
        check_cancelled(cancel_event)
        info = ydl.extract_info(url, download=False)
        check_cancelled(cancel_event)
        return info or {}


def make_progress_hook(
    downloading_key: str,
    finished_key: str,
    on_log: LogCallback | None = None,
    locale: LocaleManager | None = None,
    cancel_event: threading.Event | None = None,
) -> Callable[[dict], None]:
    def hook(d: dict) -> None:
        check_cancelled(cancel_event)
        status = d.get("status")
        if status == "downloading":
            pct = d.get("_percent_str", "").strip()
            speed = d.get("_speed_str", "").strip()
            prefix = locale.t(downloading_key) if locale else downloading_key
            emit_log(on_log, f"{prefix} {pct} ({speed})")
        elif status == "finished":
            done_msg = locale.t(finished_key) if locale else finished_key
            emit_log(on_log, done_msg)

    return hook


def build_base_ydl_opts(
    out_path: Path,
    progress_hook: Callable[[dict], None],
    ffmpeg_location: str | None = None,
) -> dict:
    opts: dict = {
        "outtmpl": str(out_path / "%(title)s [%(id)s].%(ext)s"),
        "progress_hooks": [progress_hook],
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
    }
    if ffmpeg_location:
        opts["ffmpeg_location"] = ffmpeg_location
    return opts


def run_yt_dlp(
    url: str,
    ydl_opts: dict,
    cancel_event: threading.Event | None = None,
) -> None:
    check_cancelled(cancel_event)
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        check_cancelled(cancel_event)
        ydl.extract_info(url, download=True)
        check_cancelled(cancel_event)
