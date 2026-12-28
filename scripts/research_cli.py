# -*- coding: utf-8 -*-
"""选品调研 CLI（V1.2 FR-017 / ACC-010）。

命令：/help、/tools、/clear、/cache、/exit；其它输入走 SelectionAgent.ask（意图路由 + 九步流程）。
用法：python scripts/research_cli.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.infrastructure import config  # noqa: E402
from contexts.selection.interface.agent import SelectionAgent  # noqa: E402
from contexts.selection.application import tools as tools_mod  # noqa: E402
from contexts.selection.domain.intent import INTENT_LABELS  # noqa: E402

HELP = """命令：
  /help    显示本帮助
  /tools   列出支持的意图与单工具
  /clear   清空当前会话上下文
  /cache   显示工具缓存条目数；/cache clear 清空缓存
  /exit    退出
其它输入：自然语言问题（完整调研 / 单工具 / 通用问答）"""


def main() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    agent = SelectionAgent()
    sid = "cli"
    print("选品调研 CLI（V1.2）· 输入 /help 查看命令，/exit 退出")
    while True:
        try:
            text = input("选品> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已退出。")
            break
        if not text:
            continue
        if text == "/exit":
            print("已退出。")
            break
        if text == "/help":
            print(HELP)
            continue
        if text == "/tools":
            print("意图与单工具：")
            for k, label in INTENT_LABELS.items():
                print(f"  - {k}: {label}")
            continue
        if text == "/clear":
            agent._sessions.pop(sid, None)
            print("会话上下文已清空。")
            continue
        if text.startswith("/cache"):
            if "clear" in text:
                print(f"已清空 {tools_mod.clear_cache()} 条工具缓存。")
            else:
                n = len(list(tools_mod.TOOLS_DIR.glob("*.json"))) if tools_mod.TOOLS_DIR.exists() else 0
                print(f"工具缓存：{n} 条（TTL {config.RESEARCH['tool_cache_hours']} 小时）。")
            continue
        try:
            res = agent.run("ask", {"message": text}, session_id=sid)
            d = res.data or {}
            md = d.get("report_markdown")
            if d.get("tool_result"):
                print(json.dumps(d["tool_result"], ensure_ascii=False, indent=2, default=str))
            elif md:
                print(md)
            else:
                print(d.get("reply") or res.summary)
            if d.get("stages"):
                print(f"\n[意图：{d.get('intent', {}).get('label', '完整调研')} · 报告 {d.get('run_id')} · 得分 {d['score']['total']} / {d['score']['grade']} 级]")
        except Exception as exc:  # noqa: BLE001
            print(f"[错误] {exc}")


if __name__ == "__main__":
    main()
