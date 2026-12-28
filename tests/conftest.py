import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
cache = Path(__file__).resolve().parents[1] / ".pytest_cache"
cache.mkdir(exist_ok=True)
os.environ["PYTEST_DEBUG_TEMPROOT"] = str(cache)
os.environ["MPLCONFIGDIR"] = str(cache / "mpl")
