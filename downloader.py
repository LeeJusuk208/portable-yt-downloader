from pathlib import Path
from typing import Any
from download_util import (
    LogCallback,
    build_base_ydl_opts,
    emit_log,
    fetch_video_info,
    make_progress_hook,
    prepare_output_dir,
    run_yt_dlp,
)


class MediaDownloader:
    def __init__(
        self,
        ffmpeg_location: str | None = None,
        mp3_quality: str = "192",
    ) -> None:
        self.ffmpeg_location = ffmpeg_location
        self.mp3_quality = mp3_quality

    def get_video_info(self, url: str) -> dict[str, Any]:
        return fetch_video_info(url=url, ffmpeg_location=self.ffmpeg_location)

    def download_mp3(
        self,
        url: str,
        output_dir: str | Path,
        on_log: LogCallback | None = None,
        quality: str | None = None,
    ) -> Path:
        target_quality = quality or self.mp3_quality
        out_path = prepare_output_dir(output_dir)

        hook = make_progress_hook(
            downloading_prefix="오디오 다운로드 중...",
            finished_message="오디오 다운로드 완료, MP3 변환 중...",
            on_log=on_log,
        )
        ydl_opts = build_base_ydl_opts(
            out_path=out_path,
            progress_hook=hook,
            ffmpeg_location=self.ffmpeg_location,
        )
        ydl_opts.update(
            {
                "format": "bestaudio/best",
                "postprocessors": [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": "mp3",
                        "preferredquality": target_quality,
                    }
                ],
            }
        )

        emit_log(on_log, f"[MP3] 다운로드 시작 ({target_quality}kbps): {url}")
        run_yt_dlp(url, ydl_opts)
        emit_log(on_log, "[MP3] 저장 완료!")
        return out_path

    def download_mp4(
        self,
        url: str,
        output_dir: str | Path,
        on_log: LogCallback | None = None,
    ) -> Path:
        out_path = prepare_output_dir(output_dir)

        hook = make_progress_hook(
            downloading_prefix="영상 다운로드 중...",
            finished_message="영상 다운로드 완료, MP4 병합 중...",
            on_log=on_log,
        )
        ydl_opts = build_base_ydl_opts(
            out_path=out_path,
            progress_hook=hook,
            ffmpeg_location=self.ffmpeg_location,
        )
        ydl_opts.update(
            {
                "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
                "merge_output_format": "mp4",
            }
        )

        emit_log(on_log, f"[MP4] 다운로드 시작: {url}")
        run_yt_dlp(url, ydl_opts)
        emit_log(on_log, "[MP4] 저장 완료!")
        return out_path