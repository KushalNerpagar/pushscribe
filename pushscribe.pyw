"""Launch PushScribe independently of the caller's working directory."""
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
os.chdir(root)
sys.path.insert(0, root.as_posix())

from src.app import main

if __name__ == "__main__":
    main()
