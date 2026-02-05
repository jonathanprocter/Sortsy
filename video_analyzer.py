"""Video metadata analyzer using ffprobe subprocess."""

import json
import shutil
import subprocess

from logger_setup import get_logger
from models import FileInfo

log = get_logger("video_analyzer")


class VideoAnalyzer:
    """Extract video metadata via ffprobe (must be on PATH)."""

    def __init__(self):
        self._ffprobe = shutil.which("ffprobe")
        if self._ffprobe:
            log.debug("ffprobe found at %s", self._ffprobe)
        else:
            log.debug("ffprobe not found; video analysis will be limited")

    def analyze(self, file_info: FileInfo) -> FileInfo:
        """Analyze a video file and populate file_info.metadata."""
        if not self._ffprobe:
            log.debug("Skipping video analysis for %s (no ffprobe)", file_info.name)
            return file_info

        try:
            probe = self._run_ffprobe(file_info.path)
            if probe:
                self._parse_probe(probe, file_info)
        except Exception as exc:
            log.warning("Video analysis failed for %s: %s", file_info.name, exc)

        return file_info

    def _run_ffprobe(self, path) -> dict | None:
        """Run ffprobe and return parsed JSON output."""
        cmd = [
            self._ffprobe,
            "-v", "quiet",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            str(path),
        ]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=30
            )
            if proc.returncode != 0:
                log.debug("ffprobe exited %d for %s", proc.returncode, path)
                return None
            return json.loads(proc.stdout)
        except subprocess.TimeoutExpired:
            log.warning("ffprobe timed out for %s", path)
            return None
        except json.JSONDecodeError:
            log.warning("ffprobe produced invalid JSON for %s", path)
            return None

    @staticmethod
    def _parse_probe(probe: dict, file_info: FileInfo) -> None:
        """Extract relevant fields from ffprobe JSON."""
        fmt = probe.get("format", {})
        streams = probe.get("streams", [])

        # Duration
        duration = fmt.get("duration")
        if duration:
            dur_float = float(duration)
            file_info.metadata["duration"] = round(dur_float, 2)
            file_info.metadata["duration_formatted"] = _format_duration(dur_float)

        # Format name
        file_info.metadata["format_name"] = fmt.get("format_long_name", fmt.get("format_name", ""))

        # Bit rate
        bit_rate = fmt.get("bit_rate")
        if bit_rate:
            file_info.metadata["bit_rate"] = int(bit_rate)
            file_info.metadata["bit_rate_formatted"] = f"{int(bit_rate) / 1000:.0f} kbps"

        # Stream analysis
        video_stream = None
        audio_stream = None
        for stream in streams:
            codec_type = stream.get("codec_type")
            if codec_type == "video" and video_stream is None:
                video_stream = stream
            elif codec_type == "audio" and audio_stream is None:
                audio_stream = stream

        if video_stream:
            w = video_stream.get("width", 0)
            h = video_stream.get("height", 0)
            file_info.metadata["width"] = w
            file_info.metadata["height"] = h
            file_info.metadata["resolution"] = f"{w}x{h}" if w and h else ""
            file_info.metadata["video_codec"] = video_stream.get("codec_name", "")

            # Frame rate
            r_frame_rate = video_stream.get("r_frame_rate", "")
            if r_frame_rate and "/" in r_frame_rate:
                num, den = r_frame_rate.split("/")
                try:
                    fps = int(num) / int(den) if int(den) else 0
                    file_info.metadata["fps"] = round(fps, 2)
                except (ValueError, ZeroDivisionError):
                    pass

        if audio_stream:
            file_info.metadata["audio_codec"] = audio_stream.get("codec_name", "")
            sr = audio_stream.get("sample_rate")
            if sr:
                file_info.metadata["sample_rate"] = int(sr)
            ch = audio_stream.get("channels")
            if ch:
                file_info.metadata["audio_channels"] = ch

        log.debug(
            "Video: %s – %s %s",
            file_info.name,
            file_info.metadata.get("resolution", "?"),
            file_info.metadata.get("duration_formatted", "?"),
        )


def _format_duration(seconds: float) -> str:
    """Format seconds as HH:MM:SS."""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"
