"""Content fingerprints for a single deployed server process."""
import hashlib
from functools import lru_cache
from pathlib import Path


def _digest(root: Path, extensions: set[str]) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.iterdir()):
        if path.suffix in extensions and path.is_file():
            checksum = hashlib.sha256(path.read_bytes()).hexdigest().upper()
            digest.update(f"{path.name}:{checksum}\n".encode("utf-8"))
    return digest.hexdigest().upper()


@lru_cache(maxsize=1)
def runtime_build_ids() -> tuple[str, str]:
    root = Path(__file__).resolve().parent
    # The local PowerShell launcher compares the first digest verbatim.
    return (_digest(root, {".py", ".json"}),
            _digest(root / "ui", {".css", ".html", ".js", ".svg"}))
