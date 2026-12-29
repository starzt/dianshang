# -*- coding: utf-8 -*-
"""用户与角色（需求文档 §5 / §12.2）测试：角色目录、动作权限、无登录身份、管理员配置与维护面板。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if "DIANSHANG_STATE_DB" not in os.environ:
    os.environ["DIANSHANG_STATE_DB"] = str(ROOT / "data" / "test_roles_state.db")

from composition.registry import dispatch, get_agent, list_agents  # noqa: E402
from contracts.agent import AgentError  # noqa: E402
from shared.infrastructure import access_control, config, runtime_config  # noqa: E402


class TestRolesAndAccess(unittest.TestCase):
    def test_role_catalog_has_11_roles_and_all_actions_mapped(self):
        cat = access_control.role_catalog()
        self.assertEqual(len(cat["roles"]), 11)
        self.assertEqual(cat["default_role"], "admin")
        keys = {r["key"] for r in cat["roles"]}
        self.assertEqual(keys, {"seller_operator", "planner", "buyer", "viewer", "approver", "finance",
                                "ads_operator", "cs_agent", "safety_compliance", "admin", "maintainer"})
        self.assertEqual(set(cat["flows"]), {"选品调研", "供应链计划", "利润与对账", "广告与经营", "客服、退货与合规知识"})
        self.assertEqual(set((cat["approver_identities"] or {}).keys()), {"purchasing_manager", "finance_approver", "lead"})
        # 每个已注册 Agent 的每个动作都必须配置权限（防止新增动作漏配角色）
        missing = []
        for a in list_agents():
            for act in a.get("actions") or []:
                if (a["id"], act["name"]) not in access_control.ACTION_PERMISSIONS:
                    missing.append((a["id"], act["name"]))
        self.assertEqual(missing, [])
        self.assertEqual(len(cat["actions"]), len(access_control.ACTION_PERMISSIONS))

    def test_role_permission_matrix(self):
        def has(role, cap):
            return access_control.resolve_identity(role).has(cap)
        self.assertTrue(has("seller_operator", access_control.SELECTION_USE))
        self.assertFalse(has("seller_operator", access_control.SUPPLY_RUN))
        self.assertTrue(has("planner", access_control.SUPPLY_RUN) and has("planner", access_control.SUPPLY_RESUME))
        self.assertTrue(has("buyer", access_control.SUPPLY_RUN))
        self.assertFalse(has("buyer", access_control.SUPPLY_RESUME))
        for cap in (access_control.SUPPLY_RUN, access_control.SUPPLY_RESUME, access_control.SUPPLY_APPROVE,
                    access_control.SELECTION_USE, access_control.FINANCE_REVIEW, access_control.ADS_EXPERIMENT,
                    access_control.CS_CHAT, access_control.SYSTEM_ADMIN, access_control.SYSTEM_MAINTAIN):
            self.assertFalse(has("viewer", cap))
            self.assertTrue(has("viewer", access_control.READ))
        self.assertTrue(has("approver", access_control.SUPPLY_APPROVE) and has("approver", access_control.ADS_APPROVE_L2))
        self.assertTrue(has("finance", access_control.FINANCE_REVIEW))
        self.assertFalse(has("finance", access_control.SUPPLY_APPROVE))
        self.assertTrue(has("ads_operator", access_control.ADS_EXPERIMENT))
        self.assertFalse(has("ads_operator", access_control.ADS_APPROVE_L2))
        self.assertTrue(has("cs_agent", access_control.CS_CHAT) and has("cs_agent", access_control.CS_SAFETY))
        self.assertFalse(has("cs_agent", access_control.CS_COMPLIANCE))
        self.assertTrue(has("safety_compliance", access_control.CS_COMPLIANCE) and has("safety_compliance", access_control.CS_SAFETY))
        self.assertTrue(has("admin", access_control.SYSTEM_ADMIN) and has("admin", access_control.SYSTEM_MAINTAIN))
        self.assertTrue(has("maintainer", access_control.SYSTEM_MAINTAIN))
        self.assertFalse(has("maintainer", access_control.SYSTEM_ADMIN))
        with self.assertRaises(access_control.UnknownRole):
            access_control.resolve_identity("hacker")
        with self.assertRaises(access_control.UnknownRole):
            access_control.resolve_identity("approver", "unknown_approver")
        # 审批人默认子身份
        self.assertEqual(access_control.resolve_identity("approver").approver_label, "采购经理")
        self.assertEqual(access_control.resolve_identity("approver", "finance_approver").approval_actor, "财务")

    def test_dispatch_permission_enforcement(self):
        def err(role, agent, action, payload=None, approver=None):
            try:
                dispatch(agent, action, payload or {}, role=role, approver_identity=approver)
                return None
            except AgentError as exc:
                return exc.http_status, exc.code
        # 只读动作所有角色可看
        self.assertIsNone(err("viewer", "selection", "options"))
        self.assertIsNone(err("viewer", "supply_chain", "policy_versions"))
        self.assertIsNone(err("viewer", "customer_service", "rma_stages"))
        # 动作按角色授权：越权 403（先于 payload 校验）；授权通过后进入业务校验（非 403）
        self.assertEqual(err("viewer", "selection", "ask", {"message": ""}), (403, "FORBIDDEN"))
        self.assertEqual(err("seller_operator", "selection", "ask", {"message": ""}), (400, "INVALID_PAYLOAD"))
        self.assertEqual(err("viewer", "supply_chain", "run_pipeline", {}), (403, "FORBIDDEN"))
        self.assertEqual(err("buyer", "supply_chain", "run_pipeline", {}), (400, "INVALID_PAYLOAD"))
        self.assertEqual(err("buyer", "supply_chain", "resume_run", {"run_id": "x"}), (403, "FORBIDDEN"))
        self.assertEqual(err("viewer", "supply_chain", "cancel_po", {}), (403, "FORBIDDEN"))
        self.assertEqual(err("hacker", "selection", "options"), (400, "INVALID_ROLE"))
        # 客服：客服专员可生成草稿；查看者不可
        self.assertEqual(err("viewer", "customer_service", "chat", {"message": "你好"}), (403, "FORBIDDEN"))
        r = dispatch("customer_service", "chat", {"message": "你好", "persist": False, "use_llm": False}, role="cs_agent")
        self.assertTrue(r.data.get("reply"))
        # 财务：复核认定需财务角色
        self.assertEqual(err("viewer", "finance", "review_confirm", {"diff_ref": "O1", "confirmed_cause": "fx", "evidence_refs": ["r1"]}), (403, "FORBIDDEN"))
        r = dispatch("finance", "review_confirm", {"diff_ref": "O1", "confirmed_cause": "汇率差异", "evidence_refs": ["STL-1"]}, role="finance")
        self.assertEqual(r.data["status"], "confirmed")
        self.assertEqual(err("finance", "finance", "review_confirm", {"diff_ref": "O1", "confirmed_cause": "x"}), (400, "INVALID_PAYLOAD"))
        r = dispatch("finance", "dispute_evidence", {"diffs": [{"source_order_no": "O1", "difference": -50}]}, role="finance")
        self.assertEqual(r.data["count"], 1)
        # 安全/合规：合规预审仅安全合规（管理员除外），客服专员越权
        self.assertEqual(err("cs_agent", "customer_service", "compliance_precheck", {}), (403, "FORBIDDEN"))
        r = dispatch("customer_service", "compliance_precheck", {"product_features": {"category": "3C"}, "sales_region": "US"}, role="safety_compliance")
        self.assertEqual(r.data["status"], "不足")
        r = dispatch("customer_service", "triage_3c", {"message": "充电器发热冒烟"}, role="cs_agent")
        self.assertEqual(r.data["category"], "安全事件")

    def test_advertising_l2_experiment_approval_and_approver_identity(self):
        r = dispatch("advertising", "experiment", {"object": "C-ROLE", "budget_cap": 300}, role="ads_operator")
        exp_id = r.data["experiment_id"]
        self.assertEqual(r.data["approval_status"], "PENDING_APPROVAL")
        with self.assertRaises(AgentError) as ctx:
            dispatch("advertising", "approve_experiment", {"experiment_id": exp_id}, role="viewer")
        self.assertEqual(ctx.exception.http_status, 403)
        with self.assertRaises(AgentError) as ctx2:
            dispatch("advertising", "approve_experiment", {"experiment_id": exp_id}, role="ads_operator")
        self.assertEqual(ctx2.exception.http_status, 403)
        ap = dispatch("advertising", "approve_experiment", {"experiment_id": exp_id, "decision": "approve"}, role="approver", approver_identity="finance_approver")
        self.assertEqual(ap.data["approval_status"], "APPROVED")
        self.assertEqual(ap.data["approver_label"], "财务")
        with self.assertRaises(AgentError) as ctx3:
            dispatch("advertising", "approve_experiment", {"experiment_id": exp_id, "decision": "approve"}, role="approver")
        self.assertEqual(ctx3.exception.http_status, 400)

    def test_supply_approval_identity_injection(self):
        """审批人子身份注入 actor：财务子身份不能批准要求采购经理的审批单（403）。"""
        agent = get_agent("supply_chain")
        orch = agent._service._orch
        from contexts.supply_chain.domain import control
        ap = control.Approval("PO-ROLE-TEST", ["采购经理"])
        ap.submit()
        rid = "SUP-ROLE-TEST"
        orch.runs[rid] = {"run_id": rid, "_approval_obj": ap, "approval": ap.to_dict(), "status": "PENDING_APPROVAL",
                          "replenishment": {}, "purchase_order": {"po_id": "PO-ROLE-TEST"}}
        try:
            with self.assertRaises(AgentError) as ctx:
                dispatch("supply_chain", "approve_order", {"run_id": rid}, role="approver", approver_identity="finance_approver")
            self.assertEqual(ctx.exception.http_status, 403)
            self.assertEqual(ctx.exception.code, "PERMISSION_DENIED")
            self.assertEqual(ap.state, "PENDING")
        finally:
            orch.runs.pop(rid, None)

    def test_runtime_config_snapshot_and_whitelist(self):
        old_path = runtime_config.RUNTIME_PATH
        originals = {k: runtime_config.current(k) for k in ("profit_target_margin", "trends_timeout", "default_policy_version")}
        runtime_config.RUNTIME_PATH = Path(tempfile.gettempdir()) / "dianshang_roles_test_runtime.json"
        runtime_config.RUNTIME_PATH.unlink(missing_ok=True)
        try:
            snap = runtime_config.snapshot()
            self.assertEqual(len(snap["settings"]), 16)
            self.assertNotIn("api_key", snap["api_key"])
            self.assertTrue(snap["api_key"]["configured"] in (True, False))
            res = runtime_config.update({"profit_target_margin": 0.3, "crawler_timeout": 45}, role="admin")
            self.assertEqual(res["updated"]["profit_target_margin"], 0.3)
            self.assertAlmostEqual(config.RESEARCH["profit_target_margin"], 0.3)
            with self.assertRaises(runtime_config.RuntimeConfigError):
                runtime_config.update({"llm_api_key": "sk-test"}, role="admin")
            with self.assertRaises(runtime_config.RuntimeConfigError):
                runtime_config.update({"profit_target_margin": 0.3}, role="maintainer")  # 维护人员不可改利润目标
            res2 = runtime_config.update({"trends_timeout": 12, "llm_model": "deepseek-chat"}, role="maintainer")
            self.assertEqual(res2["updated"]["trends_timeout"], 12.0)
            with self.assertRaises(runtime_config.RuntimeConfigError):
                runtime_config.update({"profit_price_usd": -1}, role="admin")
            # 重新加载持久化
            runtime_config._apply_one("profit_target_margin", 0.25)
            loaded = runtime_config.load_and_apply()
            self.assertIn("profit_target_margin", loaded)
            self.assertAlmostEqual(config.RESEARCH["profit_target_margin"], 0.3)
        finally:
            for k, v in originals.items():
                runtime_config._apply_one(k, v)
            runtime_config.RUNTIME_PATH = old_path


class TestRoleHttpApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from api.main import create_server
        cls.old_runtime = runtime_config.RUNTIME_PATH
        runtime_config.RUNTIME_PATH = Path(tempfile.gettempdir()) / "dianshang_roles_http_runtime.json"
        runtime_config.RUNTIME_PATH.unlink(missing_ok=True)
        cls.httpd = create_server("127.0.0.1", 0)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        for k, v in (("profit_target_margin", 0.25), ("trends_timeout", 30.0), ("default_policy_version", "v1")):
            runtime_config._apply_one(k, v)
        runtime_config.RUNTIME_PATH.unlink(missing_ok=True)
        runtime_config.RUNTIME_PATH = cls.old_runtime

    def _req(self, method, path, body=None, role=None, approver=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if role:
            headers["X-Role"] = role
        if approver:
            headers["X-Approver-Identity"] = approver
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8")
            return e.code, json.loads(raw)

    def test_roles_catalog_admin_maintainer_and_public_options(self):
        # 完整角色目录与权限矩阵：管理员与维护人员可查看，其他角色 403
        code, data = self._req("GET", "/api/roles")
        self.assertEqual(code, 200)
        self.assertEqual(len(data["roles"]), 11)
        self.assertEqual(data["default_role"], "admin")
        self.assertGreater(len(data["actions"]), 50)
        code, data = self._req("GET", "/api/roles", role="maintainer")
        self.assertEqual(code, 200)
        self.assertEqual(len(data["roles"]), 11)
        for role in ("viewer", "planner", "buyer", "seller_operator", "approver",
                     "finance", "ads_operator", "cs_agent", "safety_compliance"):
            code, data = self._req("GET", "/api/roles", role=role)
            self.assertEqual(code, 403, f"角色 {role} 不应访问 /api/roles")
            self.assertEqual(data["error"]["code"], "FORBIDDEN")
        # 角色切换器使用精简公开选项，不含权限矩阵
        code, data = self._req("GET", "/api/role-options")
        self.assertEqual(code, 200)
        self.assertEqual(len(data["roles"]), 11)
        self.assertIn("admin", {r["key"] for r in data["roles"]})
        self.assertNotIn("actions", data)
        self.assertNotIn("permissions", data["roles"][0])

    def test_agent_permission_headers(self):
        code, data = self._req("POST", "/api/agent/selection", {"action": "ask", "payload": {"message": "帮我调研针织半身裙"}}, role="viewer")
        self.assertEqual(code, 403)
        self.assertEqual(data["error"]["code"], "FORBIDDEN")
        self.assertIn("查看者", data["error"]["message"])
        code, data = self._req("POST", "/api/agent/selection", {"action": "ask", "payload": {"message": ""}}, role="seller_operator")
        self.assertEqual(code, 400)  # 权限通过，进入业务参数校验
        code, data = self._req("POST", "/api/agent/selection", {"action": "options", "payload": {}}, role="hacker")
        self.assertEqual(code, 400)
        self.assertEqual(data["error"]["code"], "INVALID_ROLE")
        # 默认无头 = 管理员，兼容既有 API 调用
        code, data = self._req("POST", "/api/agent/selection", {"action": "options", "payload": {}})
        self.assertEqual(code, 200)

    def test_admin_config_and_maintenance_http(self):
        code, data = self._req("GET", "/api/admin/config")
        self.assertEqual(code, 200)
        self.assertEqual(len(data["config"]["settings"]), 16)
        code, data = self._req("GET", "/api/admin/config", role="maintainer")
        self.assertEqual(code, 403)
        code, data = self._req("POST", "/api/admin/config", {"settings": {"profit_target_margin": 0.32}}, role="admin")
        self.assertEqual(code, 200)
        self.assertAlmostEqual(data["config"]["settings"]["profit_target_margin"]["value"], 0.32)
        code, data = self._req("POST", "/api/admin/config", {"settings": {"llm_api_key": "sk-x"}}, role="admin")
        self.assertEqual(code, 400)
        self.assertIn("API Key", data["error"]["message"])
        code, data = self._req("GET", "/api/maintenance/status", role="viewer")
        self.assertEqual(code, 403)
        code, data = self._req("GET", "/api/maintenance/status", role="maintainer")
        self.assertEqual(code, 200)
        self.assertEqual(len(data["agents"]), 5)
        code, data = self._req("POST", "/api/maintenance/actions", {"action": "list_tools"}, role="maintainer")
        self.assertEqual(code, 200)
        self.assertEqual(len(data["agents"]), 5)
        code, data = self._req("POST", "/api/maintenance/actions", {"action": "set_policy_version", "version": "v2"}, role="maintainer")
        self.assertEqual(code, 200)
        self.assertEqual(data["updated"]["default_policy_version"], "v2")
        code, data = self._req("POST", "/api/maintenance/actions", {"action": "set_config", "settings": {"profit_target_margin": 0.1}}, role="maintainer")
        self.assertEqual(code, 400)  # 维护人员不可改利润目标
        code, data = self._req("POST", "/api/maintenance/actions", {"action": "set_config", "settings": {"trends_timeout": 18}}, role="maintainer")
        self.assertEqual(code, 200)
        code, data = self._req("POST", "/api/agent/advertising", {"action": "experiment", "payload": {"object": "HTTP-C", "budget_cap": 300}}, role="ads_operator")
        self.assertEqual(code, 200)
        exp_id = data["data"]["experiment_id"]
        code, data = self._req("POST", "/api/agent/advertising", {"action": "approve_experiment", "payload": {"experiment_id": exp_id, "decision": "approve"}}, role="approver", approver="lead")
        self.assertEqual(code, 200)
        self.assertEqual(data["data"]["approval_status"], "APPROVED")
        self.assertEqual(data["data"]["approver_label"], "负责人")


if __name__ == "__main__":
    unittest.main(verbosity=2)
