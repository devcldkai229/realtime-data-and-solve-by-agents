#!/usr/bin/env python3
"""
audit.py — Kiểm tra tĩnh các ràng buộc cứng của SEAL Smart Ops.

Chạy:  python tools/audit.py            # quét ./src và ./tools
       python tools/audit.py --path .   # quét thư mục khác
       python tools/audit.py --json     # xuất JSON để đưa vào CI

Không thay thế được review của người, nhưng bắt được 15 lỗi
phổ biến nhất khi sinh code bằng LLM cho kiến trúc này.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

# ──────────────────────────────────────────────────────────────────────────
# Định nghĩa luật
# ──────────────────────────────────────────────────────────────────────────

BLOCK = "BLOCK"   # phải sửa, không được merge
WARN = "WARN"     # cần xem lại
INFO = "INFO"     # gợi ý


@dataclass
class Rule:
    id: str
    severity: str
    title: str
    why: str
    fix: str
    pattern: str | None = None          # regex bắt lỗi
    scope: str = r".*\.py$"             # file nào áp dụng
    exclude_path: str | None = None     # bỏ qua path khớp
    must_exist: bool = False            # True = pattern PHẢI xuất hiện ít nhất 1 lần
    min_count: int = 1


RULES: list[Rule] = [
    # ── Kafka ────────────────────────────────────────────────────────────
    Rule("K01", BLOCK,
         "Dùng kafka-python thay vì confluent-kafka",
         "kafka-python thuần Python, chậm hơn 5–10 lần. Là bottleneck ở 10k msg/s.",
         "Đổi sang `from confluent_kafka import Producer, Consumer`",
         pattern=r"^\s*(from\s+kafka\b|import\s+kafka\b)"),

    Rule("K02", BLOCK,
         "Producer thiếu linger.ms",
         "linger.ms mặc định = 0 → mỗi message một request → throughput thấp 5–10 lần.",
         "Thêm \"linger.ms\": 5 vào config producer",
         pattern=r"linger\.ms",
         scope=r".*kafka_io\.py$|.*producer.*\.py$",
         must_exist=True),

    Rule("K03", BLOCK,
         "Bật auto-commit offset",
         "auto.commit làm ngữ nghĩa giao nhận không xác định. Phải commit thủ công SAU khi flush sink.",
         "Đặt \"enable.auto.commit\": False và commit tay",
         pattern=r"enable\.auto\.commit[\"']?\s*[:=]\s*True"),

    Rule("K04", WARN,
         "Producer thiếu acks=all",
         "acks=1 có thể mất dữ liệu khi leader chết ngay sau khi ack.",
         "Thêm \"acks\": \"all\"",
         pattern=r"[\"']acks[\"']\s*:\s*[\"']all[\"']",
         scope=r".*kafka_io\.py$",
         must_exist=True),

    Rule("K05", WARN,
         "Thiếu cooperative-sticky rebalance",
         "Rebalance kiểu eager làm cả group ngừng vài giây khi 1 consumer vào/ra.",
         "Thêm \"partition.assignment.strategy\": \"cooperative-sticky\"",
         pattern=r"cooperative-sticky",
         scope=r".*kafka_io\.py$",
         must_exist=True),

    # ── Thời gian & cửa sổ ───────────────────────────────────────────────
    Rule("T01", BLOCK,
         "Dùng time.time() trong logic cửa sổ",
         "Cửa sổ PHẢI chia theo event_time. Dùng giờ máy chủ → mạng trễ làm số liệu sai âm thầm.",
         "Dùng record.event_time. time.time() chỉ cho timeout/watchdog/tick().",
         pattern=r"\btime\.time\(\)",
         scope=r"src[/\\\\].*(windows|aggregat|features)\.py$"),

    Rule("T02", BLOCK,
         "Thiếu cơ chế idle timeout cho watermark",
         "Nguồn im lặng → max(event_time) đứng yên → watermark đứng → dashboard đóng băng.",
         "Trong tick(): nếu quá idle_timeout_s không có event, đẩy watermark theo processing time.",
         pattern=r"idle",
         scope=r".*windows\.py$",
         must_exist=True),

    Rule("T03", WARN,
         "Không thấy xử lý late data",
         "Dữ liệu đến trễ phải vào side-output, không được vứt im lặng.",
         "Thêm callback on_late → produce iot.late",
         pattern=r"on_late|iot\.late|LATE",
         scope=r".*windows\.py$",
         must_exist=True),

    # ── Toán học ─────────────────────────────────────────────────────────
    Rule("M01", BLOCK,
         "Tính phương sai bằng tổng bình phương",
         "Catastrophic cancellation: với áp suất ~1010 và phương sai 0.01, có thể ra phương sai ÂM.",
         "Dùng thuật toán Welford; merge bằng Chan–Golub–LeVeque.",
         pattern=r"(sum_sq|sum_x2|sumsq)\b|\bsum\s*\*\*\s*2\s*/\s*n\b"),

    Rule("M02", WARN,
         "Có thể đang recompute sliding window",
         "Duyệt lại buffer thô mỗi tick tốn gấp ~600 lần so với ghép pane.",
         "Sliding = merge N pane đã tính sẵn (monoid).",
         pattern=r"for\s+\w+\s+in\s+.*(buffer|window|deque|history).*:\s*$",
         scope=r".*(worker|features)\.py$"),

    Rule("M03", BLOCK,
         "Aggregate thiếu method merge()",
         "Không có merge thì không ghép pane được, và không phân tán được.",
         "Mọi class aggregate cần merge(other) và empty().",
         pattern=r"def\s+merge\s*\(",
         scope=r".*aggregates\.py$",
         must_exist=True, min_count=2),

    Rule("M04", WARN,
         "Dùng StandardScaler thay vì RobustScaler",
         "StandardScaler dùng mean/std — bị chính outlier làm hỏng.",
         "Đổi sang RobustScaler (median/IQR).",
         pattern=r"StandardScaler"),

    # ── Redis ────────────────────────────────────────────────────────────
    Rule("R01", BLOCK,
         "XADD thiếu approximate=True (dấu ngã ~)",
         "MAXLEN chính xác là O(N); MAXLEN ~ là O(1) amortized. Ở 10k msg/s là khác biệt sống còn.",
         "xadd(..., maxlen=1000, approximate=True)",
         pattern=r"\.xadd\((?:(?!approximate)[^)])*\)"),

    Rule("R02", WARN,
         "Có thể đang round-trip Redis từng lệnh",
         "6.000 lệnh/giây × 0,2ms = 1,2 giây mỗi giây → không kịp.",
         "Dùng pipeline(transaction=False).",
         pattern=r"for\s+.*:\s*\n\s*(await\s+)?\w*(redis|r)\.(set|xadd|hset|get)\(",
         scope=r".*\.py$"),

    # ── Database ─────────────────────────────────────────────────────────
    Rule("D01", BLOCK,
         "INSERT từng dòng vào Postgres",
         "Mỗi INSERT + commit là 1 fsync → ~200 dòng/giây. Cần batch để đạt 50.000.",
         "Dùng execute_values / executemany với page_size >= 500.",
         pattern=r"for\s+.*:\s*\n\s*(await\s+)?cur\.execute\(\s*[\"']INSERT"),

    Rule("D02", BLOCK,
         "INSERT thiếu ON CONFLICT DO UPDATE",
         "Không idempotent → replay nhân đôi dữ liệu, late data không hiệu chỉnh được.",
         "Thêm ON CONFLICT (entity_id, signal, window_type, ts) DO UPDATE SET ...",
         pattern=r"ON\s+CONFLICT",
         scope=r".*(sink|ts_sink)\.py$",
         must_exist=True),

    # ── Domain-agnostic ──────────────────────────────────────────────────
    Rule("G01", BLOCK,
         "Hard-code tên tín hiệu trong tầng xử lý/AI",
         "Domain chưa biết trước ngày thi. Tên tín hiệu phải đến từ Signal Registry.",
         "Đọc từ registry.numeric_signals thay vì viết cứng.",
         pattern=r"[\"'](temp_c|humidity_pct|pressure_hpa|rain_mmh|pm25|wind_ms)[\"']",
         scope=r"(stream|ai|agent)[/\\\\].*\.py$",
         exclude_path=r"(tests?|fixture|domain_pack|packs)"),

    Rule("G02", WARN,
         "Hard-code ngưỡng số",
         "Ngưỡng phải từ domain_pack YAML hoặc phân vị baseline.",
         "Đưa vào signals.yaml / guardrails.yaml.",
         pattern=r"if\s+\w+\s*[<>]=?\s*\d+\.?\d*\s*:",
         scope=r"^(?!.*tests?/).*(ai|agent)/.*\.py$"),

    # ── Agent ────────────────────────────────────────────────────────────
    Rule("A01", BLOCK,
         "Gọi LLM bên trong consumer loop của stream/detector",
         "Một lời gọi 5–30s × 500 record vượt max.poll.interval.ms → rebalance vô tận.",
         "LLM chạy ở service riêng, đọc topic riêng, bất đồng bộ.",
         pattern=r"(bedrock|gemini|openai|ollama|invoke_model|generate_content|chat\.completions)",
         scope=r".*(stream/worker|ai/detector_service)\.py$"),

    Rule("A02", BLOCK,
         "AG-3 Critic dùng cùng provider với AG-2",
         "Cùng model = cùng thiên lệch = cùng điểm mù → phê bình thành trang trí.",
         "Assert AG3_PROVIDER != AG2_PROVIDER lúc khởi động.",
         pattern=r"AG3_PROVIDER\s*!=\s*AG2_PROVIDER|assert.*AG3.*AG2",
         scope=r".*(agent/.*|config)\.py$",
         must_exist=True),

    Rule("A03", WARN,
         "Không thấy ràng buộc enum cho action_id",
         "action_id phải là enum đóng từ registry — chống ảo giác về mặt cấu trúc.",
         "Đưa \"enum\": REGISTRY.action_ids vào JSON schema của function calling.",
         pattern=r"enum",
         scope=r".*agent/(ag2_plan|llm|tools)\.py$",
         must_exist=True),

    # ── Chất lượng code chung ────────────────────────────────────────────
    Rule("C01", BLOCK,
         "except: pass — nuốt lỗi im lặng",
         "Lỗi bị nuốt là lỗi không bao giờ được sửa. Mọi exception phải log + tăng metric.",
         "except SpecificError as e: log.error(...); METRICS.inc(...)",
         pattern=r"except\s*(\w+\s*)?:\s*\n\s*pass\b",
         exclude_path=r"[\\/](tools|tests?|scripts?)[\\/]"),

    Rule("C02", WARN,
         "Dùng print thay vì structlog",
         "print không có cấu trúc, không gắn context, không đi vào log tập trung.",
         "Dùng structlog.get_logger().",
         pattern=r"^\s*print\(",
         exclude_path=r"[\\/](tools|tests?|scripts?)[\\/]"),

    Rule("C03", WARN,
         "Blocking call trong hàm async",
         "requests / time.sleep / psycopg sync chặn event loop.",
         "Dùng httpx.AsyncClient, asyncio.sleep, hoặc run_in_executor.",
         pattern=r"requests\.(get|post|put)\(|time\.sleep\(",
         exclude_path=r"[\\/](tools|tests?|scripts?)[\\/]"),

    Rule("C04", INFO,
         "Class giữ state thiếu __slots__",
         "Hot path với hàng nghìn instance: __slots__ giảm bộ nhớ ~40% và tăng tốc truy cập.",
         "Thêm __slots__ = (...).",
         pattern=r"__slots__",
         scope=r".*(aggregates|fastlane)\.py$",
         must_exist=True),
]


# ──────────────────────────────────────────────────────────────────────────
@dataclass
class Finding:
    rule: Rule
    path: str
    line: int
    snippet: str


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    files_scanned: int = 0

    def by_sev(self, sev: str) -> list[Finding]:
        return [f for f in self.findings if f.rule.severity == sev]


def iter_py(root: Path):
    skip = {".venv", "venv", "node_modules", ".git", "__pycache__",
            ".pytest_cache", ".mypy_cache", ".ruff_cache", "build", "dist", "tmp"}
    for p in root.rglob("*.py"):
        if not skip.isdisjoint(p.parts):
            continue
        if p.name == "audit.py":
            continue
        yield p


def run(root: Path) -> Report:
    rep = Report()
    files = list(iter_py(root))
    rep.files_scanned = len(files)

    # gom nội dung 1 lần
    contents: dict[Path, str] = {}
    for p in files:
        try:
            contents[p] = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass

    for rule in RULES:
        scope_re = re.compile(rule.scope)
        excl_re = re.compile(rule.exclude_path) if rule.exclude_path else None
        pat = re.compile(rule.pattern, re.MULTILINE) if rule.pattern else None
        if pat is None:
            continue

        in_scope = [p for p in contents
                    if scope_re.search(str(p))
                    and not (excl_re and excl_re.search(str(p)))]

        if rule.must_exist:
            total = sum(len(pat.findall(contents[p])) for p in in_scope)
            if in_scope and total < rule.min_count:
                rep.findings.append(Finding(
                    rule, ", ".join(str(p) for p in in_scope[:3]) or "(scope rỗng)",
                    0, f"(không tìm thấy `{rule.pattern}` — cần ≥{rule.min_count})"))
            continue

        for p in in_scope:
            text = contents[p]
            for m in pat.finditer(text):
                line_no = text[:m.start()].count("\n") + 1
                snippet = text.splitlines()[line_no - 1].strip()[:110]
                rep.findings.append(Finding(rule, str(p), line_no, snippet))

    return rep


def print_report(rep: Report) -> int:
    C = {"BLOCK": "\033[91m", "WARN": "\033[93m", "INFO": "\033[96m",
         "OK": "\033[92m", "R": "\033[0m", "B": "\033[1m", "D": "\033[2m"}

    print(f"\n{C['B']}{'═'*78}{C['R']}")
    print(f"{C['B']}  SEAL SMART OPS — KIỂM TRA RÀNG BUỘC KIẾN TRÚC{C['R']}")
    print(f"{C['B']}{'═'*78}{C['R']}")
    print(f"  Đã quét {rep.files_scanned} file Python\n")

    for sev, label in ((BLOCK, "PHẢI SỬA"), (WARN, "NÊN XEM LẠI"), (INFO, "GỢI Ý")):
        items = rep.by_sev(sev)
        if not items:
            continue
        print(f"{C[sev]}{C['B']}▌ {label} ({len(items)}){C['R']}")
        by_rule: dict[str, list[Finding]] = {}
        for f in items:
            by_rule.setdefault(f.rule.id, []).append(f)
        for rid, fs in sorted(by_rule.items()):
            r = fs[0].rule
            print(f"\n  {C[sev]}[{rid}]{C['R']} {C['B']}{r.title}{C['R']}")
            print(f"      {C['D']}Vì sao:{C['R']} {r.why}")
            print(f"      {C['D']}Sửa   :{C['R']} {r.fix}")
            for f in fs[:5]:
                loc = f"{f.path}:{f.line}" if f.line else f.path
                print(f"      {C['D']}→{C['R']} {loc}")
                if f.snippet:
                    print(f"        {C['D']}{f.snippet}{C['R']}")
            if len(fs) > 5:
                print(f"      {C['D']}… và {len(fs)-5} chỗ nữa{C['R']}")
        print()

    n_block = len(rep.by_sev(BLOCK))
    n_warn = len(rep.by_sev(WARN))
    print(f"{C['B']}{'─'*78}{C['R']}")
    if n_block == 0 and n_warn == 0:
        print(f"  {C['OK']}✓ Không phát hiện vi phạm.{C['R']}")
        print(f"  {C['D']}Lưu ý: đây chỉ là kiểm tra tĩnh. Vẫn cần chạy pytest và")
        print(f"  review logic — script không kiểm tra được tính đúng đắn toán học.{C['R']}")
    else:
        print(f"  {C[BLOCK]}{n_block} lỗi PHẢI SỬA{C['R']}   "
              f"{C[WARN]}{n_warn} chỗ NÊN XEM LẠI{C['R']}")
    print(f"{C['B']}{'─'*78}{C['R']}\n")
    return 1 if n_block else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default=".", help="thư mục gốc cần quét")
    ap.add_argument("--json", action="store_true", help="xuất JSON")
    a = ap.parse_args()

    rep = run(Path(a.path).resolve())

    if a.json:
        print(json.dumps({
            "files_scanned": rep.files_scanned,
            "findings": [{"rule": f.rule.id, "severity": f.rule.severity,
                          "title": f.rule.title, "path": f.path,
                          "line": f.line, "snippet": f.snippet}
                         for f in rep.findings]}, ensure_ascii=False, indent=2))
        return 1 if rep.by_sev(BLOCK) else 0

    return print_report(rep)


if __name__ == "__main__":
    sys.exit(main())