"""Public product identity; internal identifiers remain stable across rebrands."""

import json
from pathlib import Path

BRAND = json.loads(
    (Path(__file__).resolve().parent / "assets/brand.json").read_text(encoding="utf-8")
)
PRODUCT_NAME = BRAND["name"]
