"""tui - Textual TUI debugger for the Verilated MOS 6502 SoC.

Adds <repo>/python to sys.path so ``mos6502_sim`` can be imported regardless
of the working directory, then re-exports the application class.
"""

from pathlib import Path
import sys

_REPO_ROOT = Path(__file__).resolve().parents[1]
_PKG_DIR = _REPO_ROOT / "python"
if _PKG_DIR.is_dir() and str(_PKG_DIR) not in sys.path:
    sys.path.insert(0, str(_PKG_DIR))

from .app import Mos6502DebuggerApp  # noqa: E402

__all__ = ["Mos6502DebuggerApp"]
__version__ = "0.1.0"
