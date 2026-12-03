from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from download_util import (
    LogCallback,
    build_base_ydl_opts,
    emit_log,
    fetch_video_info,
    make_progress_hook,
    prepare_output_dir,
    run_yt_dlp,
)
from locale_manager import LocaleManager


class QualityLevel(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass(frozen=True)
class AudioQualitySpec:
    yt_format: str
    mp3_bitrate: str


@dataclass(frozen=True)
class VideoQualitySpec:
    yt_format: str
    merge_output_format: str = "mp4"


class QualitySelector:
    """향후 상/중/하 화질·음질 정책을 한 곳에서 관리하기 위한 분리 계층."""

    @staticmethod
    def resolve_audio_spec(level: QualityLevel | str = QualityLevel.HIGH) -> AudioQualitySpec:
        normalized = QualityLevel(level)
        if normalized == QualityLevel.HIGH:
            return AudioQualitySpec(
                yt_format="bestaudio[ext=m4a]/bestaudio/best",
                mp3_bitrate="320",
            )
        if normalized == QualityLevel.MEDIUM:
            return AudioQualitySpec(
                yt_format="bestaudio/best",
                mp3_bitrate="192",
            )
        return AudioQualitySpec(
            yt_format="worstaudio/bestaudio/best",
            mp3_bitrate="128",
        )

    @staticmethod
    def resolve_video_spec(level: QualityLevel | str = QualityLevel.HIGH) -> VideoQualitySpec:
        normalized = QualityLevel(level)
        if normalized == QualityLevel.HIGH:
            return VideoQualitySpec(
                yt_format=(
                    "bestvideo[ext=mp4]+bestaudio[ext=m4a]/"
                    "bestvideo+bestaudio/"
                    "best[ext=mp4]/best"
                ),
                merge_output_format="mp4",
            )
        if normalized == QualityLevel.MEDIUM:
            return VideoQualitySpec(
                yt_format=(
                    "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/"
                    "bestvideo[height<=720]+bestaudio/"
                    "best[height<=720]/best"
                ),
                merge_output_format="mp4",
            )
        return VideoQualitySpec(
            yt_format=(
                "bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/"
                "bestvideo[height<=480]+bestaudio/"
                "best[height<=480]/worst"
            ),
            merge_output_format="mp4",
        )


class MediaDownloader:
    def __init__(
        self,
        ffmpeg_location: str | None = None,
        audio_quality: QualityLevel | str = QualityLevel.HIGH,
        video_quality: QualityLevel | str = QualityLevel.HIGH,
        quality_selector: QualitySelector | None = None,
        locale: LocaleManager | None = None,
    ) -> None:
        self.ffmpeg_location = ffmpeg_location
        self.audio_quality = QualityLevel(audio_quality)
        self.video_quality = QualityLevel(video_quality)
        self.quality_selector = quality_selector or QualitySelector()
        self.locale = locale

    def _msg(self, key: str, **kwargs: Any) -> str:
        if self.locale:
            return self.locale.t(key, **kwargs)
        return key.format(**kwargs) if kwargs else key

    def get_video_info(
        self,
        url: str,
        noplaylist: bool = True,
        extract_flat: bool | str = False,
    ) -> dict[str, Any]:
        return fetch_video_info(
            url=url,
            ffmpeg_location=self.ffmpeg_location,
            noplaylist=noplaylist,
            extract_flat=extract_flat,
        )

    def get_playlist_quick_info(self, url: str) -> dict[str, Any]:
        """재생목록 제목 및 항목 목록만 빠르게 조회."""
        return self.get_video_info(
            url=url,
            noplaylist=False,
            extract_flat="in_playlist",
        )

    @staticmethod
    def extract_thumbnail_url(info: dict[str, Any] | None) -> str | None:
        if not isinstance(info, dict):
            return None
        thumb = info.get("thumbnail")
        if isinstance(thumb, str) and thumb.strip():
            return thumb.strip()
        thumbnails = info.get("thumbnails")
        if isinstance(thumbnails, list):
            for item in reversed(thumbnails):
                if (
                    isinstance(item, dict)
                    and isinstance(item.get("url"), str)
                    and item["url"].strip()
                ):
                    return item["url"].strip()
        return None

    @staticmethod
    def is_playlist_url(url: str) -> bool:
        """개별 영상(v=...)이 아닌 순수 재생목록 URL인지 판별."""
        raw = url.strip()
        if not raw:
            return False
        parsed = urlparse(raw)
        query = parse_qs(parsed.query)
        has_list = "list" in query and bool(query["list"][0].strip())
        has_video = "v" in query and bool(query["v"][0].strip())
        path_lower = parsed.path.lower()

        if "/playlist" in path_lower:
            return True
        if has_list and not has_video:
            return True
        return False

    def extract_playlist_items(self, info: dict[str, Any]) -> list[tuple[str, str]]:
        """재생목록이면 (항목 URL, 제목) 리스트를 반환하고, 단일 영상이면 빈 리스트를 반환."""
        entries = info.get("entries")
        if not entries or not isinstance(entries, list):
            return []

        items: list[tuple[str, str]] = []
        for idx, entry in enumerate(entries, start=1):
            if not isinstance(entry, dict):
                continue
            entry_id = entry.get("id")
            raw_url = entry.get("webpage_url") or entry.get("url") or ""
            entry_url = ""

            if isinstance(raw_url, str) and raw_url.startswith("http"):
                entry_url = raw_url
            elif isinstance(entry_id, str) and entry_id.strip():
                entry_url = f"https://www.youtube.com/watch?v={entry_id.strip()}"
            elif isinstance(raw_url, str) and raw_url.strip():
                entry_url = f"https://www.youtube.com/watch?v={raw_url.strip()}"

            if entry_url:
                fallback_title = self._msg("placeholders.playlist_item_fallback", index=idx)
                title = entry.get("title") or fallback_title
                items.append((entry_url, str(title)))
        return items

    def download_mp3(
        self,
        url: str,
        output_dir: str | Path,
        on_log: LogCallback | None = None,
        quality: QualityLevel | str | None = None,
        noplaylist: bool = True,
    ) -> Path:
        target_level = QualityLevel(quality) if quality is not None else self.audio_quality
        spec = self.quality_selector.resolve_audio_spec(target_level)
        out_path = prepare_output_dir(output_dir)

        hook = make_progress_hook(
            downloading_key="progress_hooks.audio_downloading",
            finished_key="progress_hooks.audio_converting",
            on_log=on_log,
            locale=self.locale,
        )
        ydl_opts = build_base_ydl_opts(
            out_path=out_path,
            progress_hook=hook,
            ffmpeg_location=self.ffmpeg_location,
        )
        ydl_opts.update(
            {
                "format": spec.yt_format,
                "noplaylist": noplaylist,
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
            on_log,
            self._msg(
                "logs.mp3_started",
                quality=target_level.value,
                bitrate=spec.mp3_bitrate,
                url=url,
            ),
        )
        run_yt_dlp(url, ydl_opts)
        return out_path

    def download_mp4(
        self,
        url: str,
        output_dir: str | Path,
        on_log: LogCallback | None = None,
        quality: QualityLevel | str | None = None,
        noplaylist: bool = True,
    ) -> Path:
        target_level = QualityLevel(quality) if quality is not None else self.video_quality
        spec = self.quality_selector.resolve_video_spec(target_level)
        out_path = prepare_output_dir(output_dir)

        hook = make_progress_hook(
            downloading_key="progress_hooks.video_downloading",
            finished_key="progress_hooks.video_merging",
            on_log=on_log,
            locale=self.locale,
        )
        ydl_opts = build_base_ydl_opts(
            out_path=out_path,
            progress_hook=hook,
            ffmpeg_location=self.ffmpeg_location,
        )
        ydl_opts.update(
            {
                "format": spec.yt_format,
                "merge_output_format": spec.merge_output_format,
                "noplaylist": noplaylist,
            }
        )

        emit_log(
            on_log,
            self._msg("logs.mp4_started", quality=target_level.value, url=url),
        )
        run_yt_dlp(url, ydl_opts)
        return out_path
