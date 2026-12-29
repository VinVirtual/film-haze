"""Entry point. Puts the skill folder, and nothing from the current folder, on the path."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[0] = ROOT

if __name__ == "__main__":
    from engine.cli import main
    sys.exit(main())
