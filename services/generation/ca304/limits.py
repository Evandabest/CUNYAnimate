"""Attempt storage and stage deadlines."""

from dataclasses import dataclass
import math
import os
from pathlib import Path
import stat
from time import monotonic


@dataclass(frozen=True)
class WorkerLimits:
    workspace_bytes: int = 256 * 1024 * 1024
    synthesis_seconds: float = 120
    render_seconds: float = 180
    validation_seconds: float = 60

    def __post_init__(self):
        if type(self.workspace_bytes) is not int or self.workspace_bytes <= 0:
            raise ValueError("Workspace byte limit must be a positive integer.")
        for duration in (self.synthesis_seconds, self.render_seconds, self.validation_seconds):
            if not math.isfinite(duration) or duration <= 0:
                raise ValueError("Stage limits must be finite and positive.")


def stage_checkpoint(checkpoint, seconds, stage):
    deadline = monotonic() + seconds

    def check():
        checkpoint()
        if monotonic() >= deadline:
            raise RuntimeError(f"{stage} timed out.")

    return check


def check_storage(workspace, max_bytes, *, dependency_link=None, allow_internal_links=False):
    total = 0
    pending = [workspace]
    while pending:
        try:
            directory = os.scandir(pending.pop())
        except FileNotFoundError:
            continue
        with directory as entries:
            for entry in entries:
                try:
                    info = entry.stat(follow_symlinks=False)
                except FileNotFoundError:
                    # The renderer can remove scratch files during a scan.
                    continue
                mode = info.st_mode
                if stat.S_ISDIR(mode):
                    pending.append(Path(entry.path))
                elif stat.S_ISREG(mode) and info.st_nlink == 1:
                    total += info.st_size
                    if total > max_bytes:
                        raise RuntimeError("Worker workspace exceeded its storage limit.")
                elif stat.S_ISLNK(mode):
                    path = Path(entry.path)
                    if path != dependency_link and not (
                        allow_internal_links and path.resolve().is_relative_to(workspace)
                    ):
                        raise RuntimeError("Worker workspace contains an unsafe link.")
                elif not (allow_internal_links and stat.S_ISSOCK(mode)):
                    raise RuntimeError("Worker workspace contains an unsafe file.")
