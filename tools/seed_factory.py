#!/usr/bin/env python3
"""Seed factory SQLite/Postgres tables."""

from __future__ import annotations

from factory_api.db import FactoryDB
from factory_api.seed import seed


def main() -> None:
    db = FactoryDB.from_env()
    seed(db)
    print("seeded factory db")


if __name__ == "__main__":
    main()
