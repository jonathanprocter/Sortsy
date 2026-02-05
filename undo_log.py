"""JSON-based move journal for undo/reversal of file operations."""

import json
from datetime import datetime, timezone
from pathlib import Path

from logger_setup import get_logger
from models import MoveOperation

log = get_logger("undo_log")

DEFAULT_LOG_PATH = Path.home() / ".sortsy" / "undo.json"


class UndoLog:
    """Append-only journal of file move operations."""

    def __init__(self, log_path: Path | None = None):
        self.log_path = log_path or DEFAULT_LOG_PATH
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._operations: list[dict] = []
        self._session_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    def record(self, op: MoveOperation) -> None:
        """Record a single move operation."""
        entry = {
            "session": self._session_id,
            "source": op.source,
            "destination": op.destination,
            "timestamp": op.timestamp or datetime.now(timezone.utc).isoformat(),
            "dry_run": op.dry_run,
        }
        self._operations.append(entry)

    def flush(self) -> None:
        """Write all pending operations to the journal file."""
        if not self._operations:
            return

        existing = self._load_all()
        existing.extend(self._operations)
        self._write_all(existing)
        count = len(self._operations)
        self._operations.clear()
        log.info("Flushed %d operations to %s", count, self.log_path)

    def get_last_operations(self, n: int = 0) -> list[dict]:
        """Return the last N operations (0 = all from last session)."""
        all_ops = self._load_all()
        if not all_ops:
            return []

        if n == 0:
            # Return last session
            last_session = all_ops[-1]["session"]
            return [op for op in all_ops if op["session"] == last_session]
        return all_ops[-n:]

    def undo(self, n: int = 0, dry_run: bool = False) -> list[tuple[str, str, bool]]:
        """Reverse the last N moves (0 = last session).

        Returns list of (source, dest, success) tuples.
        """
        import shutil

        ops = self.get_last_operations(n)
        if not ops:
            log.info("No operations to undo")
            return []

        # Filter out dry-run entries
        real_ops = [op for op in ops if not op.get("dry_run", False)]
        if not real_ops:
            log.info("All matching operations were dry-run; nothing to undo")
            return []

        results = []
        # Reverse in LIFO order
        for op in reversed(real_ops):
            src = op["destination"]  # move back FROM destination
            dst = op["source"]      # TO original source
            if dry_run:
                log.info("[DRY RUN] Would undo: %s → %s", src, dst)
                results.append((src, dst, True))
                continue

            try:
                src_path = Path(src)
                dst_path = Path(dst)
                if not src_path.exists():
                    log.warning("Cannot undo: %s no longer exists", src)
                    results.append((src, dst, False))
                    continue
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src_path), str(dst_path))
                log.info("Undone: %s → %s", src, dst)
                results.append((src, dst, True))
            except OSError as exc:
                log.error("Undo failed: %s → %s: %s", src, dst, exc)
                results.append((src, dst, False))

        # Remove undone operations from log
        if not dry_run:
            all_ops = self._load_all()
            undone_set = {(op["source"], op["destination"]) for op in real_ops}
            remaining = [
                op for op in all_ops
                if (op["source"], op["destination"]) not in undone_set
            ]
            self._write_all(remaining)

        return results

    def _load_all(self) -> list[dict]:
        """Load all operations from the journal file."""
        if not self.log_path.exists():
            return []
        try:
            data = json.loads(self.log_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("Failed to read undo log: %s", exc)
            return []

    def _write_all(self, operations: list[dict]) -> None:
        """Overwrite the journal file with the given operations."""
        try:
            self.log_path.write_text(
                json.dumps(operations, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError as exc:
            log.error("Failed to write undo log: %s", exc)
