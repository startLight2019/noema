"""Lightweight interactive terminal UI (TUI) for Noema over SSH/CLI."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from typing import Any

import httpx

from noema.sdk import NoemaClient


def format_table(columns: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> str:
    """Format tabular rows into a clean ASCII/Unicode box-free table."""
    if not columns:
        return "(empty columns)"
    widths = [
        max([len(str(col)), *(len(str(r.get(col, ""))) for r in rows)], default=4)
        for col in columns
    ]
    header = " | ".join(str(col).ljust(w) for col, w in zip(columns, widths, strict=True))
    sep = "-+-".join("-" * w for w in widths)
    lines = [header, sep]
    for row in rows:
        lines.append(
            " | ".join(str(row.get(col, "")).ljust(w) for col, w in zip(columns, widths, strict=True))
        )
    return "\n".join(lines)


def run_single_command(
    client: NoemaClient,
    text: str,
    *,
    session_id: str,
    last_snapshot: dict[str, Any] | None,
) -> tuple[str, dict[str, Any] | None, bool]:
    """Process one TUI input line and return (output_text, next_snapshot, should_exit)."""
    cmd = text.strip()
    if not cmd:
        return "", last_snapshot, False
    if cmd in ("/quit", "/exit", "exit", "quit"):
        return "Bye.", last_snapshot, True
    if cmd == "/sql":
        if not last_snapshot:
            return "暂无已执行查询，请先输入业务问题。", last_snapshot, False
        compiled = last_snapshot.get("compiled") or {}
        sql = compiled.get("sql", "")
        digest = last_snapshot.get("snapshot_hash", "")
        return f"[{compiled.get('dialect', '')}] {sql}\nSHA-256: {digest}", last_snapshot, False
    if cmd.startswith("/docs "):
        query = cmd[6:].strip()
        hits = client.search_docs(query)
        if not hits:
            return "未命中相关口径文档。", last_snapshot, False
        formatted = [f"- [{h['source']} · {h['heading']}] {h['content']}" for h in hits]
        return "\n".join(formatted), last_snapshot, False
    if cmd.startswith("/model "):
        model_name = cmd[7:].strip()
        res = client.switch_model(model_name)
        return f"已切换模型为: {res.get('active_model')}", last_snapshot, False

    result = client.ask(cmd, session_id=session_id)
    if not result["ok"]:
        return f"[ERROR] {result['error']}", last_snapshot, False
    if result["clarification"]:
        clar = result["clarification"]
        opts = "\n".join(f"  - {o['label']}" for o in clar.get("options", []))
        return f"[待澄清] {clar.get('question')}\n{opts}", last_snapshot, False

    snap = result["snapshot"]
    cols = snap.get("columns") or []
    rows = snap.get("rows") or []
    source = snap.get("source", "governed")
    summary = snap.get("summary", "")
    table_str = format_table(cols, rows) if cols else "(no rows)"
    out = f"[{source}] {summary}\n{table_str}"
    return out, snap, False


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Noema interactive terminal UI (TUI).")
    parser.add_argument(
        "--url",
        default=os.environ.get("NOEMA_URL", "http://127.0.0.1:8090"),
        help="Noema API base URL",
    )
    parser.add_argument("--session", default="tui-session")
    parser.add_argument("--once", default="", help="Run one question non-interactively and exit")
    args = parser.parse_args(list(argv) if argv is not None else None)

    client = NoemaClient(base_url=args.url)
    last_snapshot: dict[str, Any] | None = None

    if args.once:
        out, _, _ = run_single_command(
            client, args.once, session_id=args.session, last_snapshot=last_snapshot
        )
        print(out)
        return 0

    health = client.health()
    print(
        f"Noema TUI · domain={health.get('domain')} · "
        f"mode={health.get('llm_mode')} · model={health.get('active_model')}"
    )
    print("指令: 直接输入问题 | /sql 查看SQL | /docs <词> 查口径 | /model <名> 切模型 | /quit 退出")

    while True:
        try:
            line = input("\nnoema> ")
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            return 0
        try:
            out, last_snapshot, should_exit = run_single_command(
                client, line, session_id=args.session, last_snapshot=last_snapshot
            )
            if out:
                print(out)
            if should_exit:
                return 0
        except (httpx.HTTPError, ValueError, RuntimeError) as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
