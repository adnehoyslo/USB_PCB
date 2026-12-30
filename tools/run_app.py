"""Startfil for den ferdige appen (PyInstaller) og for `python run_app.py`."""
import sys

from pc_app.main import main

if __name__ == "__main__":
    sys.exit(main())
