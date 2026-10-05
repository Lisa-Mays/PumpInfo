"""test setup: the backend modules sit one level up and pick their data
folder at import time, so point APPDATA at a throwaway folder first."""

import os
import sys
import tempfile
from pathlib import Path

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="pumpdash-test-")
os.environ.setdefault("PUMPDASH_DEMO", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
