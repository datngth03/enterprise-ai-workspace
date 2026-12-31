"""Decide what an uploaded file really is. The name and MIME type sent by the client can lie."""

import zipfile
from pathlib import PurePosixPath
from typing import BinaryIO

from app.core.exceptions import AppError

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_UNZIPPED_BYTES = 100 * 1024 * 1024
MAX_ZIP_ENTRIES = 10_000


class FileTooLargeError(AppError):
    status_code = 413
    code = "file_too_large"
    message = "The file is larger than 20 MB"


class UnsupportedFileTypeError(AppError):
    status_code = 415
    code = "unsupported_file_type"
    message = "Only PDF and DOCX files are accepted, and the content must match the extension"


def detect_mime_type(file: BinaryIO, file_name: str) -> str:
    """Return the MIME type, or raise. Leaves the file positioned at its start."""
    file.seek(0, 2)
    if file.tell() > MAX_FILE_BYTES:
        raise FileTooLargeError

    extension = PurePosixPath(file_name).suffix.lower()
    file.seek(0)
    if extension == ".pdf" and file.read(5) == b"%PDF-":
        mime_type = PDF
    elif extension == ".docx" and _is_docx(file):
        mime_type = DOCX
    else:
        raise UnsupportedFileTypeError
    file.seek(0)
    return mime_type


def _is_docx(file: BinaryIO) -> bool:
    """A DOCX is a ZIP archive. This reads its table of contents and unpacks nothing."""
    try:
        with zipfile.ZipFile(file) as archive:
            entries = archive.infolist()
    except (zipfile.BadZipFile, ValueError, NotImplementedError, UnicodeDecodeError):
        return False
    if len(entries) > MAX_ZIP_ENTRIES:
        return False
    # A small archive can unpack to gigabytes and exhaust the memory: a "zip bomb".
    if sum(entry.file_size for entry in entries) > MAX_UNZIPPED_BYTES:
        return False
    return {"[Content_Types].xml", "word/document.xml"} <= {entry.filename for entry in entries}
