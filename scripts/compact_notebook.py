"""Save a notebook in compact form: one line per cell instead of one line per number.

What: rewrites an .ipynb with the same content; charts and results stay as they are.

Why: the interactive charts keep their data inside the file, and the usual layout puts every number
on its own line. That made 2 MB of chart data look like 50,000 changed lines.

Usage: uv run python scripts/compact_notebook.py notebooks/undercurrent_models.ipynb
"""

import json
import sys
from pathlib import Path


def compact(nb: dict) -> str:
    def line(x) -> str:
        return json.dumps(x, ensure_ascii=False, separators=(",", ":"))

    cells = ",\n".join(line(c) for c in nb["cells"])
    rest = ",\n".join(f"{line(k)}:{line(v)}" for k, v in nb.items() if k != "cells")
    return f'{{"cells":[\n{cells}\n],\n{rest}}}\n'


if __name__ == "__main__":
    path = Path(sys.argv[1])
    before = json.loads(path.read_text())
    text = compact(before)
    assert json.loads(text) == before
    path.write_text(text)
    print(f"{path}: {text.count(chr(10))} lines, {len(text) / 1e6:.1f} MB")
