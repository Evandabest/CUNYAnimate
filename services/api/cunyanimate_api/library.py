"""Published video library: list, get, media resolution and recoverable delete (CA-403).

Deletion is two-phase so a failure is recoverable: the row is first marked
'deleting' (hidden from every read), then the files go, then the row goes.
Retrying DELETE or restarting the service finishes a partial deletion.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import media
from .config import AppConfig
from .db import connect
from .errors import ServiceError

CONTRACT_VERSION = "1.0.0"
_COLUMNS = (
    "video_id, job_id, course_id, duration_seconds, sources_json, created_at, "
    "video_path, captions_path, title, question"
)
MAX_TITLE_CHARS = 120


def default_title(question: str | None) -> str:
    """A lesson's first title: its question on one line, trimmed to the title limit."""
    text = " ".join((question or "").split()) or "Untitled lesson"
    return text if len(text) <= MAX_TITLE_CHARS else text[: MAX_TITLE_CHARS - 1].rstrip() + "…"


def _not_found() -> ServiceError:
    return ServiceError(404, "video_not_found", "Video not found.")


def _entry(row) -> dict:
    video_id, job_id, course_id, duration, sources_json, created_at, _video, captions, title, question = row
    return {
        "contract_version": CONTRACT_VERSION,
        "video_id": video_id,
        "job_id": job_id,
        "course_id": course_id,
        "duration_seconds": duration,
        "created_at": created_at,
        "title": title or default_title(question),
        "question": question or "",
        "sources": json.loads(sources_json),
        "captions_format": captions.rsplit(".", 1)[-1],
        "media": {
            "video": f"/v1/videos/{video_id}/media/video",
            "captions": f"/v1/videos/{video_id}/media/captions",
        },
    }


