"""All tunable settings in one place. Change these during the live walkthrough."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_env():
    """Read KEY=value lines from .env into the environment (real env vars win)."""
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_env()

BASE_URL = os.environ.get("CRM_BASE", "https://analyst-assessment-production.up.railway.app")
API_URL = BASE_URL + "/api/v1"
TOKEN = os.environ.get("CRM_TOKEN", "")
SITE_URL = BASE_URL  # the Bellhaven website lives on the same host

STATE_DB = ROOT / "state" / "pipeline.db"
SNAPSHOT_DIR = ROOT / "state" / "snapshots"

# The parent account every website location should sit under.
PARENT_NAME = "Bellhaven Senior Living (Parent Account)"

# Matching thresholds (0..1). Address is the primary key for a facility; name is secondary.
ADDRESS_MATCH = 0.90      # normalized street similarity to count as the same address
NAME_MATCH = 0.80         # normalized name similarity to count as the same name

# Names that differ only cosmetically ("Healthcare Centre" vs "Health Care Center", "&" vs "and")
# count as the same name. Set True to also push the website's exact spelling into the CRM.
SYNC_COSMETIC_NAMES = False

# Website care offering -> CRM care_type picklist. First offering decides the primary care type.
CARE_MAP = {
    "Short-Term Rehabilitation & Nursing": "Skilled Nursing",
    "Skilled Nursing": "Skilled Nursing",
    "Assisted Living": "Assisted Living",
    "Memory Support": "Memory Care",
    "Memory Care": "Memory Care",
    "Independent Living": "Independent Living",
}

# SOP: an account with BOTH revenue history and open AR keeps its old parent; we create a new
# account and point chow_current_account at it. Values strictly greater than these trigger it.
CHOW_MIN_REVENUE = 0
CHOW_MIN_AR = 0

# Duplicate survivor override: website slug -> account_id to keep. Beats the survivor rule.
# Empty means the rule decides. Example (Kettering's Cedar Trail copy instead of Harborview's):
#   SURVIVOR_OVERRIDES = {"bellhaven-of-kettering": "001B7XZAA3AFALS9GP"}
SURVIVOR_OVERRIDES = {}

# Status for an account under Bellhaven that is gone from the website, with no other account at
# its address and no evidence of where it went. "Needs Review" (a human confirms) or "Inactive".
NOT_ON_SITE_STATUS = "Needs Review"

HTTP_TIMEOUT = 20
REVIEW_PORT = 5050
