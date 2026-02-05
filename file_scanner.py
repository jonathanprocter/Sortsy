"""File system scanner with depth-limited traversal and exclusion patterns."""

import fnmatch
import os
from pathlib import Path

from logger_setup import get_logger
from models import FileInfo, ScanResult

log = get_logger("scanner")


class FileScanner:
    """Walks source directories and builds a list of FileInfo records."""

    def __init__(self, config: dict):
        self.max_depth: int = config.get("max_depth", 5)
        self.follow_symlinks: bool = config.get("follow_symlinks", False)
        self.exclude_patterns: list[str] = config.get("exclude_patterns", [])
        self.min_size: int = config.get("min_file_size", 0)
        self.max_size: int = config.get("max_file_size", 0)

    def _is_excluded(self, name: str) -> bool:
        """Check whether a file or directory name matches any exclusion pattern."""
        return any(fnmatch.fnmatch(name, pat) for pat in self.exclude_patterns)

    def scan(self, sources: list[str]) -> ScanResult:
        """Scan all source directories and return a ScanResult."""
        result = ScanResult()

        for source in sources:
            source_path = Path(source).expanduser().resolve()
            if not source_path.is_dir():
                msg = f"Source is not a directory: {source_path}"
                log.warning(msg)
                result.errors.append(msg)
                continue

            log.info("Scanning %s (max depth=%d)", source_path, self.max_depth)
            self._walk(source_path, 0, result)

        log.info(
            "Scan complete: %d files, %s total",
            result.total_files,
            _human_size(result.total_size),
        )
        return result

    def _walk(self, directory: Path, depth: int, result: ScanResult) -> None:
        """Recursive depth-limited directory walk."""
        if depth > self.max_depth:
            return

        try:
            entries = sorted(directory.iterdir())
        except PermissionError:
            msg = f"Permission denied: {directory}"
            log.warning(msg)
            result.errors.append(msg)
            return
        except OSError as exc:
            msg = f"OS error scanning {directory}: {exc}"
            log.warning(msg)
            result.errors.append(msg)
            return

        for entry in entries:
            if self._is_excluded(entry.name):
                log.debug("Excluded: %s", entry)
                continue

            if entry.is_symlink() and not self.follow_symlinks:
                log.debug("Skipping symlink: %s", entry)
                continue

            if entry.is_dir():
                self._walk(entry, depth + 1, result)
            elif entry.is_file():
                self._add_file(entry, result)

    def _add_file(self, path: Path, result: ScanResult) -> None:
        """Create a FileInfo and add it to the result."""
        try:
            stat = path.stat()
        except OSError as exc:
            msg = f"Cannot stat {path}: {exc}"
            log.warning(msg)
            result.errors.append(msg)
            return

        size = stat.st_size
        if self.min_size and size < self.min_size:
            return
        if self.max_size and size > self.max_size:
            return

        info = FileInfo(
            path=path,
            name=path.name,
            extension=path.suffix.lower(),
            size=size,
            created=stat.st_birthtime if hasattr(stat, "st_birthtime") else stat.st_ctime,
            modified=stat.st_mtime,
        )
        result.files.append(info)
        result.total_size += size

        cat = info.category.value
        result.category_counts[cat] = result.category_counts.get(cat, 0) + 1


def _human_size(nbytes: int) -> str:
    """Format byte count as human-readable string."""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if nbytes < 1024:
            return f"{nbytes:.1f} {unit}"
        nbytes /= 1024
    return f"{nbytes:.1f} PB"
