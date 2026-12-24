"""Start only the portable database and object store for manual development."""

import sys
from pathlib import Path


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.launcher import main as launch

    launch(["--native", *sys.argv[1:]])


if __name__ == "__main__":
    main()
