"""Shared helpers for the benchmark and validation scripts in this directory."""

from __future__ import annotations

import hashlib
import platform
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BENCH_DIR = ROOT / "benchmarks" / "iscas85"
RESULTS_DIR = ROOT / "benchmarks" / "results"
SAMPLE_LIB = ROOT / "examples" / "sample.lib"

ISCAS85 = ["c432", "c499", "c880", "c1355", "c1908", "c2670", "c3540", "c5315", "c6288", "c7552"]

# Nangate 45nm Open Cell Library, typical corner, as shipped in the OpenSTA
# examples. It is downloaded on demand rather than committed: the file carries
# its own license header.
OPENSTA_COMMIT = "90e9816ed705782af45241dfac60649aac323154"
NANGATE_URL = (
    "https://raw.githubusercontent.com/The-OpenROAD-Project/OpenSTA/"
    f"{OPENSTA_COMMIT}/examples/nangate45_typ.lib.gz"
)
NANGATE_SHA256 = "7ee6c11d0c8964f9971ba28b879a6cad28e178f86911adda71ac0672ce00f7ef"
NANGATE_LIB = ROOT / ".cache" / "nangate45_typ.lib.gz"


def fetch_nangate(path: Path = NANGATE_LIB) -> Path:
    """Download the Nangate 45nm typical library once and check its hash."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        print(f"downloading {NANGATE_URL}", file=sys.stderr)
        with urllib.request.urlopen(NANGATE_URL) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != NANGATE_SHA256:
            raise RuntimeError("Nangate library download does not match the pinned SHA-256")
        path.write_bytes(data)
    return path


def bench_path(circuit: str) -> Path:
    return BENCH_DIR / f"{circuit}.bench"


def best_time(fn, repeat: int = 5):
    """Run ``fn`` ``repeat`` times; return (fastest wall time in seconds, last result)."""
    best, result = float("inf"), None
    for _ in range(repeat):
        start = time.perf_counter()
        result = fn()
        best = min(best, time.perf_counter() - start)
    return best, result


def machine_summary() -> str:
    return f"Python {platform.python_version()} on {platform.system()} {platform.machine()} ({platform.processor() or 'unknown CPU'})"


def markdown_table(headers: list[str], rows: list[list[object]], align: str | None = None) -> str:
    """``align`` is one character per column: ``l`` or ``r``."""
    align = align or "l" + "r" * (len(headers) - 1)
    rule = ["---:" if a == "r" else ":---" for a in align]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(rule) + " |"]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def write_result(name: str, text: str) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / name
    path.write_text(text, encoding="utf-8")
    return path


if __name__ == "__main__":
    print(fetch_nangate())
