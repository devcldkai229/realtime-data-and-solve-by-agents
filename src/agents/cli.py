"""CLI: python -m agents.cli \"yêu cầu tiếng Việt\""""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from agents.ag0_supervisor import run_request


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("text", nargs="*", help="Yêu cầu tiếng Việt")
    args = p.parse_args(argv)
    text = " ".join(args.text).strip() or "Hãy chuẩn bị kế hoạch kiểm tra MOTOR_01 trước ca sản xuất tiếp theo"
    out = asyncio.run(run_request(text))
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
