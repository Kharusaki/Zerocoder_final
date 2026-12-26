"""CLI для проверки API и прогона тестовых входов из tests_data/inputs.jsonl."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import httpx

from app.core.config import MODEL_MAP, PROJECT_ROOT

DEFAULT_INPUTS = PROJECT_ROOT / "tests_data" / "inputs.jsonl"


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as file:
        for line_no, line in enumerate(file, 1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: невалидный JSON: {exc}") from exc
            rows.append(row)
    return rows


def run_tests(base_url: str, model: str | None, file_path: Path) -> int:
    rows = load_jsonl(file_path)
    payloads = [{**row, "model": model} if model else row for row in rows]
    item_ids: list[str] = []

    with httpx.Client(base_url=base_url, timeout=60.0) as client:
        print(f"Прогон {len(payloads)} входов → {base_url}/capture")
        for index, payload in enumerate(payloads, 1):
            resp = client.post("/capture", json=payload)
            if resp.status_code != 200:
                print(f"{index:>2} | HTTP {resp.status_code} | {resp.text}")
                return 1
            data = resp.json()
            item_ids.append(data["item_id"])
            print(
                f"{index:>2} | {data['item_type']:<4} | "
                f"needs_review={str(data['needs_review']):<5} | id={data['item_id']}"
            )
        audit = client.get("/audit_runs", params={"limit": 100}).json()

    audit_by_item: dict[str, str] = {}
    for run in audit:
        if run["action"] != "capture" or not run.get("error"):
            continue
        try:
            output = json.loads(run["output"])
        except (json.JSONDecodeError, TypeError):
            continue
        item_id = output.get("item_id")
        if item_id:
            audit_by_item[item_id] = run["error"]

    print("\nПричины ручной проверки из audit_runs:")
    shown = False
    for index, item_id in enumerate(item_ids, 1):
        reason = audit_by_item.get(item_id)
        if reason:
            print(f"  {index:>2}: {reason}")
            shown = True
    if not shown:
        print("  (нет)")
    return 0


def structure(base_url: str, text: str, model: str | None) -> int:
    with httpx.Client(base_url=base_url, timeout=60.0) as client:
        resp = client.post("/ai/structure", json={"text": text, "model": model})
        if resp.status_code != 200:
            print(f"HTTP {resp.status_code}: {resp.text}")
            return 1
        print(json.dumps(resp.json(), ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Проверка ядра сервиса")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run-tests", help="Прогнать tests_data/inputs.jsonl через /capture")
    run.add_argument("--file", type=Path, default=DEFAULT_INPUTS)
    run.add_argument("--model", choices=list(MODEL_MAP), default=None)

    struct = sub.add_parser("structure", help="Проверить /ai/structure на одном тексте")
    struct.add_argument("--text", required=True)
    struct.add_argument("--model", choices=list(MODEL_MAP), default=None)

    args = parser.parse_args()
    if args.command == "run-tests":
        return run_tests(args.base_url, args.model, args.file)
    return structure(args.base_url, args.text, args.model)


if __name__ == "__main__":
    sys.exit(main())