class Library:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.paths = media.MediaPaths(config)
        self._remove_tree = media.remove_tree  # replaceable in tests to simulate failures

    def _open(self):
        conn = connect(self.config.db_path)
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def list(self, account_id: str) -> list[dict]:
        conn = self._open()
        try:
            rows = conn.execute(
                f"SELECT {_COLUMNS} FROM videos WHERE account_id = ? AND deletion_state = 'active' "
                "ORDER BY created_at DESC, video_id",
                (account_id,),
            ).fetchall()
        finally:
            conn.close()
        return [_entry(r) for r in rows]

    def _row(self, account_id: str, video_id: str):
        conn = self._open()
        try:
            row = conn.execute(
                f"SELECT {_COLUMNS} FROM videos WHERE video_id = ? AND account_id = ? "
                "AND deletion_state = 'active'",
                (video_id, account_id),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            raise _not_found()
        return row

    def get(self, account_id: str, video_id: str) -> dict:
        """One lesson, with its scenes timed against the video and the pages each scene cites (CA-710)."""
        row = self._row(account_id, video_id)
        entry = _entry(row)
        entry["scenes"] = self._scenes(account_id, video_id, entry["sources"])
        return entry

    def _scenes(self, account_id: str, video_id: str, sources: list[dict]) -> list[dict]:
        conn = self._open()
        try:
            found = conn.execute(
                "SELECT source_path FROM videos WHERE video_id = ? AND account_id = ?", (video_id, account_id),
            ).fetchone()
        finally:
            conn.close()
        path = self.paths.resolve_inside_videos(found[0]) if found else None
        try:
            manifest = json.loads(path.read_text(encoding="utf-8")) if path and path.is_file() else {}
            rate = manifest.get("sample_rate")
            cited = manifest.get("sources", {})
            links = {source["document_id"]: source.get("origin_link") for source in sources}
            scenes = []
            for scene in manifest.get("scenes", []):
                pages = []
                for source_id in scene.get("citation_ids", []):
                    source = cited.get(source_id)
                    if isinstance(source, dict) and isinstance(source.get("page"), int):
                        page = {"document_id": str(source["document_id"]), "page": source["page"],
                                "origin_link": links.get(str(source["document_id"]))}
                        if page not in pages:
                            pages.append(page)
                scenes.append({
                    "id": str(scene["id"]),
                    "start_seconds": round(scene["start_sample"] / rate, 3),
                    "end_seconds": round(scene["end_sample"] / rate, 3),
                    "sources": sorted(pages, key=lambda item: (item["document_id"], item["page"])),
                })
            return scenes
        except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError):
            return []  # an older or partial manifest: the lesson still plays, without the timed sources

    def rename(self, account_id: str, video_id: str, body: object) -> dict:
        """CA-708: set a lesson's title. The body is exactly {contract_version, title}."""
        if (not isinstance(body, dict) or set(body) != {"contract_version", "title"}
                or body["contract_version"] != CONTRACT_VERSION or not isinstance(body["title"], str)):
            raise ServiceError(400, "invalid_request", "Send a title for the lesson.")
        title = " ".join(body["title"].split())
        if not title or len(title) > MAX_TITLE_CHARS:
            raise ServiceError(400, "invalid_request", f"Use a title of 1 to {MAX_TITLE_CHARS} characters.")
        conn = self._open()
        try:
            changed = conn.execute(
                "UPDATE videos SET title = ? WHERE video_id = ? AND account_id = ? AND deletion_state = 'active'",
                (title, video_id, account_id),
            ).rowcount
        finally:
            conn.close()
        if changed != 1:
            raise _not_found()
        return self.get(account_id, video_id)

    def media_file(self, account_id: str, video_id: str, kind: str) -> tuple[Path, str]:
        """Resolve a database ID to a file inside the private media directory."""
        if kind not in ("video", "captions"):
            raise _not_found()
        row = self._row(account_id, video_id)
        relative = row[6] if kind == "video" else row[7]
        path = self.paths.resolve_inside_videos(relative)
        if path is None or not path.is_file():
            raise _not_found()
        if kind == "video":
            return path, "video/mp4"
        return path, "text/vtt" if path.suffix == ".vtt" else "application/x-subrip"

    def delete(self, account_id: str, video_id: str) -> dict:
        conn = self._open()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                found = conn.execute(
                    "SELECT 1 FROM videos WHERE video_id = ? AND account_id = ?", (video_id, account_id)
                ).fetchone()
                if found is None:
                    raise _not_found()
                conn.execute("UPDATE videos SET deletion_state = 'deleting' WHERE video_id = ?", (video_id,))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        finally:
            conn.close()
        self.finish_delete(video_id)
        return {"contract_version": CONTRACT_VERSION, "video_id": video_id, "deleted": True}

    def finish_delete(self, video_id: str) -> None:
        try:
            self._remove_tree(self.paths.videos / video_id)
        except OSError:
            raise ServiceError(
                500, "delete_incomplete", "The video was not fully deleted. Try again."
            ) from None
        conn = self._open()
        try:
            conn.execute("DELETE FROM videos WHERE video_id = ? AND deletion_state = 'deleting'", (video_id,))
        finally:
            conn.close()

    def reconcile(self) -> dict:
        """Startup policy for videos. Returns counts only."""
        counts = {"deletions_finished": 0, "rows_without_files": 0, "files_without_rows": 0}
        conn = self._open()
        try:
            rows = conn.execute(
                "SELECT video_id, deletion_state, video_path, captions_path, source_path FROM videos"
            ).fetchall()
        finally:
            conn.close()
        known = {r[0] for r in rows}
        for video_id, state, *rels in rows:
            if state == "deleting":
                self.finish_delete(video_id)
                counts["deletions_finished"] += 1
                continue
            present = all(
                (p := self.paths.resolve_inside_videos(rel)) is not None and p.is_file() for rel in rels
            )
            if not present:
                # An unplayable entry is dropped, with any partial files, so the library never lists it.
                self._remove_tree(self.paths.videos / video_id)
                conn = self._open()
                try:
                    conn.execute("DELETE FROM videos WHERE video_id = ?", (video_id,))
                finally:
                    conn.close()
                counts["rows_without_files"] += 1
        if self.paths.videos.is_dir():
            for child in self.paths.videos.iterdir():
                if child.name not in known:
                    self._remove_tree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
                    counts["files_without_rows"] += 1
        return counts
