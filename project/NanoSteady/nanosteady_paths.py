"""Repository-root locations for private, Git-ignored experiment artifacts."""

from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DATASETS_DIR = REPOSITORY_ROOT / "datasets" / "NanoSteady"
MODELS_DIR = REPOSITORY_ROOT / "models" / "NanoSteady"
AMMO_PROFILE = DATASETS_DIR / "profiles" / "ammo_hud_profile.json"
