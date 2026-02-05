"""File mover with destination resolution, conflict handling, and undo logging."""

import shutil
from datetime import datetime, timezone
from pathlib import Path

from logger_setup import get_logger
from models import DuplicateStrategy, FileCategory, FileInfo, MoveOperation
from undo_log import UndoLog

log = get_logger("mover")


class FileMover:
    """Compute destinations and move files with undo support."""

    def __init__(self, config: dict, undo: UndoLog | None = None, dry_run: bool = False):
        self.destination_root = Path(config.get("destination", "~/Sorted")).expanduser().resolve()
        self.organize_by: str = config.get("organize_by", "category")
        self.category_folders: dict[str, str] = config.get("category_folders", {})
        self.date_format: str = config.get("date_format", "%Y-%m-%d")
        self.dry_run = dry_run
        self.undo = undo or UndoLog()

        strategy_name = config.get("duplicate_strategy", "move_to_duplicates")
        try:
            self.dup_strategy = DuplicateStrategy(strategy_name)
        except ValueError:
            self.dup_strategy = DuplicateStrategy.MOVE_TO_DUPLICATES

    def resolve_destination(self, file_info: FileInfo) -> Path:
        """Compute the destination path for a file based on organization mode."""
        if self.organize_by == "extension":
            ext_folder = file_info.extension.lstrip(".").upper() or "NO_EXT"
            dest_dir = self.destination_root / ext_folder
        elif self.organize_by == "date":
            mod_date = datetime.fromtimestamp(file_info.modified)
            date_folder = mod_date.strftime(self.date_format)
            dest_dir = self.destination_root / date_folder
        elif self.organize_by == "custom":
            # Use category as base, then extension subfolder
            cat_name = self.category_folders.get(
                file_info.category.value, file_info.category.value
            )
            ext_folder = file_info.extension.lstrip(".").upper() or "MISC"
            dest_dir = self.destination_root / cat_name / ext_folder
        else:
            # Default: by category
            cat_name = self.category_folders.get(
                file_info.category.value, file_info.category.value
            )
            dest_dir = self.destination_root / cat_name

        # Handle duplicates
        if file_info.is_duplicate and self.dup_strategy == DuplicateStrategy.MOVE_TO_DUPLICATES:
            dest_dir = self.destination_root / "_Duplicates" / dest_dir.relative_to(self.destination_root)

        name = file_info.new_name or file_info.name
        dest_path = dest_dir / name

        # Conflict resolution: add (1), (2), etc.
        dest_path = self._resolve_conflict(dest_path)
        file_info.destination = dest_path
        return dest_path

    def move(self, file_info: FileInfo) -> bool:
        """Move a single file to its destination. Returns True on success."""
        dest = file_info.destination or self.resolve_destination(file_info)
        source = file_info.path

        if source == dest:
            log.debug("Source equals destination, skipping: %s", source)
            return False

        op = MoveOperation(
            source=str(source),
            destination=str(dest),
            timestamp=datetime.now(timezone.utc).isoformat(),
            dry_run=self.dry_run,
        )

        if self.dry_run:
            log.info("[DRY RUN] %s → %s", source, dest)
            self.undo.record(op)
            return True

        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(dest))
            log.info("Moved: %s → %s", source, dest)
            self.undo.record(op)
            return True
        except OSError as exc:
            log.error("Failed to move %s → %s: %s", source, dest, exc)
            return False

    def move_all(self, files: list[FileInfo]) -> tuple[int, int]:
        """Move all files. Returns (success_count, error_count)."""
        success = 0
        errors = 0

        for f in files:
            if f.is_duplicate and self.dup_strategy == DuplicateStrategy.SKIP:
                log.debug("Skipping duplicate: %s", f.name)
                continue
            self.resolve_destination(f)
            if self.move(f):
                success += 1
            else:
                errors += 1

        self.undo.flush()
        log.info("Move complete: %d succeeded, %d failed", success, errors)
        return success, errors

    @staticmethod
    def _resolve_conflict(path: Path) -> Path:
        """If path exists, append (1), (2), etc. until unique."""
        if not path.exists():
            return path
        stem = path.stem
        suffix = path.suffix
        parent = path.parent
        counter = 1
        while True:
            candidate = parent / f"{stem} ({counter}){suffix}"
            if not candidate.exists():
                return candidate
            counter += 1
