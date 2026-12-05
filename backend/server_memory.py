"""Java heap settings and their container memory limits, in bytes."""
import re
from typing import Optional

MEMORY_UNITS = {"": 1, "B": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}


def parse_memory(value: Optional[str]) -> Optional[int]:
    """Convert a MEMORY setting such as "2G" or "512M" into bytes."""
    if not value:
        return None
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([BKMGT]?)B?\s*", str(value).upper())
    if not m:
        return None
    try:
        return int(float(m.group(1)) * MEMORY_UNITS[m.group(2)])
    except OverflowError:
        return None


def container_limit(memory: Optional[str]) -> Optional[int]:
    heap = parse_memory(memory)
    if not heap:
        return None
    limit = heap + max(heap // 4, 512 * 1024 ** 2)
    return limit if limit < 2 ** 63 else None
