import hashlib
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol

CHUNK_BYTES = 1024 * 1024


@dataclass(frozen=True)
class StoredFile:
    key: str
    size_bytes: int
    sha256: str


class FileStorage(Protocol):
    """Where the original files live: a local folder now, S3-compatible storage in Phase 3."""

    def save(self, source: BinaryIO) -> StoredFile: ...

    def open(self, key: str) -> BinaryIO: ...

    def delete(self, key: str) -> None: ...


class LocalFileStorage:
    def __init__(self, root: Path) -> None:
        self._root = root
        root.mkdir(exist_ok=True)  # not parents: a mistyped STORAGE_DIR should fail

    def save(self, source: BinaryIO) -> StoredFile:
        # The key is random and never contains the user's file name, so no upload can choose
        # its path or overwrite another file.
        key = uuid.uuid4().hex
        digest = hashlib.sha256()
        size = 0
        try:
            with self._path(key).open("xb") as target:
                while chunk := source.read(CHUNK_BYTES):
                    target.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
        except BaseException:
            self.delete(key)
            raise
        return StoredFile(key=key, size_bytes=size, sha256=digest.hexdigest())

    def open(self, key: str) -> BinaryIO:
        return self._path(key).open("rb")

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def _path(self, key: str) -> Path:
        return self._root / key
