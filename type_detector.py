"""File type detection with 4-layer fallback strategy."""

import mimetypes
from pathlib import Path

from logger_setup import get_logger
from models import FileCategory, FileInfo

log = get_logger("type_detector")

# Extension → category mapping
EXTENSION_MAP: dict[str, FileCategory] = {
    # Documents
    ".pdf": FileCategory.DOCUMENTS, ".doc": FileCategory.DOCUMENTS,
    ".docx": FileCategory.DOCUMENTS, ".odt": FileCategory.DOCUMENTS,
    ".rtf": FileCategory.DOCUMENTS, ".txt": FileCategory.DOCUMENTS,
    ".md": FileCategory.DOCUMENTS, ".tex": FileCategory.DOCUMENTS,
    ".pages": FileCategory.DOCUMENTS, ".epub": FileCategory.DOCUMENTS,
    ".xls": FileCategory.DOCUMENTS, ".xlsx": FileCategory.DOCUMENTS,
    ".ods": FileCategory.DOCUMENTS, ".ppt": FileCategory.DOCUMENTS,
    ".pptx": FileCategory.DOCUMENTS, ".odp": FileCategory.DOCUMENTS,
    # Images
    ".jpg": FileCategory.IMAGES, ".jpeg": FileCategory.IMAGES,
    ".png": FileCategory.IMAGES, ".gif": FileCategory.IMAGES,
    ".bmp": FileCategory.IMAGES, ".svg": FileCategory.IMAGES,
    ".webp": FileCategory.IMAGES, ".tiff": FileCategory.IMAGES,
    ".tif": FileCategory.IMAGES, ".ico": FileCategory.IMAGES,
    ".heic": FileCategory.IMAGES, ".heif": FileCategory.IMAGES,
    ".raw": FileCategory.IMAGES, ".psd": FileCategory.IMAGES,
    ".ai": FileCategory.IMAGES, ".cr2": FileCategory.IMAGES,
    ".nef": FileCategory.IMAGES,
    # Videos
    ".mp4": FileCategory.VIDEOS, ".mkv": FileCategory.VIDEOS,
    ".avi": FileCategory.VIDEOS, ".mov": FileCategory.VIDEOS,
    ".wmv": FileCategory.VIDEOS, ".flv": FileCategory.VIDEOS,
    ".webm": FileCategory.VIDEOS, ".m4v": FileCategory.VIDEOS,
    ".mpg": FileCategory.VIDEOS, ".mpeg": FileCategory.VIDEOS,
    ".3gp": FileCategory.VIDEOS,
    # Audio
    ".mp3": FileCategory.AUDIO, ".wav": FileCategory.AUDIO,
    ".flac": FileCategory.AUDIO, ".aac": FileCategory.AUDIO,
    ".ogg": FileCategory.AUDIO, ".wma": FileCategory.AUDIO,
    ".m4a": FileCategory.AUDIO, ".aiff": FileCategory.AUDIO,
    ".opus": FileCategory.AUDIO, ".mid": FileCategory.AUDIO,
    ".midi": FileCategory.AUDIO,
    # Archives
    ".zip": FileCategory.ARCHIVES, ".tar": FileCategory.ARCHIVES,
    ".gz": FileCategory.ARCHIVES, ".bz2": FileCategory.ARCHIVES,
    ".xz": FileCategory.ARCHIVES, ".7z": FileCategory.ARCHIVES,
    ".rar": FileCategory.ARCHIVES, ".tgz": FileCategory.ARCHIVES,
    ".dmg": FileCategory.ARCHIVES, ".iso": FileCategory.ARCHIVES,
    # Code
    ".py": FileCategory.CODE, ".js": FileCategory.CODE,
    ".ts": FileCategory.CODE, ".jsx": FileCategory.CODE,
    ".tsx": FileCategory.CODE, ".java": FileCategory.CODE,
    ".c": FileCategory.CODE, ".cpp": FileCategory.CODE,
    ".h": FileCategory.CODE, ".hpp": FileCategory.CODE,
    ".cs": FileCategory.CODE, ".go": FileCategory.CODE,
    ".rs": FileCategory.CODE, ".rb": FileCategory.CODE,
    ".php": FileCategory.CODE, ".swift": FileCategory.CODE,
    ".kt": FileCategory.CODE, ".scala": FileCategory.CODE,
    ".r": FileCategory.CODE, ".sh": FileCategory.CODE,
    ".bash": FileCategory.CODE, ".zsh": FileCategory.CODE,
    ".html": FileCategory.CODE, ".css": FileCategory.CODE,
    ".scss": FileCategory.CODE, ".less": FileCategory.CODE,
    ".sql": FileCategory.CODE, ".lua": FileCategory.CODE,
    ".pl": FileCategory.CODE, ".yml": FileCategory.CODE,
    ".yaml": FileCategory.CODE, ".json": FileCategory.CODE,
    ".xml": FileCategory.CODE, ".toml": FileCategory.CODE,
    ".ini": FileCategory.CODE, ".cfg": FileCategory.CODE,
    ".conf": FileCategory.CODE, ".vue": FileCategory.CODE,
    ".svelte": FileCategory.CODE,
    # Data
    ".csv": FileCategory.DATA, ".tsv": FileCategory.DATA,
    ".parquet": FileCategory.DATA, ".sqlite": FileCategory.DATA,
    ".db": FileCategory.DATA, ".mdb": FileCategory.DATA,
    ".accdb": FileCategory.DATA, ".hdf5": FileCategory.DATA,
    ".h5": FileCategory.DATA, ".pkl": FileCategory.DATA,
    ".npy": FileCategory.DATA, ".npz": FileCategory.DATA,
    # Fonts
    ".ttf": FileCategory.FONTS, ".otf": FileCategory.FONTS,
    ".woff": FileCategory.FONTS, ".woff2": FileCategory.FONTS,
    ".eot": FileCategory.FONTS,
    # Executables
    ".exe": FileCategory.EXECUTABLES, ".msi": FileCategory.EXECUTABLES,
    ".app": FileCategory.EXECUTABLES, ".deb": FileCategory.EXECUTABLES,
    ".rpm": FileCategory.EXECUTABLES, ".apk": FileCategory.EXECUTABLES,
    ".bat": FileCategory.EXECUTABLES, ".cmd": FileCategory.EXECUTABLES,
    ".com": FileCategory.EXECUTABLES,
}

