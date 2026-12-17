"""pytest configuration for the MOS 6502 test suite.

Makes both ``mos6502_sim`` (python/) and the ``tui`` package (repo root)
importable regardless of the working directory.
"""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "python"))
