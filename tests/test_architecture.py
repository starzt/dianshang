# -*- coding: utf-8 -*-
"""架构约束测试（零依赖 AST 扫描，对应 .importlinter 契约）。

约束：
1. shared 为叶子：不得依赖 api / composition / contracts / contexts；
2. contracts 不得依赖 api / composition / contexts；
3. 限界上下文彼此独立：contexts.<A> 不得导入 contexts.<B>；
4. 上下文不得依赖 api / composition；
5. 每上下文分层：interface → application → domain；
   domain 不得依赖 application / interface / infrastructure；
   application 不得依赖 interface / api / composition；
6. domain 与 application 不得直接依赖 shared.infrastructure.database（状态库只能由 infrastructure 适配器访问）。
"""
from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTEXTS = ["customer_service", "selection", "supply_chain", "finance", "advertising", "forecast"]
LAYERS = ["domain", "application", "infrastructure", "interface"]


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    mods: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                mods.append(node.module)
    return mods


def _modules(root: str) -> list[Path]:
    return [p for p in (ROOT / root).rglob("*.py") if "__pycache__" not in p.parts]


def _rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


class TestArchitecture(unittest.TestCase):
    def test_shared_is_leaf(self):
        for p in _modules("shared"):
            for m in _imports(p):
                top = m.split(".")[0]
                self.assertNotIn(top, ("api", "composition", "contracts", "contexts"), f"{_rel(p)} -> {m}")

    def test_contracts_not_outer(self):
        for p in _modules("contracts"):
            for m in _imports(p):
                self.assertNotIn(m.split(".")[0], ("api", "composition", "contexts"), f"{_rel(p)} -> {m}")

    def test_contexts_independent(self):
        for ctx in CONTEXTS:
            for p in _modules(f"contexts/{ctx}"):
                for m in _imports(p):
                    if m.startswith("contexts."):
                        other = m.split(".")[1]
                        self.assertEqual(other, ctx, f"跨上下文导入：{_rel(p)} -> {m}")
                    self.assertNotIn(m.split(".")[0], ("api", "composition"), f"{_rel(p)} -> {m}")

    def test_layers(self):
        for ctx in CONTEXTS:
            for layer in LAYERS:
                files = list((ROOT / "contexts" / ctx / layer).rglob("*.py"))
                self.assertTrue(any(f.name != "__init__.py" for f in files), f"{ctx}/{layer} 缺少实现文件")
            for p in _modules(f"contexts/{ctx}/domain"):
                for m in _imports(p):
                    self.assertNotIn(m.split(".")[0], ("api", "composition"), f"{_rel(p)} -> {m}")
                    if m.startswith("contexts."):
                        parts = m.split(".")
                        if parts[1] == ctx and parts[2] in ("application", "interface", "infrastructure"):
                            self.fail(f"domain 依赖外层：{_rel(p)} -> {m}")
                    self.assertNotIn(".application", m, f"domain 依赖应用层：{_rel(p)} -> {m}")
                    self.assertNotIn(".interface", m, f"domain 依赖接口层：{_rel(p)} -> {m}")
            for p in _modules(f"contexts/{ctx}/application"):
                for m in _imports(p):
                    self.assertNotIn(m.split(".")[0], ("api", "composition"), f"{_rel(p)} -> {m}")
                    self.assertNotIn(".interface", m, f"application 依赖接口层：{_rel(p)} -> {m}")
            for p in _modules(f"contexts/{ctx}/interface"):
                for m in _imports(p):
                    self.assertNotIn(m.split(".")[0], ("api", "composition"), f"{_rel(p)} -> {m}")

    def test_domain_and_application_no_db(self):
        for ctx in CONTEXTS:
            for layer in ("domain", "application"):
                for p in _modules(f"contexts/{ctx}/{layer}"):
                    for m in _imports(p):
                        self.assertNotEqual(m, "shared.infrastructure.database", f"{_rel(p)} 直接访问状态库")
                        self.assertFalse(m.startswith("shared.infrastructure.database."), f"{_rel(p)} 直接访问状态库")

    def test_interface_agents_registered_for_all_contexts(self):
        from composition.registry import list_agents
        ids = {a["id"] for a in list_agents()}
        self.assertEqual(ids, {"customer_service", "supply_chain", "selection", "finance", "advertising", "forecast"})
        for ctx in CONTEXTS:
            files = list((ROOT / "contexts" / ctx / "interface").glob("agent.py"))
            self.assertEqual(len(files), 1, f"{ctx} 缺少 interface/agent.py")
            self.assertIn("class ", files[0].read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
