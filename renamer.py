"""File renaming engine with template variable support."""

import re
import unicodedata
from datetime import datetime
from pathlib import Path

from logger_setup import get_logger
from models import FileInfo

log = get_logger("renamer")

# Characters not allowed in filenames across major platforms
_UNSAFE_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MULTI_SPACE = re.compile(r"\s+")
_MULTI_DASH = re.compile(r"-{2,}")
_MULTI_UNDERSCORE = re.compile(r"_{2,}")


class FileRenamer:
    """Apply naming templates with variable substitution and sanitization."""

    def __init__(self, config: dict):
        self.template: str = config.get("naming_template", "{original}")
        self.date_format: str = config.get("date_format", "%Y-%m-%d")
        self._counter: int = 0

    def rename(self, file_info: FileInfo) -> FileInfo:
        """Compute new_name for the file based on the template."""
        self._counter += 1
        variables = self._build_variables(file_info)
        stem = self._apply_template(self.template, variables)
        stem = self._sanitize(stem)
        ext = file_info.extension  # already lowercase with dot
        file_info.new_name = f"{stem}{ext}"
        log.debug("Rename: %s → %s", file_info.name, file_info.new_name)
        return file_info

    def rename_all(self, files: list[FileInfo]) -> list[FileInfo]:
        """Apply renaming to all files."""
        self._counter = 0
        for f in files:
            self.rename(f)
        return files

    def _build_variables(self, fi: FileInfo) -> dict[str, str]:
        """Build the template variable dictionary from a FileInfo."""
        stem = fi.path.stem
        meta = fi.metadata

        # Date from modification time
        mod_date = datetime.fromtimestamp(fi.modified)
        date_str = mod_date.strftime(self.date_format)

        # Date taken (from EXIF) if available
        date_taken = meta.get("date_taken", "")
        if date_taken:
            try:
                dt = datetime.strptime(date_taken, "%Y:%m:%d %H:%M:%S")
                date_str = dt.strftime(self.date_format)
            except ValueError:
                pass

        return {
            "original": stem,
            "date": date_str,
            "year": mod_date.strftime("%Y"),
            "month": mod_date.strftime("%m"),
            "day": mod_date.strftime("%d"),
            "category": fi.category.value,
            "ext": fi.extension.lstrip("."),
            "width": str(meta.get("width", "")),
            "height": str(meta.get("height", "")),
            "pages": str(meta.get("pages", "")),
            "duration": str(meta.get("duration_formatted", meta.get("duration", ""))),
            "counter": str(self._counter),
            "counter:03": f"{self._counter:03d}",
            "size": str(fi.size),
            "camera": meta.get("camera_model", meta.get("camera_make", "")),
        }

    @staticmethod
    def _apply_template(template: str, variables: dict[str, str]) -> str:
        """Substitute {variable} placeholders in the template."""
        result = template
        for key, value in variables.items():
            result = result.replace(f"{{{key}}}", str(value))
        # Remove any unresolved placeholders
        result = re.sub(r"\{[^}]+\}", "", result)
        return result.strip()

    @staticmethod
    def _sanitize(name: str) -> str:
        """Clean a filename stem to be safe across platforms."""
        # Normalize unicode
        name = unicodedata.normalize("NFC", name)
        # Remove unsafe characters
        name = _UNSAFE_CHARS.sub("_", name)
        # Collapse whitespace
        name = _MULTI_SPACE.sub(" ", name)
        # Collapse repeated separators
        name = _MULTI_DASH.sub("-", name)
        name = _MULTI_UNDERSCORE.sub("_", name)
        # Strip leading/trailing dots, spaces, dashes
        name = name.strip(". -_")
        # Fallback for empty names
        if not name:
            name = "unnamed"
        # Truncate to 200 chars to stay within filesystem limits
        if len(name) > 200:
            name = name[:200].rstrip(". -_")
        return name
