"""Shared fixtures. Audio fixtures are generated with FFmpeg (no binary files in git).

An autouse guard blocks all real network connections, so no test can make a
live API call even by mistake.
"""

from __future__ import annotations

import shutil
import socket
import subprocess
from pathlib import Path

import pytest

from notepilot.config import Settings

FFMPEG = shutil.which("ffmpeg")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def _blocked(*args, **kwargs):
        raise RuntimeError("Network access is blocked in tests")

    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(socket.socket, "connect", _blocked)


def _ffmpeg(*args: str) -> None:
    if not FFMPEG:
        pytest.skip("ffmpeg not installed")
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="session")
def media_dir(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("media")
    # 3 s stereo 44.1 kHz tone, WAV
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=3:sample_rate=44100",
            "-ac", "2", str(d / "tone.wav"))
    # 4 s different tone, MP3
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=660:duration=4", "-c:a", "libmp3lame", str(d / "tone.mp3"))
    # 2 s MP4 with video + audio
    _ffmpeg("-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=300:duration=2",
            "-shortest", "-c:v", "mpeg4", "-c:a", "aac", str(d / "clip.mp4"))
    # 2 s MP4 with video only
    _ffmpeg("-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=2", "-c:v", "mpeg4",
            str(d / "video_only.mp4"))
    # 60 s of noise (for upload-size tests)
    _ffmpeg("-f", "lavfi", "-i", "anoisesrc=duration=60:color=white:seed=7", str(d / "noise60.wav"))
    (d / "corrupt.mp3").write_bytes(b"ID3" + bytes(range(256)) * 40)
    (d / "empty.wav").write_bytes(b"")
    (d / "notes.txt").write_text("not audio", encoding="utf-8")
    return d


@pytest.fixture()
def settings(tmp_path) -> Settings:
    return Settings(data_dir=tmp_path / "data", models_dir=tmp_path / "models")