# MIME type prefix → category fallback
MIME_PREFIX_MAP: dict[str, FileCategory] = {
    "image/": FileCategory.IMAGES,
    "video/": FileCategory.VIDEOS,
    "audio/": FileCategory.AUDIO,
    "text/": FileCategory.DOCUMENTS,
    "application/pdf": FileCategory.DOCUMENTS,
    "application/msword": FileCategory.DOCUMENTS,
    "application/vnd.openxmlformats": FileCategory.DOCUMENTS,
    "application/zip": FileCategory.ARCHIVES,
    "application/x-tar": FileCategory.ARCHIVES,
    "application/gzip": FileCategory.ARCHIVES,
    "application/x-7z": FileCategory.ARCHIVES,
    "application/x-rar": FileCategory.ARCHIVES,
    "application/font": FileCategory.FONTS,
    "font/": FileCategory.FONTS,
    "application/json": FileCategory.CODE,
    "application/xml": FileCategory.CODE,
    "application/javascript": FileCategory.CODE,
    "application/x-executable": FileCategory.EXECUTABLES,
    "application/x-mach-binary": FileCategory.EXECUTABLES,
}

# Magic byte signatures for common types
MAGIC_SIGNATURES: list[tuple[bytes, int, FileCategory, str]] = [
    (b"%PDF", 0, FileCategory.DOCUMENTS, "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", 0, FileCategory.IMAGES, "image/png"),
    (b"\xff\xd8\xff", 0, FileCategory.IMAGES, "image/jpeg"),
    (b"GIF87a", 0, FileCategory.IMAGES, "image/gif"),
    (b"GIF89a", 0, FileCategory.IMAGES, "image/gif"),
    (b"RIFF", 0, FileCategory.VIDEOS, "video/avi"),  # could be AVI or WAV
    (b"\x1aE\xdf\xa3", 0, FileCategory.VIDEOS, "video/webm"),
    (b"PK\x03\x04", 0, FileCategory.ARCHIVES, "application/zip"),
    (b"\x1f\x8b", 0, FileCategory.ARCHIVES, "application/gzip"),
    (b"7z\xbc\xaf\x27\x1c", 0, FileCategory.ARCHIVES, "application/x-7z-compressed"),
    (b"\x00\x00\x00\x1cftyp", 0, FileCategory.VIDEOS, "video/mp4"),
    (b"\x00\x00\x00\x18ftyp", 0, FileCategory.VIDEOS, "video/mp4"),
    (b"\x00\x00\x00\x20ftyp", 0, FileCategory.VIDEOS, "video/mp4"),
    (b"ID3", 0, FileCategory.AUDIO, "audio/mpeg"),
    (b"\xff\xfb", 0, FileCategory.AUDIO, "audio/mpeg"),
    (b"fLaC", 0, FileCategory.AUDIO, "audio/flac"),
    (b"OggS", 0, FileCategory.AUDIO, "audio/ogg"),
]


