from pathlib import Path
from typing import Any, Callable
import yt_dlp

from locale_manager import LocaleManager

LogCallback = Callable[[str], None]


def emit_log(on_log: LogCallback | None, message: str) -> None:
    if on_log:
        on_log(message)


def prepare_output_dir(output_dir: str | Path) -> Path:
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    return out_path


def fetch_video_info(
    url: str,
    ffmpeg_location: str | None = None,
    noplaylist: bool = True,
    extract_flat: bool | str = False,
) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "noplaylist": noplaylist,
        "extract_flat": extract_flat,
        "quiet": True,
        "no_warnings": True,
    }
    if ffmpeg_location:
        opts["ffmpeg_location"] = ffmpeg_location

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        return info or {}


def make_progress_hook(
    downloading_key: str,
    finished_key: str,
    on_log: LogCallback | None = None,
    locale: LocaleManager | None = None,
) -> Callable[[dict], None]:
    def hook(d: dict) -> None:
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


def run_yt_dlp(url: str, ydl_opts: dict) -> None:
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.extract_info(url, download=True)
