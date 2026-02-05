"""Duplicate file detection using a 3-phase strategy: size → partial hash → full hash."""

import hashlib
from collections import defaultdict
from pathlib import Path

from logger_setup import get_logger
from models import DuplicateStrategy, FileInfo

log = get_logger("duplicate_checker")

PARTIAL_HASH_SIZE = 4096  # bytes to read for partial hash


class DuplicateChecker:
    """Detect duplicate files with progressively expensive checks."""

    def __init__(self, config: dict):
        strategy_name = config.get("duplicate_strategy", "move_to_duplicates")
        try:
            self.strategy = DuplicateStrategy(strategy_name)
        except ValueError:
            self.strategy = DuplicateStrategy.MOVE_TO_DUPLICATES

    def find_duplicates(self, files: list[FileInfo]) -> dict[str, list[FileInfo]]:
        """Return a mapping of full_hash → list of duplicate FileInfo objects.

        Only groups with 2+ files are considered duplicates.
        Each FileInfo is updated with hash fields and is_duplicate/duplicate_of.
        """
        # Phase 1: Group by file size
        size_groups: dict[int, list[FileInfo]] = defaultdict(list)
        for f in files:
            size_groups[f.size].append(f)

        candidates = []
        for size, group in size_groups.items():
            if len(group) >= 2:
                candidates.extend(group)

        if not candidates:
            log.info("No size-matched candidates for duplicate check")
            return {}

        log.info("Phase 1: %d files share sizes with at least one other file", len(candidates))

        # Phase 2: Partial hash (first 4KB)
        partial_groups: dict[str, list[FileInfo]] = defaultdict(list)
        for f in candidates:
            h = self._partial_hash(f.path)
            if h:
                f.partial_hash = h
                partial_groups[h].append(f)

        phase2_candidates = []
        for h, group in partial_groups.items():
            if len(group) >= 2:
                phase2_candidates.extend(group)

        if not phase2_candidates:
            log.info("No partial-hash matches found")
            return {}

        log.info("Phase 2: %d files share partial hashes", len(phase2_candidates))

        # Phase 3: Full hash
        full_groups: dict[str, list[FileInfo]] = defaultdict(list)
        for f in phase2_candidates:
            h = self._full_hash(f.path)
            if h:
                f.full_hash = h
                full_groups[h].append(f)

        duplicates: dict[str, list[FileInfo]] = {}
        for h, group in full_groups.items():
            if len(group) >= 2:
                duplicates[h] = group
                # Mark duplicates: first file is the "original"
                original = group[0]
                for dup in group[1:]:
                    dup.is_duplicate = True
                    dup.duplicate_of = original.path

        total_dups = sum(len(g) - 1 for g in duplicates.values())
        log.info(
            "Phase 3: %d duplicate sets found (%d duplicate files)",
            len(duplicates), total_dups,
        )
        return duplicates

    def filter_files(self, files: list[FileInfo]) -> list[FileInfo]:
        """Run duplicate detection and return files filtered according to strategy.

        For strategies that remove duplicates, the duplicates are excluded.
        For 'skip', duplicates are left in place (not moved).
        For 'rename' and 'move_to_duplicates', all files are returned (handled by mover).
        """
        self.find_duplicates(files)

        if self.strategy == DuplicateStrategy.SKIP:
            return [f for f in files if not f.is_duplicate]
        elif self.strategy in (DuplicateStrategy.DELETE_OLDEST, DuplicateStrategy.DELETE_NEWEST):
            # Mark which duplicates to remove based on modification time
            return self._filter_by_age(files)

        # For RENAME, MOVE_TO_DUPLICATES, ASK: return all, let mover handle
        return files

    def _filter_by_age(self, files: list[FileInfo]) -> list[FileInfo]:
        """Remove oldest or newest duplicates based on strategy."""
        # Group duplicates by hash
        groups: dict[str, list[FileInfo]] = defaultdict(list)
        non_dups = []
        for f in files:
            if f.full_hash and f.is_duplicate:
                groups[f.full_hash].append(f)
            elif f.full_hash and not f.is_duplicate:
                # This is the "original" in a dup group
                groups[f.full_hash].append(f)
                non_dups.append(f)
            else:
                non_dups.append(f)

        keep = list(non_dups)
        for h, group in groups.items():
            if len(group) < 2:
                keep.extend(group)
                continue
            sorted_group = sorted(group, key=lambda f: f.modified)
            if self.strategy == DuplicateStrategy.DELETE_OLDEST:
                keep.append(sorted_group[-1])  # keep newest
            else:
                keep.append(sorted_group[0])   # keep oldest

        return keep

    @staticmethod
    def _partial_hash(path: Path) -> str:
        """SHA-256 hash of first PARTIAL_HASH_SIZE bytes."""
        try:
            h = hashlib.sha256()
            with open(path, "rb") as f:
                h.update(f.read(PARTIAL_HASH_SIZE))
            return h.hexdigest()
        except OSError as exc:
            log.debug("Cannot read %s for partial hash: %s", path, exc)
            return ""

    @staticmethod
    def _full_hash(path: Path) -> str:
        """SHA-256 hash of entire file."""
        try:
            h = hashlib.sha256()
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    h.update(chunk)
            return h.hexdigest()
        except OSError as exc:
            log.debug("Cannot read %s for full hash: %s", path, exc)
            return ""
