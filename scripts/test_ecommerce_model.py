# -*- coding: utf-8 -*-
"""验收评测脚本（对应需求文档 15.3）。

用法：
    python scripts/test_ecommerce_model.py --model both
    python scripts/test_ecommerce_model.py --model lora
    python scripts/test_ecommerce_model.py --model base

说明：
- lora：本项目客服 Agent（真实 ERP 数据 + 业务护栏；检测到可用大模型 Key 时自动启用大模型润色 + 一致性校验，否则使用规则引擎）；
- base：离线模拟的通用基座模型回复，用于 ACC-012 对比演示；
- 18 条用例与通用能力探针锚定 ERP 真实订单 / 退货单 / 商品 SKU（data/test_cases.json）；
- 结果以 Markdown 保存至 output/test_results_*.md，并打印摘要。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.infrastructure import config  # noqa: E402
from composition import acceptance  # noqa: E402


def _write(name: str, content: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / name
    p.write_text(content, encoding="utf-8")
    return p


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass

    parser = argparse.ArgumentParser(description="电商智能客服验收评测（--model lora|base|both）")
    parser.add_argument("--model", choices=["lora", "base", "both"], default="both", help="评测对象")
    parser.add_argument("--output-dir", default=str(config.OUTPUT_DIR), help="报告输出目录，默认 output/")
    parser.add_argument("--no-persist", action="store_true", help="不写入数据库 acceptance_runs")
    args = parser.parse_args()
    out_dir = Path(args.output_dir)

    llm_note = f"已开启（{config.LLM_CONFIG.get('provider')} · {config.LLM_CONFIG['model']}，输出经护栏与一致性校验）" if config.llm_enabled() else "未配置（规则引擎 + 业务护栏）"
    print(f"[eval] 评测对象：{args.model}；业务数据源：ERP OpenAPI（只读，账号 {config.ERP['app_id']}）；LLM 增强：{llm_note}")

    if args.model == "both":
        result = acceptance.run_both(persist=not args.no_persist)
        lora_result = result
        lora_only = acceptance.run_acceptance("lora", persist=False)
        base = acceptance.run_acceptance("base", persist=False)
        p_lora = _write("test_results_lora.md", acceptance.to_markdown(lora_only), out_dir)
        p_base = _write("test_results_base.md", acceptance.to_markdown(base), out_dir)
        p_both = _write("test_results_both.md", acceptance.to_markdown(lora_result), out_dir)
        comp = result["comparison"]
        print(f"[lora] 用例 {comp['lora']['passed']}/{comp['lora']['total']}，检查点得分 {comp['lora']['score']}，"
              f"通用能力 {comp['lora']['general_passed']}/{comp['lora']['general_total']}")
        print(f"[base] 用例 {comp['base']['passed']}/{comp['base']['total']}，检查点得分 {comp['base']['score']}，"
              f"通用能力 {comp['base']['general_passed']}/{comp['base']['general_total']}")
        print(f"[diff] 用例通过 +{comp['delta_passed']}，检查点得分 +{comp['delta_score']}；ACC-012 对比：{'通过' if comp['acc_012_passed'] else '未通过'}")
        print(f"[out ] {p_lora}")
        print(f"[out ] {p_base}")
        print(f"[out ] {p_both}")
        sys.exit(0 if result.get("all_passed") else 2)

    result = acceptance.run_acceptance(args.model, persist=not args.no_persist)
    path = _write(f"test_results_{args.model}.md", acceptance.to_markdown(result), out_dir)
    print(f"[{args.model}] 用例 {result['passed']}/{result['total']}（{result['case_pass_rate']}%），检查点得分 {result['score']}，"
          f"通用能力 {sum(1 for g in result['general'] if g['passed'])}/{len(result['general'])}")
    for g in result["general"]:
        print(f"  - {g['id']} {g['name']}：{'通过' if g['passed'] else '未通过'} | {g['detail']}")
    print(f"[out ] {path}")
    failed = [c["test_id"] for c in result["cases"] if not c["passed"]]
    if failed:
        print(f"[fail] 未通过用例：{', '.join(failed)}")
    sys.exit(0 if result["passed"] == result["total"] else 2)


if __name__ == "__main__":
    main()
