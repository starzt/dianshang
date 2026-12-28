# -*- coding: utf-8 -*-
"""电商智能运营中枢（真实 ERP 数据版）—— 启动入口。

用法：
    python run.py                 # 启动 http://127.0.0.1:8000 并自动打开浏览器
    python run.py --port 9000     # 指定端口
    python run.py --no-browser    # 不自动打开浏览器
    python run.py --reset-state   # 清空本地应用状态（会话/验收/调研记录），不影响 ERP 与缓存
    python run.py --warm          # 启动后在后台预取 ERP 数据到本地缓存
    python run.py --host 0.0.0.0  # 局域网可访问

说明：业务数据全部来自 ERP OpenAPI（只读，仅 GET + 取 token）；本地不保存/生成任何模拟业务数据。
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
import webbrowser

from shared.infrastructure import config
from shared.infrastructure.database import init_db


def _warm() -> None:
    """后台预取常用真实数据到本地缓存（不阻塞启动）。"""
    try:
        from shared.infrastructure import datasets as ds

        for fn in (ds.load_products, ds.load_inventory, ds.load_replenishment, ds.load_ap, ds.load_shipments):
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    parser = argparse.ArgumentParser(description="电商智能运营中枢（六大 Agent · 真实 ERP 数据）")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认 127.0.0.1")
    parser.add_argument("--port", type=int, default=8000, help="监听端口，默认 8000")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--reset-state", action="store_true", help="清空本地应用状态（chat / 验收 / 调研记录）")
    parser.add_argument("--warm", action="store_true", help="启动后在后台预取 ERP 数据到本地缓存")
    args = parser.parse_args()

    print("=" * 68)
    print("  跨境电商 Agent 平台 · DDD 限界上下文版（真实 ERP 数据版）")
    print("=" * 68)
    init_db(force=args.reset_state)
    print(f"[数据] 业务数据来源：ERP OpenAPI（只读） {config.ERP['base_url']}，账号 {config.ERP['app_id']}")
    print(f"[数据] 本地仅保存应用状态：{config.STATE_DB_PATH}；接口响应缓存：{config.CACHE_DIR / 'erp'}")
    if config.llm_enabled():
        print(f"[LLM ] 大模型增强：已启用（{config.LLM_CONFIG.get('provider')} · {config.LLM_CONFIG['model']}，输出经业务护栏校验）")
    else:
        print("[LLM ] 大模型增强：未检测到可用 Key（DEEPSEEK_API_KEY / QWEN_API_KEY / LLM_API_KEY），智能售后客服使用离线规则引擎")

    from api.main import create_server

    try:
        httpd = create_server(args.host, args.port)
    except OSError as exc:
        print(f"[错误] 端口 {args.port} 无法监听：{exc}。请更换端口，例如 python run.py --port {args.port + 1}")
        sys.exit(1)

    url = f"http://{'127.0.0.1' if args.host in ('0.0.0.0', '::') else args.host}:{args.port}"
    print(f"[服务] 控制台地址：{url}")
    print("[服务] 首次启动需从 ERP 同步真实数据（约 20-60 秒，取决于网络），之后命中本地缓存；按 Ctrl+C 停止")
    print("=" * 68)

    if args.warm:
        threading.Thread(target=_warm, daemon=True).start()
    if not args.no_browser:
        def _open() -> None:
            time.sleep(0.9)
            try:
                webbrowser.open(url)
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=_open, daemon=True).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[服务] 正在停止服务 ...")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
