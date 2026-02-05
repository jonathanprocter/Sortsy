"""Image metadata analyzer using Pillow with magic-byte fallback."""

from pathlib import Path

from logger_setup import get_logger
from models import FileInfo

log = get_logger("image_analyzer")

try:
    from PIL import Image
    from PIL.ExifTags import TAGS as EXIF_TAGS
    _HAS_PILLOW = True
except ImportError:
    _HAS_PILLOW = False
    log.debug("Pillow not installed; image analysis will use fallback")

# Magic-byte signatures for basic dimension extraction without Pillow
_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_JPEG_SIG = b"\xff\xd8\xff"
_GIF_SIG_87 = b"GIF87a"
_GIF_SIG_89 = b"GIF89a"
_BMP_SIG = b"BM"


class ImageAnalyzer:
    """Extract image metadata: dimensions, format, color mode, EXIF."""

    def analyze(self, file_info: FileInfo) -> FileInfo:
        """Analyze an image file and populate file_info.metadata."""
        try:
            if _HAS_PILLOW:
                self._analyze_pillow(file_info)
            else:
                self._analyze_fallback(file_info)
        except Exception as exc:
            log.warning("Image analysis failed for %s: %s", file_info.name, exc)

        return file_info

    @staticmethod
    def _analyze_pillow(file_info: FileInfo) -> None:
        """Full analysis via Pillow."""
        with Image.open(file_info.path) as img:
            w, h = img.size
            file_info.metadata["width"] = w
            file_info.metadata["height"] = h
            file_info.metadata["format"] = img.format or ""
            file_info.metadata["mode"] = img.mode
            file_info.metadata["megapixels"] = round((w * h) / 1_000_000, 2)

            # Animation detection
            try:
                file_info.metadata["frames"] = getattr(img, "n_frames", 1)
                file_info.metadata["animated"] = file_info.metadata["frames"] > 1
            except Exception:
                file_info.metadata["frames"] = 1
                file_info.metadata["animated"] = False

            # EXIF data
            exif_data = {}
            try:
                raw_exif = img._getexif()
                if raw_exif:
                    for tag_id, value in raw_exif.items():
                        tag = EXIF_TAGS.get(tag_id, tag_id)
                        # Only keep serializable string/number values
                        if isinstance(value, (str, int, float)):
                            exif_data[tag] = value
                        elif isinstance(value, bytes):
                            try:
                                exif_data[tag] = value.decode("utf-8", errors="replace")
                            except Exception:
                                pass
            except (AttributeError, Exception):
                pass

            if exif_data:
                file_info.metadata["exif"] = exif_data
                # Promote common EXIF fields
                if "DateTimeOriginal" in exif_data:
                    file_info.metadata["date_taken"] = exif_data["DateTimeOriginal"]
                if "Make" in exif_data:
                    file_info.metadata["camera_make"] = exif_data["Make"]
                if "Model" in exif_data:
                    file_info.metadata["camera_model"] = exif_data["Model"]

        log.debug(
            "Image: %s – %dx%d %s",
            file_info.name,
            file_info.metadata.get("width", 0),
            file_info.metadata.get("height", 0),
            file_info.metadata.get("format", ""),
        )

    @staticmethod
    def _analyze_fallback(file_info: FileInfo) -> None:
        """Extract basic dimensions from magic bytes without Pillow."""
        try:
            with open(file_info.path, "rb") as f:
                header = f.read(32)
        except OSError:
            return

        # PNG: width and height at bytes 16-24 (big-endian uint32)
        if header[:8] == _PNG_SIG:
            w = int.from_bytes(header[16:20], "big")
            h = int.from_bytes(header[20:24], "big")
            file_info.metadata["width"] = w
            file_info.metadata["height"] = h
            file_info.metadata["format"] = "PNG"

        # GIF: width and height at bytes 6-10 (little-endian uint16)
        elif header[:6] in (_GIF_SIG_87, _GIF_SIG_89):
            w = int.from_bytes(header[6:8], "little")
            h = int.from_bytes(header[8:10], "little")
            file_info.metadata["width"] = w
            file_info.metadata["height"] = h
            file_info.metadata["format"] = "GIF"

        # BMP: width at 18, height at 22 (little-endian int32)
        elif header[:2] == _BMP_SIG and len(header) >= 26:
            w = int.from_bytes(header[18:22], "little", signed=True)
            h = abs(int.from_bytes(header[22:26], "little", signed=True))
            file_info.metadata["width"] = w
            file_info.metadata["height"] = h
            file_info.metadata["format"] = "BMP"

        # JPEG: need to find SOF marker (more complex)
        elif header[:3] == _JPEG_SIG:
            file_info.metadata["format"] = "JPEG"
            _extract_jpeg_dims(file_info)

        if "width" in file_info.metadata:
            log.debug(
                "Image fallback: %s – %dx%d",
                file_info.name,
                file_info.metadata["width"],
                file_info.metadata["height"],
            )


def _extract_jpeg_dims(file_info: FileInfo) -> None:
    """Parse JPEG SOF markers to extract dimensions."""
    try:
        with open(file_info.path, "rb") as f:
            f.read(2)  # skip SOI
            while True:
                marker = f.read(2)
                if len(marker) < 2:
                    break
                if marker[0] != 0xFF:
                    break
                mtype = marker[1]
                # SOF markers: 0xC0-0xCF (except 0xC4 DHT, 0xC8 reserved, 0xCC DAC)
                if mtype in range(0xC0, 0xD0) and mtype not in (0xC4, 0xC8, 0xCC):
                    length_bytes = f.read(2)
                    if len(length_bytes) < 2:
                        break
                    f.read(1)  # precision
                    height_bytes = f.read(2)
                    width_bytes = f.read(2)
                    if len(height_bytes) == 2 and len(width_bytes) == 2:
                        file_info.metadata["height"] = int.from_bytes(height_bytes, "big")
                        file_info.metadata["width"] = int.from_bytes(width_bytes, "big")
                    break
                else:
                    # Skip this segment
                    length_bytes = f.read(2)
                    if len(length_bytes) < 2:
                        break
                    length = int.from_bytes(length_bytes, "big")
                    f.seek(length - 2, 1)
    except OSError:
        pass
