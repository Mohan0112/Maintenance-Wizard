"""Central config. Sets env defaults so the db/storage modules pick them up."""
import os
from pathlib import Path

BASE = Path(__file__).resolve().parent
# DATA_DIR = bundled demo dataset (read-only seed). WORKSPACE_DIR = live, writable dataset
# the app actually analyses; it is seeded from DATA_DIR on first run and then driven by uploads.
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE / "data")))
WORKSPACE_DIR = Path(os.getenv("WORKSPACE_DIR", str(BASE / "workspace")))
MODELS_DIR = BASE / "models"; MODELS_DIR.mkdir(exist_ok=True)

os.environ.setdefault("DATABASE_URL", f"sqlite:///{BASE / 'maintenance.db'}")
os.environ.setdefault("OBJECT_STORE_DIR", str(BASE / "object_store"))

AUTH_SECRET = os.getenv("AUTH_SECRET", "dev-secret-change-me")
ANOMALY_WARN_Z = 2.0
ANOMALY_CRIT_Z = 4.0
