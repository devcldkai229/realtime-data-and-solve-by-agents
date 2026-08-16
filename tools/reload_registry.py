"""Bump mapping revision so normalizer reloads without restart."""

from __future__ import annotations

import os
import time

ROOT = os.path.join(os.path.dirname(__file__), "..", "domain_pack")
REV = os.path.join(ROOT, ".mapping_rev")


def main() -> None:
    os.makedirs(ROOT, exist_ok=True)
    with open(REV, "w", encoding="utf-8") as f:
        f.write(str(time.time()))
    print(f"bumped {REV}")


if __name__ == "__main__":
    main()
