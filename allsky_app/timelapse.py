from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)
FRAME_NAME = re.compile(r"^allsky-(\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2})\.jpg$")
VIDEO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
VIDEO_FPS = 25


def timelapse_dates(timelapse_dir: Path) -> list[str]:
    return sorted(timelapse_versions(timelapse_dir))


def timelapse_versions(timelapse_dir: Path) -> dict[str, int]:
    if not timelapse_dir.is_dir():
        return {}
    versions: dict[str, int] = {}
    for path in timelapse_dir.glob("*.mp4"):
        if VIDEO_DATE.fullmatch(path.stem) is None:
            continue
        try:
            if path.is_file():
                versions[path.stem] = path.stat().st_mtime_ns
        except OSError:
            logger.exception("Could not inspect timelapse %s", path)
    return versions


def generate_timelapse(image_dir: Path, night: date) -> tuple[Path, int]:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise FileNotFoundError("ffmpeg is not installed or is not available on PATH")

    start = datetime.combine(night, time(12))
    end = datetime.combine(night + timedelta(days=1), time(12))
    frames: list[tuple[datetime, Path]] = []
    if image_dir.is_dir():
        for path in image_dir.glob("allsky-*.jpg"):
            match = FRAME_NAME.fullmatch(path.name)
            if match is None or path.is_symlink() or not path.is_file():
                continue
            captured_at = datetime.strptime(match.group(1), "%Y-%m-%d-%H-%M-%S")
            if start <= captured_at < end:
                frames.append((captured_at, path.resolve()))
    frames.sort(key=lambda item: (item[0], item[1].name))
    if not frames:
        raise ValueError(f"No saved JPEG images found for the night of {night.isoformat()}")

    timelapse_dir = image_dir / "timelapses"
    timelapse_dir.mkdir(parents=True, exist_ok=True)
    output = timelapse_dir / f"{night.isoformat()}.mp4"
    manifest_name: str | None = None
    temp_output_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=timelapse_dir,
            prefix=".frames-",
            suffix=".txt",
            delete=False,
        ) as manifest:
            manifest_name = manifest.name
            for _, path in frames:
                escaped_path = str(path).replace("\\", "\\\\").replace("'", "'\\''")
                manifest.write(f"file '{escaped_path}'\n")

        with tempfile.NamedTemporaryFile(
            dir=timelapse_dir,
            prefix=f".{night.isoformat()}-",
            suffix=".mp4",
            delete=False,
        ) as temp_output:
            temp_output_name = temp_output.name

        result = subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                manifest_name,
                "-an",
                "-vf",
                "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-r",
                str(VIDEO_FPS),
                "-movflags",
                "+faststart",
                temp_output_name,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            detail = result.stderr.strip()[-2000:] or "No error details from ffmpeg"
            raise RuntimeError(f"ffmpeg failed: {detail}")
        if not Path(temp_output_name).is_file() or Path(temp_output_name).stat().st_size == 0:
            raise RuntimeError("ffmpeg completed without creating a video")
        os.replace(temp_output_name, output)
        temp_output_name = None
        return output, len(frames)
    finally:
        for temp_name in (manifest_name, temp_output_name):
            if temp_name is not None:
                try:
                    os.unlink(temp_name)
                except FileNotFoundError:
                    pass


class TimelapseGenerator:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._status: dict[str, Any] = {
            "phase": "idle",
            "date": None,
            "frame_count": None,
            "video": None,
            "error": None,
        }

    def start(self, night: date, image_dir: Path) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise RuntimeError("A timelapse is already being generated")
            self._status = {
                "phase": "generating",
                "date": night.isoformat(),
                "frame_count": None,
                "video": None,
                "error": None,
            }
            self._thread = threading.Thread(
                target=self._generate,
                args=(night, image_dir.expanduser()),
                name="timelapse-generator",
                daemon=True,
            )
            self._thread.start()

    def status(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._status)

    def _generate(self, night: date, image_dir: Path) -> None:
        try:
            output, frame_count = generate_timelapse(image_dir, night)
            with self._lock:
                self._status.update(
                    phase="complete",
                    frame_count=frame_count,
                    video=output.name,
                )
            logger.info("Generated timelapse %s from %d frames", output, frame_count)
        except (OSError, RuntimeError, ValueError) as exc:
            logger.exception("Could not generate timelapse for %s", night)
            with self._lock:
                self._status.update(phase="error", error=str(exc))
