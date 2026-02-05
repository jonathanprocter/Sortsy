"""Shared data models and enums for Sortsy."""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional


class FileCategory(Enum):
    """Top-level file categories for organization."""
    DOCUMENTS = "Documents"
    IMAGES = "Images"
    VIDEOS = "Videos"
    AUDIO = "Audio"
    ARCHIVES = "Archives"
    CODE = "Code"
    DATA = "Data"
    FONTS = "Fonts"
    EXECUTABLES = "Executables"
    OTHER = "Other"


class DuplicateStrategy(Enum):
    """How to handle detected duplicate files."""
    SKIP = "skip"
    RENAME = "rename"
    DELETE_OLDEST = "delete_oldest"
    DELETE_NEWEST = "delete_newest"
    MOVE_TO_DUPLICATES = "move_to_duplicates"
    ASK = "ask"


class AnalysisDepth(Enum):
    """How deeply to analyze file metadata."""
    NONE = "none"
    BASIC = "basic"        # file size, dates, extension
    STANDARD = "standard"  # + mime type, dimensions/pages
    DEEP = "deep"          # + EXIF, full content hashing, document text


@dataclass
class FileInfo:
    """Central data record enriched through the scan → classify → analyze pipeline."""
    path: Path
    name: str = ""
    extension: str = ""
    size: int = 0
    category: FileCategory = FileCategory.OTHER
    mime_type: str = ""

    # Timestamps (epoch floats)
    created: float = 0.0
    modified: float = 0.0

    # Analysis metadata (populated by analyzers)
    metadata: dict[str, Any] = field(default_factory=dict)

    # Duplicate detection
    partial_hash: str = ""
    full_hash: str = ""
    is_duplicate: bool = False
    duplicate_of: Optional[Path] = None

    # Renaming / move destination
    new_name: str = ""
    destination: Optional[Path] = None

    def __post_init__(self):
        self.path = Path(self.path)
        if not self.name:
            self.name = self.path.name
        if not self.extension:
            self.extension = self.path.suffix.lower()


@dataclass
class MoveOperation:
    """A single file move for undo logging."""
    source: str
    destination: str
    timestamp: str = ""
    dry_run: bool = False


@dataclass
class ScanResult:
    """Aggregate result from a full scan."""
    files: list[FileInfo] = field(default_factory=list)
    total_size: int = 0
    category_counts: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    @property
    def total_files(self) -> int:
        return len(self.files)
