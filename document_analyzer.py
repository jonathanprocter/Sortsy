"""Document metadata analyzer for PDF, DOCX, and TXT files."""

import zipfile
from pathlib import Path
from xml.etree import ElementTree

from logger_setup import get_logger
from models import FileInfo

log = get_logger("document_analyzer")

# Optional imports
try:
    from PyPDF2 import PdfReader
    _HAS_PYPDF2 = True
except ImportError:
    _HAS_PYPDF2 = False
    log.debug("PyPDF2 not installed; PDF analysis will use fallback")

try:
    from docx import Document as DocxDocument
    _HAS_DOCX = True
except ImportError:
    _HAS_DOCX = False
    log.debug("python-docx not installed; DOCX analysis will use zipfile fallback")


class DocumentAnalyzer:
    """Extract metadata from document files."""

    def analyze(self, file_info: FileInfo) -> FileInfo:
        """Analyze a document and populate file_info.metadata."""
        ext = file_info.extension
        try:
            if ext == ".pdf":
                self._analyze_pdf(file_info)
            elif ext in (".docx", ".doc"):
                self._analyze_docx(file_info)
            elif ext in (".txt", ".md", ".rtf"):
                self._analyze_text(file_info)
        except Exception as exc:
            log.warning("Document analysis failed for %s: %s", file_info.name, exc)

        return file_info

    def _analyze_pdf(self, file_info: FileInfo) -> None:
        """Extract PDF metadata: page count, title, author, creator."""
        if _HAS_PYPDF2:
            reader = PdfReader(str(file_info.path))
            file_info.metadata["pages"] = len(reader.pages)
            info = reader.metadata
            if info:
                file_info.metadata["title"] = info.get("/Title", "")
                file_info.metadata["author"] = info.get("/Author", "")
                file_info.metadata["creator"] = info.get("/Creator", "")
                file_info.metadata["producer"] = info.get("/Producer", "")
            log.debug("PDF: %s – %d pages", file_info.name, len(reader.pages))
        else:
            # Fallback: count %%EOF markers or /Type /Page objects
            self._analyze_pdf_fallback(file_info)

    @staticmethod
    def _analyze_pdf_fallback(file_info: FileInfo) -> None:
        """Rough PDF page count without PyPDF2."""
        try:
            with open(file_info.path, "rb") as f:
                data = f.read()
            # Count /Type /Page (excluding /Pages)
            count = data.count(b"/Type /Page") - data.count(b"/Type /Pages")
            file_info.metadata["pages"] = max(count, 1)
            log.debug("PDF fallback: %s – ~%d pages", file_info.name, count)
        except OSError:
            file_info.metadata["pages"] = 0

    def _analyze_docx(self, file_info: FileInfo) -> None:
        """Extract DOCX metadata: paragraph count, word count, core properties."""
        if _HAS_DOCX and file_info.extension == ".docx":
            doc = DocxDocument(str(file_info.path))
            paragraphs = len(doc.paragraphs)
            word_count = sum(len(p.text.split()) for p in doc.paragraphs)
            file_info.metadata["paragraphs"] = paragraphs
            file_info.metadata["word_count"] = word_count
            core = doc.core_properties
            file_info.metadata["title"] = core.title or ""
            file_info.metadata["author"] = core.author or ""
            log.debug("DOCX: %s – %d words", file_info.name, word_count)
        elif file_info.extension == ".docx":
            self._analyze_docx_fallback(file_info)

    @staticmethod
    def _analyze_docx_fallback(file_info: FileInfo) -> None:
        """Parse DOCX via zipfile + XML without python-docx."""
        try:
            with zipfile.ZipFile(file_info.path, "r") as zf:
                # Core properties
                if "docProps/core.xml" in zf.namelist():
                    core_xml = zf.read("docProps/core.xml")
                    root = ElementTree.fromstring(core_xml)
                    ns = {
                        "dc": "http://purl.org/dc/elements/1.1/",
                        "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
                    }
                    title_el = root.find("dc:title", ns)
                    author_el = root.find("dc:creator", ns)
                    file_info.metadata["title"] = title_el.text if title_el is not None and title_el.text else ""
                    file_info.metadata["author"] = author_el.text if author_el is not None and author_el.text else ""

                # Word count from document.xml
                if "word/document.xml" in zf.namelist():
                    doc_xml = zf.read("word/document.xml")
                    root = ElementTree.fromstring(doc_xml)
                    ns_w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
                    texts = root.iter(f"{{{ns_w}}}t")
                    all_text = " ".join(t.text for t in texts if t.text)
                    file_info.metadata["word_count"] = len(all_text.split())

            log.debug("DOCX fallback: %s", file_info.name)
        except (zipfile.BadZipFile, OSError) as exc:
            log.debug("DOCX fallback failed for %s: %s", file_info.name, exc)

    @staticmethod
    def _analyze_text(file_info: FileInfo) -> None:
        """Count lines and words in a plain text file."""
        try:
            text = file_info.path.read_text(encoding="utf-8", errors="replace")
            lines = text.splitlines()
            words = text.split()
            file_info.metadata["lines"] = len(lines)
            file_info.metadata["word_count"] = len(words)
            file_info.metadata["encoding"] = "utf-8"
            log.debug("Text: %s – %d lines, %d words", file_info.name, len(lines), len(words))
        except OSError:
            pass
