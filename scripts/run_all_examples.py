"""Run every example live, in order. Needs a real ANTHROPIC_API_KEY in .env.

Usage: uv run scripts/run_all_examples.py [start_number]
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def main() -> int:
    start = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    failures = []
    for f in sorted(EXAMPLES.glob("[0-9]*.py")):
        if int(f.name[:2]) < start:
            continue
        print(f"\n{'=' * 60}\nRUNNING {f.name}\n{'=' * 60}")
        proc = subprocess.run([sys.executable, f.name], cwd=EXAMPLES)
        if proc.returncode != 0:
            failures.append(f.name)
    print(f"\n{'ALL PASSED' if not failures else 'FAILED: ' + ', '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
