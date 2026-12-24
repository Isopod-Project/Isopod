"""How a Java server's process is started: heap sizes, garbage collector and extra options (#56).

itzg/minecraft-server builds the command line as `java $JVM_XX_OPTS <Aikar's flags> $JVM_OPTS`,
unquoted, with -Xms and -Xmx in front of JVM_OPTS. A mistake in it only shows up as a server that
won't start, so the ones that are certain to do that are refused when the settings are saved.
"""
import re
from typing import Dict, List, Mapping, Optional, Set

from .server_memory import parse_memory

MEMORY_LABELS = {"MEMORY": "RAM", "MAX_MEMORY": "RAM", "INIT_MEMORY": "Initial RAM"}
DEFAULT_MEMORY = "1G"  # the image's
MAX_LENGTH = 8000

AIKAR = "USE_AIKAR_FLAGS"
# Variables that decide which garbage collector Java gets
COLLECTOR_ENV = ("JVM_XX_OPTS", "JVM_OPTS", AIKAR, "USE_MEOWICE_FLAGS", "USE_MEOWICE_ZGC_FLAGS")

# These take their value as the next word
TAKES_VALUE = {"--add-opens", "--add-exports", "--add-reads", "--add-modules", "--limit-modules",
               "--patch-module", "--upgrade-module-path", "--module-path", "-p"}
# These replace or skip starting the server
NOT_A_SERVER = {"-jar", "-cp", "-classpath", "--class-path", "-m", "--module", "-version", "--version",
                "-help", "--help", "-h", "-?", "-X", "--help-extra", "--dry-run", "--list-modules",
                "--validate-modules", "--describe-module", "-d"}
HEAP_SIZE_RE = re.compile(r"-Xm[sx]|-XX:(?:Initial|Max)HeapSize=")
COLLECTOR_RE = re.compile(r"-XX:([+-])Use(G1|Z|Shenandoah|Serial|Parallel|ConcMarkSweep|Epsilon)GC")


def _is_true(value: Optional[str]) -> bool:
    return str(value or "").lower() in ("true", "yes", "on", "1")


def java_size(value: str) -> str:
    """A memory size in the form Java takes: "1.5G" becomes "1536M". Raises ValueError with the reason."""
    value = value.strip()
    # The image takes 75% too, but that is a share of the whole computer: the container gets no limit without a size
    size = parse_memory(value)
    if size is None:
        raise ValueError("must be a size like 4G or 512M")
    if size < 2 * 1024 ** 2:
        raise ValueError("is too small. Add M or G to the number, like 4G")
    return value.upper() if re.fullmatch(r"\d+[KMG]?", value, re.IGNORECASE) else f"{size // 1024 ** 2}M"


def check_options(options: str) -> None:
    """Raise ValueError if Java can't start a server with these JVM_OPTS."""
    if len(options) > MAX_LENGTH:
        raise ValueError(f"The Java arguments can be at most {MAX_LENGTH} characters.")
    # Forge reads these from a file, where even a single quote swallows everything after it. Elsewhere it's an
    # ordinary character, so quotes never do what they do in a terminal.
    if '"' in options or "'" in options:
        raise ValueError("Java arguments can't contain quotes. The server splits them at every space, quoted or not.")
    words = iter(options.split())
    for word in words:
        if word in TAKES_VALUE:
            if next(words, "-").startswith("-"):
                raise ValueError(f"The Java argument {word} needs a value after it.")
        elif HEAP_SIZE_RE.match(word):
            raise ValueError(f"Set the server's memory with RAM and Initial RAM instead of {word}. "
                             "Isopod limits the server to the RAM it knows about.")
        elif word.partition("=")[0] in NOT_A_SERVER:
            raise ValueError(f"The server can't start with the Java argument {word}.")
        elif len(word) < 2 or word[0] not in "-@":
            raise ValueError(f"\"{word}\" isn't a Java argument. They start with a dash, like -XX:+UseZGC.")


def collectors(env: Mapping[str, str]) -> List[str]:
    """The garbage collectors Java is told to use. It refuses to start with more than one."""
    words = str(env.get("JVM_XX_OPTS") or "").split()
    if _is_true(env.get("USE_MEOWICE_FLAGS")) and _is_true(env.get("USE_MEOWICE_ZGC_FLAGS")):
        words.append("-XX:+UseZGC")
    elif _is_true(env.get(AIKAR)) or _is_true(env.get("USE_MEOWICE_FLAGS")):
        words.append("-XX:+UseG1GC")
    words += str(env.get("JVM_OPTS") or "").split()
    chosen: Set[str] = set()
    for match in filter(None, map(COLLECTOR_RE.fullmatch, words)):
        (chosen.add if match[1] == "+" else chosen.discard)(match[2])
    return sorted(chosen)


def apply_settings(env: Dict[str, str], old_env: Mapping[str, str]) -> None:
    """Check the settings that differ from old_env and put them in the form Java takes, in place.

    What was already there is left alone, so an unusual setup can still have its other settings changed.
    Raises ValueError with a message for the user.
    """
    changed = {key for key in (*MEMORY_LABELS, *COLLECTOR_ENV) if env.get(key) != old_env.get(key)}
    for key in MEMORY_LABELS:
        if key in changed and env.get(key):
            try:
                env[key] = java_size(env[key])
            except ValueError as e:
                raise ValueError(f"{MEMORY_LABELS[key]} {e}.")
    if changed & set(MEMORY_LABELS):
        memory = env.get("MEMORY") or DEFAULT_MEMORY
        # The image falls back to MEMORY for each of these
        initial, most = env.get("INIT_MEMORY") or memory, env.get("MAX_MEMORY") or memory
        if (parse_memory(initial) or 0) > (parse_memory(most) or float("inf")):
            raise ValueError(f"Initial RAM ({initial}) can't be more than the server's RAM ({most}).")
    if "JVM_OPTS" in changed and env.get("JVM_OPTS"):
        check_options(env["JVM_OPTS"])
    if changed & set(COLLECTOR_ENV):
        chosen = collectors(env)
        if len(chosen) > 1:
            raise ValueError(
                f"Java can only use one garbage collector, and these settings pick {len(chosen)}: "
                f"{', '.join(chosen)}. Change the Java preset, or remove the -XX:+Use...GC argument.")
