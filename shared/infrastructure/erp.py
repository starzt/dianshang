# -*- coding: utf-8 -*-
"""ERP OpenAPI 只读客户端。

数据来源：ERP接口测试记录.xlsx（Base URL: https://47.107.76.124/lingxing-erp，账号 admin）。
约束：
- 仅允许 GET 白名单接口 + POST /api/auth-server/oauth/access-token（取 token），绝不发送任何写请求；
- 请求失败按错误封套解析并抛出 ERPError / ERPUnavailable，不返回伪造数据；
- 响应按「路径 + 参数」落盘缓存（data/cache/erp），TTL 见 config.ERP_CACHE_TTL，force=True 可强制刷新。
"""
from __future__ import annotations

import hashlib
import json
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable

from shared.infrastructure import config


class ERPError(Exception):
    def __init__(self, message: str, status: int = 0, code: Any = None, path: str = ""):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.path = path

    def to_dict(self) -> dict:
        return {"message": self.message, "status": self.status, "code": self.code, "path": self.path}


def _now_iso() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


class ERPClient:
    def __init__(self) -> None:
        self.base_url = config.ERP["base_url"]
        self.app_id = config.ERP["app_id"]
        self.app_secret = config.ERP["app_secret"]
        self.timeout = float(config.ERP["timeout"])
        self.cache_dir = config.CACHE_DIR / "erp"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._token: str | None = None
        self._token_exp: float = 0.0
        self._login_blocked_until: float = 0.0
        self._last_login_error: ERPError | None = None
        self._lock = threading.RLock()
        self._mem: dict[str, tuple[float, dict]] = {}
        self._ssl = None if config.ERP["verify_ssl"] else ssl._create_unverified_context()
        self._load_token()

    # ------------------------------------------------------------------
    # Token
    # ------------------------------------------------------------------
    @property
    def _token_file(self) -> Path:
        return self.cache_dir / "_token.json"

    def _load_token(self) -> None:
        try:
            raw = json.loads(self._token_file.read_text(encoding="utf-8"))
            if raw.get("expires_at", 0) > time.time() + 30 and raw.get("base_url") == self.base_url:
                self._token = raw["access_token"]
                self._token_exp = float(raw["expires_at"])
        except Exception:  # noqa: BLE001 - 无有效 token 时重新登录
            self._token = None

    @staticmethod
    def _retry_after_seconds(exc: urllib.error.HTTPError, raw: str) -> int:
        """解析 429 的 Retry-After / 中文冷却提示；默认 300 秒。"""
        try:
            v = exc.headers.get("Retry-After") if exc.headers else None
            if v and str(v).strip().isdigit():
                return max(1, int(str(v).strip()))
        except Exception:  # noqa: BLE001
            pass
        m = re.search(r"(\d+)\s*(分钟|分|秒)", raw or "")
        if m:
            n = int(m.group(1))
            return max(1, n * 60 if m.group(2).startswith("分") else n)
        return 300

    def _login(self) -> str:
        """POST /api/auth-server/oauth/access-token 获取 access_token（唯一允许的 POST）。

        失败保护：缺少凭据时不发请求；429/401 进入冷却并复用上次错误，避免并发或重复请求放大限流。
        """
        if not self.app_id or not self.app_secret:
            raise ERPError("ERP 凭据未配置：请在环境变量或项目根目录 .env 中设置 ERP_APP_ID / ERP_APP_SECRET",
                           503, code="ERP_CREDENTIALS_MISSING", path=config.ERP_TOKEN_PATH)
        now = time.time()
        if now < self._login_blocked_until and self._last_login_error is not None:
            wait = max(1, int(self._login_blocked_until - now) + 1)
            raise ERPError(f"{self._last_login_error.message}（登录冷却中，请约 {wait} 秒后重试）",
                           self._last_login_error.status, code=self._last_login_error.code, path=config.ERP_TOKEN_PATH)
        url = self.base_url + config.ERP_TOKEN_PATH
        body = json.dumps({"appId": self.app_id, "appSecret": self.app_secret}).encode("utf-8")
        req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=min(self.timeout, 30), context=self._ssl) as resp:
                payload = json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            err = ERPError(f"ERP 登录失败（HTTP {exc.code}）：{raw[:200]}", exc.code, path=config.ERP_TOKEN_PATH)
            self._last_login_error = err
            if exc.code == 429:
                self._login_blocked_until = now + self._retry_after_seconds(exc, raw)
            elif exc.code in (401, 403):
                self._login_blocked_until = now + 30
            raise err from None
        except ERPError:
            raise
        except Exception as exc:  # noqa: BLE001
            err = ERPError(f"ERP 登录请求失败：{type(exc).__name__}: {exc}", 0, path=config.ERP_TOKEN_PATH)
            self._last_login_error = err
            self._login_blocked_until = now + 10
            raise err from None
        if payload.get("code") not in (0, None) or not (payload.get("data") or {}).get("access_token"):
            err = ERPError(f"ERP 登录返回异常：{str(payload)[:200]}", 0, code=payload.get("code"), path=config.ERP_TOKEN_PATH)
            self._last_login_error = err
            raise err
        data = payload["data"]
        token = data["access_token"]
        expires_in = float(data.get("expires_in") or 7200)
        expires_at = time.time() + max(60.0, expires_in - 120)
        self._token, self._token_exp = token, expires_at
        self._login_blocked_until = 0.0
        self._last_login_error = None
        # §12.3：Token 仅保存在进程内存，不再明文写入磁盘缓存
        return token

    def token(self, force: bool = False) -> str:
        with self._lock:
            if force or not self._token or time.time() >= self._token_exp:
                return self._login()
            return self._token

    def refresh_token(self, seen_token: str | None) -> str:
        """单飞刷新：若其他请求已刷新出不同的新 token，则直接复用，避免并发重复登录。"""
        with self._lock:
            if self._token and self._token != seen_token and time.time() < self._token_exp:
                return self._token
            return self._login()

    # ------------------------------------------------------------------
    # 底层请求（只读保护）
    # ------------------------------------------------------------------
    def _request(self, method: str, path: str, params: dict | None = None, retries: int = 2) -> dict:
        if method != "GET":
            raise ERPError("只读保护：本项目仅允许 GET 请求", 405, code="READ_ONLY", path=path)
        if path not in config.ERP_GET_PATHS:
            raise ERPError(f"接口不在只读白名单内：{path}", 403, code="NOT_ALLOWED", path=path)
        url = self.base_url + path
        if params:
            clean = {k: v for k, v in params.items() if v is not None and v != ""}
            if clean:
                url += "?" + urllib.parse.urlencode(clean)
        last_err: Exception | None = None
        for attempt in range(retries + 1):
            try:
                tok = self.token()
                req = urllib.request.Request(url, method="GET", headers={
                    "Authorization": f"Bearer {tok}", "Accept": "application/json",
                })
                with urllib.request.urlopen(req, timeout=self.timeout, context=self._ssl) as resp:
                    raw = resp.read().decode("utf-8", "replace")
                try:
                    return json.loads(raw)
                except ValueError:
                    raise ERPError(f"ERP 返回非 JSON 内容（{path}）：{raw[:160]}", 502, path=path) from None
            except urllib.error.HTTPError as exc:
                raw = exc.read().decode("utf-8", "replace")
                if exc.code == 401 and attempt == 0:
                    self.refresh_token(tok)
                    continue
                try:
                    body = json.loads(raw)
                except ValueError:
                    body = {"message": raw[:200]}
                msg = body.get("message") or f"HTTP {exc.code}"
                raise ERPError(f"ERP 接口错误（{path}，HTTP {exc.code}）：{msg}", exc.code, code=body.get("code"), path=path) from None
            except ERPError:
                raise
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                if attempt < retries:
                    time.sleep(0.8 * (attempt + 1))
                    continue
        raise ERPError(f"ERP 接口暂不可用（{path}）：{type(last_err).__name__}: {str(last_err)[:160]}", 0,
                       code="UNAVAILABLE", path=path)

    # ------------------------------------------------------------------
    # 缓存
    # ------------------------------------------------------------------
    def _key(self, path: str, params: dict | None, extra: str = "") -> str:
        canonical = json.dumps(params or {}, ensure_ascii=False, sort_keys=True, default=str)
        raw = f"{path}|{canonical}|{extra}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:24]

    def _cache_file(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def _ttl(self, path: str, ttl: float | None) -> float:
        if ttl is not None:
            return ttl
        return float(config.ERP_CACHE_TTL.get(path, config.DEFAULT_CACHE_TTL))

    def _read_cache(self, key: str, ttl: float) -> dict | None:
        if not config.ERP["cache_enabled"]:
            return None
        now = time.time()
        mem = self._mem.get(key)
        if mem and now - mem[0] < ttl:
            return mem[1]
        fp = self._cache_file(key)
        if not fp.exists():
            return None
        try:
            raw = json.loads(fp.read_text(encoding="utf-8"))
            if now - float(raw.get("fetched_at", 0)) < ttl:
                self._mem[key] = (float(raw["fetched_at"]), raw["data"])
                return raw["data"]
        except Exception:  # noqa: BLE001
            return None
        return None

    def _write_cache(self, key: str, path: str, params: dict | None, data: dict) -> None:
        if not config.ERP["cache_enabled"]:
            return
        now = time.time()
        self._mem[key] = (now, data)
        try:
            self._cache_file(key).write_text(json.dumps({
                "path": path, "params": params or {}, "fetched_at": now, "fetched_at_iso": _now_iso(), "data": data,
            }, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def get(self, path: str, params: dict | None = None, ttl: float | None = None, force: bool = False) -> dict:
        """GET 单个接口（带缓存）。返回原始响应 dict。"""
        key = self._key(path, params)
        if not force:
            cached = self._read_cache(key, self._ttl(path, ttl))
            if cached is not None:
                return cached
        data = self._request("GET", path, params)
        self._write_cache(key, path, params, data)
        return data

    def get_meta(self, path: str, params: dict | None = None) -> dict:
        """返回缓存时间等元信息（用于界面显示数据新鲜度）。"""
        key = self._key(path, params)
        fp = self._cache_file(key)
        if fp.exists():
            try:
                raw = json.loads(fp.read_text(encoding="utf-8"))
                return {"fetched_at": raw.get("fetched_at_iso"), "age_seconds": round(time.time() - raw.get("fetched_at", 0), 1)}
            except Exception:  # noqa: BLE001
                pass
        return {"fetched_at": None, "age_seconds": None}

    def paged(self, path: str, params: dict | None = None, page_size: int | None = None, max_items: int | None = None,
              ttl: float | None = None, force: bool = False, progress: Callable[[int, int], None] | None = None) -> dict:
        """分页拉取：返回 {"items": [...], "total": int, "pages_fetched": int, "complete": bool}。"""
        base_params = dict(params or {})
        page_size = int(page_size or config.ERP["page_size"])
        extra = f"paged:{page_size}:{max_items}"
        key = self._key(path, base_params, extra)
        full_cache_key = f"{key}:full"
        if not force:
            cached = self._read_cache(full_cache_key, self._ttl(path, ttl))
            if cached is not None:
                return cached
        items: list[dict] = []
        total = 0
        pages_fetched = 0
        offset = 0
        complete = False
        while True:
            q = dict(base_params)
            # 部分接口对 limit 上限敏感（返回 400 分页参数越界）：自动降档
            if total > 0:
                q["limit"] = max(1, min(page_size, total - offset))
            else:
                q["limit"] = page_size
            q["offset"] = offset
            # 分页内部不使用 get() 的缓存（已在聚合层缓存），避免半截缓存
            try:
                page = self._request("GET", path, q)
            except ERPError as exc:
                if page_size > 10 and (("分页" in (exc.message or "")) or exc.status == 503 or "范围较大" in (exc.message or "")):
                    page_size = max(10, page_size // 2)
                    continue
                raise
            pages_fetched += 1
            batch = page.get("items") or []
            total = int(page.get("total") or len(batch))
            items.extend(batch)
            if progress:
                progress(len(items), total)
            if max_items is not None and len(items) >= max_items:
                items = items[:max_items]
                complete = len(items) >= total
                break
            if not batch or len(items) >= total or offset + len(batch) >= total:
                complete = len(items) >= total
                break
            offset += len(batch)
            if pages_fetched > 6000:  # 安全阀
                break
        result = {"items": items, "total": total, "pages_fetched": pages_fetched, "complete": complete,
                  "fetched_at": _now_iso()}
        self._write_cache(full_cache_key, path, base_params, result)
        return result

    # ------------------------------------------------------------------
    # 便捷方法
    # ------------------------------------------------------------------
    def health(self, force: bool = False) -> dict:
        return self.get("/api/health", force=force)

    def me(self, force: bool = False) -> dict:
        return self.get("/api/v1/me", force=force).get("data", {})

    def invalidate(self, path: str | None = None) -> int:
        """清除本地缓存（仅本地缓存，不影响 ERP 数据）。"""
        removed = 0
        for fp in self.cache_dir.glob("*.json"):
            if fp.name == "_token.json":
                continue
            if path:
                try:
                    raw = json.loads(fp.read_text(encoding="utf-8"))
                    if raw.get("path") != path:
                        continue
                except Exception:  # noqa: BLE001
                    continue
            try:
                fp.unlink()
                removed += 1
            except OSError:
                pass
        self._mem.clear()
        return removed

    def cache_summary(self) -> dict:
        files = [p for p in self.cache_dir.glob("*.json") if p.name != "_token.json"]
        latest = 0.0
        total_bytes = 0
        for p in files:
            try:
                total_bytes += p.stat().st_size
                latest = max(latest, p.stat().st_mtime)
            except OSError:
                pass
        return {"entries": len(files), "size_kb": round(total_bytes / 1024, 1),
                "latest_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(latest)) if latest else None}


_client: ERPClient | None = None
_client_lock = threading.Lock()


def get_client() -> ERPClient:
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                _client = ERPClient()
    return _client


def reset_client() -> None:
    global _client
    with _client_lock:
        _client = None
