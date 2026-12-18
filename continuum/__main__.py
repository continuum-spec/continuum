"""Allow running Continuum directly via `python3 -m continuum <command>` with zero installation."""

from .cli import main

if __name__ == "__main__":
    main()
