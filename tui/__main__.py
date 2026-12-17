"""Entry point: python -m tui [--bin PATH] [--addr 0x0200]"""

from .app import main

if __name__ == "__main__":
    raise SystemExit(main())
