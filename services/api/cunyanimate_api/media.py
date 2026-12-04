"""Private media directory layout (CA-403).

    media/videos/<video_id>/   published files, the predictable final location
    media/staging/<video_id>/  copies being validated and moved into place
    media/work/<job_id>/       isolated per-job worker workspace

Only database rows decide which video directories are valid. Paths stored in
the database are relative to the media directory and never come from a client.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from .config import AppConfig


class MediaPaths:
    def __init__(self, config: AppConfig) -> None:
        self.root = config.media_dir
        self.videos = self.root / "videos"
        self.staging = self.root / "staging"
        self.work = self.root / "work"

    def ensure(self) -> None:
        for path in (self.root, self.videos, self.staging, self.work):
            path.mkdir(mode=0o700, parents=True, exist_ok=True)

    def relative(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def resolve_inside_videos(self, relative: str) -> Path | None:
        """Resolve a stored relative path, or None if it leaves the videos directory."""
        candidate = (self.root / relative).resolve()
        try:
            candidate.relative_to(self.videos.resolve())
        except ValueError:
            return None
        return candidate


def remove_tree(path: Path) -> None:
    """Remove a directory tree. A missing path is fine; other failures raise OSError."""
    if os.path.lexists(path):
        shutil.rmtree(path)


def clear_children(path: Path) -> int:
    count = 0
    if path.is_dir():
        for child in path.iterdir():
            remove_tree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
            count += 1
    return count