class TypeDetector:
    """Classify files using a 4-layer detection strategy:
    1. Extension mapping
    2. mimetypes stdlib
    3. python-magic (optional)
    4. Magic byte signatures
    """

    def __init__(self, config: dict):
        self.type_overrides: dict[str, str] = config.get("type_overrides", {})
        self._magic = None
        try:
            import magic
            self._magic = magic.Magic(mime=True)
            log.debug("python-magic available for enhanced detection")
        except ImportError:
            log.debug("python-magic not installed; using fallback detection")

    def detect(self, file_info: FileInfo) -> FileInfo:
        """Classify a file and update its category and mime_type fields."""
        ext = file_info.extension

        # Layer 0: User overrides from config
        if ext in self.type_overrides:
            override_cat = self.type_overrides[ext]
            try:
                file_info.category = FileCategory(override_cat)
                log.debug("Override: %s → %s", file_info.name, override_cat)
                return file_info
            except ValueError:
                log.warning("Invalid category override '%s' for %s", override_cat, ext)

        # Layer 1: Extension map
        if ext in EXTENSION_MAP:
            file_info.category = EXTENSION_MAP[ext]
            file_info.mime_type = mimetypes.guess_type(file_info.name)[0] or ""
            log.debug("Extension: %s → %s", file_info.name, file_info.category.value)
            return file_info

        # Layer 2: mimetypes stdlib
        mime, _ = mimetypes.guess_type(file_info.name)
        if mime:
            file_info.mime_type = mime
            cat = self._category_from_mime(mime)
            if cat:
                file_info.category = cat
                log.debug("Mimetype: %s → %s (%s)", file_info.name, cat.value, mime)
                return file_info

        # Layer 3: python-magic
        if self._magic:
            try:
                mime = self._magic.from_file(str(file_info.path))
                if mime:
                    file_info.mime_type = mime
                    cat = self._category_from_mime(mime)
                    if cat:
                        file_info.category = cat
                        log.debug("Magic lib: %s → %s (%s)", file_info.name, cat.value, mime)
                        return file_info
            except Exception as exc:
                log.debug("python-magic failed for %s: %s", file_info.name, exc)

        # Layer 4: Magic byte signatures
        cat, mime = self._check_magic_bytes(file_info.path)
        if cat:
            file_info.category = cat
            file_info.mime_type = mime
            log.debug("Magic bytes: %s → %s", file_info.name, cat.value)
            return file_info

        # Fallback
        log.debug("Unrecognized type: %s", file_info.name)
        file_info.category = FileCategory.OTHER
        return file_info

    def classify_all(self, files: list[FileInfo]) -> list[FileInfo]:
        """Classify a list of files in-place and return them."""
        for f in files:
            self.detect(f)
        return files

    @staticmethod
    def _category_from_mime(mime: str) -> FileCategory | None:
        """Map a MIME type string to a FileCategory."""
        for prefix, cat in MIME_PREFIX_MAP.items():
            if mime.startswith(prefix):
                return cat
        return None

    @staticmethod
    def _check_magic_bytes(path: Path) -> tuple[FileCategory | None, str]:
        """Read the first bytes of a file and check against known signatures."""
        try:
            with open(path, "rb") as f:
                header = f.read(32)
        except (OSError, PermissionError):
            return None, ""

        for sig, offset, cat, mime in MAGIC_SIGNATURES:
            end = offset + len(sig)
            if len(header) >= end and header[offset:end] == sig:
                return cat, mime
        return None, ""
