"""What Modrinth and CurseForge say about a file, to check a download against before it's used (#326)."""
import hashlib
from typing import Optional

# Strongest first. CurseForge only has SHA-1 and MD5. Those still catch damaged and mixed up
# files, and Isopod gets them over HTTPS from the API, not from where the file is.
ALGORITHMS = ("sha512", "sha1", "md5")
CURSEFORGE_ALGORITHMS = {1: "sha1", 2: "md5"}


class MismatchError(ValueError):
    pass


class PublishedFile:
    def __init__(self, source: str, size, hashes: dict):
        self.source = source
        self.size: Optional[int] = size if isinstance(size, int) and size > 0 else None
        found = next(((name, hashes[name]) for name in ALGORITHMS if isinstance(hashes.get(name), str) and hashes[name]), None)
        self.algorithm, digest = found or (None, "")
        self.digest = digest.lower()

    @classmethod
    def modrinth(cls, file: dict) -> "PublishedFile":
        """Modrinth has hashes for every file, so one without is refused."""
        published = cls("Modrinth", file.get("size"), file.get("hashes") or {})
        if not published.algorithm:
            raise MismatchError("Modrinth didn't say what the file's hash is, so it can't be checked.")
        return published

    @classmethod
    def curseforge(cls, file: dict) -> "PublishedFile":
        """Some CurseForge files have no hash. Then the size has to match."""
        hashes: dict = {}
        for entry in file.get("hashes") or []:
            name, value = CURSEFORGE_ALGORITHMS.get(entry.get("algo")), entry.get("value")
            if not name or not isinstance(value, str) or not value:
                continue
            if hashes.setdefault(name, value.lower()) != value.lower():
                raise MismatchError("CurseForge gave two different hashes for the file, so it can't be checked.")
        published = cls("CurseForge", file.get("fileLength"), hashes)
        if not published.algorithm and published.size is None:
            raise MismatchError("CurseForge gave neither a hash nor a size for the file, so it can't be checked.")
        return published

    def checker(self) -> "Checker":
        return Checker(self)


class Checker:
    """Fed the download as it arrives. finish() raises MismatchError if it isn't the published file."""

    def __init__(self, published: PublishedFile):
        self.published = published
        self._size = 0
        self._hash = hashlib.new(published.algorithm, usedforsecurity=False) if published.algorithm else None

    def update(self, chunk: bytes) -> None:
        self._size += len(chunk)
        if self._hash:
            self._hash.update(chunk)

    def finish(self) -> None:
        published = self.published
        if published.size is not None and self._size != published.size:
            raise MismatchError(f"The download is {self._size} bytes, but {published.source} says it should be "
                                f"{published.size}. It wasn't used.")
        if self._hash and self._hash.hexdigest() != published.digest:
            raise MismatchError(f"The download doesn't match the hash {published.source} published for it. It wasn't used.")
