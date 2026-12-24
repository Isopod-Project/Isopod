"""Reads what Isopod needs from a Java world's level.dat, and changes single values in it.

level.dat is NBT: named, typed values inside compounds. Only the bytes of a changed value are
replaced. Everything else stays exactly as the game wrote it, also what Isopod doesn't know.
"""
import gzip
import struct
import zlib
from typing import Callable, Dict, List, Optional, Tuple

from . import safe_files

# It has a few KB. Modded ones list every block and can have some MB.
MAX_BYTES = 64 * 1024 * 1024
MAX_DEPTH = 200  # Minecraft allows 512

_END, _LONG, _STRING, _LIST, _COMPOUND = 0, 4, 8, 9, 10
_FIXED = {1: 1, 2: 2, 3: 4, 4: 8, 5: 4, 6: 8}
_ARRAYS = {7: 1, 11: 4, 12: 8}
_INTS = {1: ">b", 2: ">h", 3: ">i", 4: ">q"}

Path = Tuple[str, ...]


class LevelDatError(ValueError):
    """level.dat can't be read or changed. The message is safe to show."""


class LevelDat:
    def __init__(self, data: bytes):
        self._data = data
        # Path from the root -> type, start of the whole tag, start of its value, end
        self._tags: Dict[Path, Tuple[int, int, int, int]] = {}
        try:
            kind, _, at = self._name(0)
            if kind != _COMPOUND:
                raise LevelDatError("level.dat isn't a world's level.dat.")
            self._compound(at, (), 0)
        except (struct.error, IndexError, KeyError, UnicodeDecodeError) as e:
            raise LevelDatError("level.dat is damaged.") from e

    def _name(self, at: int) -> Tuple[int, str, int]:
        kind = self._data[at]
        if kind == _END:
            return kind, "", at + 1
        name, at = self._string(at + 1)
        return kind, name, at

    def _string(self, at: int) -> Tuple[str, int]:
        end = at + 2 + struct.unpack_from(">H", self._data, at)[0]
        if end > len(self._data):
            raise IndexError
        # As _packed writes it
        text = self._data[at + 2:end].replace(b"\xc0\x80", b"\0").decode("utf-8", "surrogatepass")
        return text.encode("utf-16-be", "surrogatepass").decode("utf-16-be", "surrogatepass"), end

    def _compound(self, at: int, path: Path, depth: int) -> int:
        while True:
            start = at
            kind, name, at = self._name(at)
            if kind == _END:
                return at
            value = at
            at = self._skip(kind, at, path + (name,), depth + 1)
            self._tags[path + (name,)] = (kind, start, value, at)

    def _skip(self, kind: int, at: int, path: Optional[Path], depth: int) -> int:
        """The end of a value. Compounds with a path are looked into, those in lists aren't."""
        if depth > MAX_DEPTH:
            raise LevelDatError("level.dat is nested too deeply.")
        if kind in _FIXED:
            at += _FIXED[kind]
        elif kind in _ARRAYS:
            at += 4 + self._count(at) * _ARRAYS[kind]
        elif kind == _STRING:
            at += 2 + struct.unpack_from(">H", self._data, at)[0]
        elif kind == _LIST:
            of, count = self._data[at], self._count(at + 1)
            at += 5
            if of in _FIXED:
                at += count * _FIXED[of]
            elif of != _END:
                for _ in range(count):
                    at = self._skip(of, at, None, depth + 1)
        elif kind == _COMPOUND:
            if path is not None:
                return self._compound(at, path, depth)
            while True:
                inner, _, at = self._name(at)
                if inner == _END:
                    return at
                at = self._skip(inner, at, None, depth + 1)
        else:
            raise KeyError(kind)
        if at > len(self._data):
            raise IndexError
        return at

    def _count(self, at: int) -> int:
        return max(0, struct.unpack_from(">i", self._data, at)[0])

    def __contains__(self, path: Path) -> bool:
        return path in self._tags

    def text(self, path: Path) -> Optional[str]:
        tag = self._tags.get(path)
        return self._string(tag[2])[0] if tag and tag[0] == _STRING else None

    def number(self, path: Path) -> Optional[int]:
        tag = self._tags.get(path)
        return struct.unpack_from(_INTS[tag[0]], self._data, tag[2])[0] if tag and tag[0] in _INTS else None

    def texts(self, path: Path) -> Optional[List[str]]:
        """A list of strings. An empty list can have any type."""
        tag = self._tags.get(path)
        if not tag or tag[0] != _LIST:
            return None
        of, count, at = self._data[tag[2]], self._count(tag[2] + 1), tag[2] + 5
        if not count:
            return []
        if of != _STRING:
            return None
        found = []
        for _ in range(count):
            value, at = self._string(at)
            found.append(value)
        return found

    def _splice(self, start: int, end: int, value: bytes) -> "LevelDat":
        return LevelDat(self._data[:start] + value + self._data[end:])

    def with_text(self, path: Path, value: str) -> "LevelDat":
        """The same with another string, if it has one there."""
        if self.text(path) is None:
            return self
        _, _, start, end = self._tags[path]
        return self._splice(start, end, _packed(value))

    def with_texts(self, path: Path, values: List[str]) -> "LevelDat":
        """The same with other strings in a list that's there."""
        if self.texts(path) is None:
            raise LevelDatError("level.dat has no such list.")
        _, _, start, end = self._tags[path]
        packed = b"".join(_packed(v) for v in values)
        return self._splice(start, end, struct.pack(">bi", _STRING if values else _END, len(values)) + packed)

    def without(self, path: Path) -> "LevelDat":
        tag = self._tags.get(path)
        return self._splice(tag[1], tag[3], b"") if tag else self

    @property
    def data(self) -> bytes:
        return self._data


def _packed(value: str) -> bytes:
    # Java's own UTF-8: characters above U+FFFF as two surrogates, and NUL as two bytes
    units = value.encode("utf-16-be", "surrogatepass")
    raw = "".join(map(chr, struct.unpack(f">{len(units) // 2}H", units))).encode("utf-8", "surrogatepass").replace(b"\0", b"\xc0\x80")
    if len(raw) > 0xFFFF:
        raise LevelDatError("That name is too long.")
    return struct.pack(">H", len(raw)) + raw


def read(path: str, root: str) -> LevelDat:
    """The level.dat at path, in a server's folder root. A LevelDatError if it isn't one."""
    try:
        with safe_files.open_inside(root, path) as f:
            raw = f.read(MAX_BYTES + 1)
        if raw[:2] == b"\x1f\x8b":
            unzip = zlib.decompressobj(31)
            raw = unzip.decompress(raw, MAX_BYTES + 1)
    except zlib.error as e:
        raise LevelDatError("level.dat is damaged.") from e
    except OSError as e:
        raise LevelDatError("level.dat can't be read.") from e
    if len(raw) > MAX_BYTES:
        raise LevelDatError("level.dat is too large.")
    return LevelDat(raw)


def change(path: str, root: str, edit: Callable[[LevelDat], LevelDat]) -> None:
    """Change the level.dat of a server that's stopped. A running one would write its own over it."""
    before = read(path, root)
    after = edit(before)
    if after.data != before.data:
        safe_files.write_bytes(path, gzip.compress(after.data), root)
