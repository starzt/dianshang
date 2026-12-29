/* 核心：状态、API、壳层、路由、运营总览（真实 ERP 数据）、智能售后客服、智能供应链 */
(function () {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const icon = (name, size = 18, cls = '') => window.icon(name, size, cls);
  const num = (n, d = 0) => Number(n == null ? 0 : n).toLocaleString('zh-CN', { minimumFractionDigits: d, maximumFractionDigits: d });
  const yuan = (n, d = 0) => (n < 0 ? '-¥' : '¥') + num(Math.abs(Number(n || 0)), d);
  const wan = (n, d = 2) => (n < 0 ? '-¥' : '¥') + (Math.abs(Number(n || 0)) / 10000).toFixed(d) + ' 万';
  const pct = (x, d = 1, signed = false) => { const v = Number(x || 0) * 100; return (signed && v > 0 ? '+' : '') + v.toFixed(d) + '%'; };
  const nowHM = () => { const d = new Date(); return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };
  const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
  const CAT_LABEL = { product: '商品咨询', order: '订单咨询', logistics: '物流咨询', after_sales: '售后服务', promotion: '促销活动', complaint: '用户投诉', security: '安全边界', general: '通用咨询' };
  const CAT_BADGE = { product: 'b-info', order: 'b-brand', logistics: 'b-cyan', after_sales: 'b-violet', promotion: 'b-accent', complaint: 'b-danger', security: 'b-dark', general: 'b-neutral' };
  const badge = (text, cls = 'b-neutral', iconName) => `<span class="badge ${cls}">${iconName ? icon(iconName, 12) : ''}${esc(text)}</span>`;
  const engineLabel = (e) => ({ rule: '规则引擎 + 护栏', 'llm+guardrail': '大模型 + 护栏', 'rule-fallback': '规则回退', 'erp-data': 'ERP 真实数据', 'scoring-model': '评分模型', reconciliation: '对账引擎', optimization: '优化引擎', simulation: '模拟引擎', 'research-pipeline': '九步调研引擎', 'selection-qa': '选品问答引擎' }[e] || e || '规则引擎');

  // ------------------------------------------------------------------ 无登录身份（角色切换器，localStorage 持久化）
  const ROLE_STORE_KEY = 'dianshang_role_v1';
  const APPROVER_STORE_KEY = 'dianshang_approver_v1';
  function storedIdentity() {
    let role = 'admin', approver = 'purchasing_manager';
    try { role = localStorage.getItem(ROLE_STORE_KEY) || 'admin'; approver = localStorage.getItem(APPROVER_STORE_KEY) || 'purchasing_manager'; } catch (e) { /* ignore */ }
    return { role, approver_identity: approver };
  }
  function saveIdentity(role, approver) {
    try { localStorage.setItem(ROLE_STORE_KEY, role); localStorage.setItem(APPROVER_STORE_KEY, approver || 'purchasing_manager'); } catch (e) { /* ignore */ }
  }

  const State = {
    route: 'overview', health: null, overview: null, _token: 0,
    roles: null, roleOptions: null, identity: storedIdentity(), adminConfig: null, adminConfigError: null, maintenance: null, maintenanceError: null, maintTools: null,
    chat: { sid: 'cs-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6), messages: [], samples: null, loading: false, latest: null },
    supply: { tab: 'inventory', filter: 'all', expanded: null, data: null, planGroup: 'all', planPage: 1, planSize: 10, invPage: 1, invSize: 10, v12RunId: null },
    selection: { sid: 'sel-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6), options: null, result: null, history: [], loading: false, expanded: {}, messages: [], parsed: null },
    finance: { tab: 'caliber', lastBridge: null, calibers: null, lastDiffs: null, lastRecon: null },
    ads: { data: null, plan: null, budget: null, month: null, campaignPage: 1, campaignSize: 10 },
  };

  // ------------------------------------------------------------------ API
  async function request(method, path, body) {
    let resp;
    const headers = { 'Content-Type': 'application/json', 'X-Role': (State.identity && State.identity.role) || 'admin' };
    if (State.identity && State.identity.role === 'approver') headers['X-Approver-Identity'] = State.identity.approver_identity || 'purchasing_manager';
    try { resp = await fetch(path, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined }); }
    catch (e) { throw new Error('无法连接本地服务，请确认 run.py 正在运行'); }
    let data = null;
    try { data = await resp.json(); } catch (e) { data = null; }
    if (!resp.ok || (data && data.ok === false)) {
      const msg = (data && data.error && data.error.message) || `请求失败（HTTP ${resp.status}）`;
      const err = new Error(msg); err.code = data && data.error && data.error.code; err.status = resp.status; throw err;
    }
    return data;
  }
  const api = { get: (p) => request('GET', p), post: (p, b) => request('POST', p, b || {}), agent: (agent, action, payload, sessionId) => request('POST', `/api/agent/${agent}`, { action, payload: payload || {}, session_id: sessionId }) };
  const callAgent = api.agent;

  // ------------------------------------------------------------------ toast / modal
  function toast(message, type = '') {
    const root = $('#toast-root'); const el = document.createElement('div');
    el.className = 'toast ' + type;
    el.innerHTML = `${icon(type === 'error' ? 'alert' : type === 'success' ? 'check' : 'info', 16)}<span>${esc(message)}</span>`;
    root.appendChild(el);
    setTimeout(() => { el.style.opacity = '0'; el.style.transform = 'translateY(6px)'; el.style.transition = 'all .25s'; setTimeout(() => el.remove(), 260); }, 3600);
  }
  function openModal(title, html) {
    const root = $('#modal-root');
    root.innerHTML = `<div class="modal-backdrop" data-modal-backdrop><div class="modal" role="dialog" aria-modal="true">
      <div class="modal-head"><span>${title}</span><button class="icon-btn" data-modal-close aria-label="关闭">${icon('x', 18)}</button></div>
      <div class="modal-body">${html}</div></div></div>`;
    root.querySelector('[data-modal-backdrop]').addEventListener('click', (e) => { if (e.target === e.currentTarget) closeModal(); });
    root.querySelectorAll('[data-modal-close]').forEach((b) => b.addEventListener('click', closeModal));
  }
  function closeModal() { $('#modal-root').innerHTML = ''; }
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeModal(); });

  const loadingHTML = (text = '加载中…', sub = '') => `<div class="loading-block"><div class="spinner"></div><div>${esc(text)}</div>${sub ? `<div class="tiny faint" style="max-width:520px;text-align:center;line-height:1.7">${esc(sub)}</div>` : ''}</div>`;
  const errorHTML = (text) => `<div class="card"><div class="error-block">${icon('alert', 30)}<div><b>加载失败</b><br>${esc(text || '请稍后重试')}</div><button class="btn btn-ghost btn-sm" data-go="overview">${icon('refresh', 14)}返回总览</button></div></div>`;
  const token = () => ++State._token;
  const alive = (tk) => tk === State._token;
  const go = (route) => { if (location.hash === '#/' + route) window.dispatchEvent(new HashChangeEvent('hashchange')); else location.hash = '#/' + route; };

  // ------------------------------------------------------------------ navigation
  const NAV = [
    { section: '工作台', items: [{ route: 'overview', label: '运营总览', icon: 'dashboard' }] },
    { section: '五大 Agent', items: [
      { route: 'customer-service', label: '客服退货合规', icon: 'headset' },
      { route: 'supply-chain', label: '供应链计划', icon: 'supply', badge: 'supply' },
      { route: 'selection', label: '选品调研', icon: 'compass' },
      { route: 'finance', label: '利润与对账', icon: 'ledger', badge: 'finance' },
      { route: 'advertising', label: '广告与经营', icon: 'megaphone' },
    ] },
    { section: '平台治理', items: [{ route: 'roles', label: '用户与角色', icon: 'user' }] },
  ];
  const ROUTES = { overview: '运营总览', 'customer-service': '客服退货合规', 'supply-chain': '供应链计划', selection: '选品调研', finance: '利润与对账', advertising: '广告与经营', roles: '用户与角色' };

  function isAdmin() {
    return ((State.identity && State.identity.role) || 'admin') === 'admin';
  }
  function canViewRoles() {
    const role = (State.identity && State.identity.role) || 'admin';
    return role === 'admin' || role === 'maintainer';
  }

  function renderSidebar() {
    const k = (State.overview && State.overview.kpis) || {};
    const erpOk = State.health ? !!(State.health.erp && State.health.erp.ok) : null;
    const badges = {
      supply: k.urgent_replenishment ? `<span class="nav-badge">${k.urgent_replenishment}</span>` : '',
      finance: k.finance_attention ? `<span class="nav-badge">${k.finance_attention}</span>` : '',
    };
    // 「用户与角色」仅管理员与维护人员可见
    const nav = NAV.map((sec) => ({ ...sec, items: sec.items.filter((it) => it.route !== 'roles' || canViewRoles()) })).filter((sec) => sec.items.length);
    $('#sidebar').innerHTML = `
      <div class="brand"><div class="brand-logo">${icon('spark', 23)}</div>
        <div class="brand-text"><div class="brand-name">电商智能运营中枢</div></div></div>
      ${nav.map((sec) => `<div class="nav-section">${sec.section}</div>${sec.items.map((it) => {
        const bd = it.tag ? `<span class="nav-badge ghost">${it.tag}</span>` : (it.badge ? badges[it.badge] : '');
        return `<button class="nav-item ${State.route === it.route ? 'active' : ''}" data-route="${it.route}" title="${it.label}">${icon(it.icon, 19)}<span class="nav-label">${it.label}</span>${bd}</button>`;
      }).join('')}`).join('')}
      <div class="sidebar-foot"><div class="llm-card">
        <div class="llm-row"><span class="dot ${erpOk === false ? 'off' : ''}"></span>${erpOk === false ? '业务数据暂不可用' : '业务数据已连接'}</div>
      </div></div>`;
    $$('#sidebar .nav-item').forEach((b) => b.addEventListener('click', () => go(b.dataset.route)));
  }

  function roleList() {
    if (State.roles && State.roles.roles && State.roles.roles.length) return State.roles.roles;
    if (State.roleOptions && State.roleOptions.roles && State.roleOptions.roles.length) return State.roleOptions.roles;
    return [{ key: 'admin', label: '管理员' }];
  }

  function roleMeta() {
    const key = (State.identity && State.identity.role) || 'admin';
    return roleList().find((r) => r.key === key) || { key, label: key === 'admin' ? '管理员' : key, module: '—', description: '', needs: '', permissions: [] };
  }
  function approverIdentities() {
    return (State.roles && State.roles.approver_identities) || (State.roleOptions && State.roleOptions.approver_identities) || { purchasing_manager: { label: '采购经理' }, finance_approver: { label: '财务' }, lead: { label: '负责人' } };
  }
  function normalizeIdentity() {
    if (!State.roleOptions && !State.roles) return;
    const keys = roleList().map((r) => r.key);
    if (!keys.includes(State.identity.role)) State.identity.role = (State.roleOptions && State.roleOptions.default_role) || (State.roles && State.roles.default_role) || 'admin';
    const akeys = Object.keys(approverIdentities());
    if (!State.identity.approver_identity || !akeys.includes(State.identity.approver_identity)) State.identity.approver_identity = 'purchasing_manager';
    saveIdentity(State.identity.role, State.identity.approver_identity);
  }

  function renderRolesForbidden() {
    const v = $('#view');
    v.innerHTML = `<div class="card"><div class="error-block">${icon('shield', 30)}<div><b>无权限访问</b><br>「用户与角色」仅管理员与维护人员可查看；当前角色：${esc(roleMeta().label)}。请在顶部切换到「管理员」或「维护人员」后再访问。</div><button class="btn btn-ghost btn-sm" data-go="overview">${icon('refresh', 14)}返回总览</button></div></div>`;
    v.onclick = (e) => { const g = e.target.closest('[data-go]'); if (g) go(g.dataset.go); };
  }

  function renderTopbar() {
    const erp = (State.health && State.health.erp) || {};
    const erpOk = erp.ok !== false && State.health;
    const k = (State.overview && State.overview.kpis) || {};
    const latest = (State.overview && State.overview.dashboard_period) || null;
    const role = (State.identity && State.identity.role) || 'admin';
    const meta = roleMeta();
    const roles = roleList();
    const aIds = approverIdentities();
    const aSel = State.identity.approver_identity || 'purchasing_manager';
    $('#topbar').innerHTML = `
      <div class="crumb">工作台<span class="sep">/</span><b>${ROUTES[State.route] || ''}</b></div>
      <div class="top-right">
        <div class="role-switch" title="切换当前角色">
          <span class="chip role-chip">${icon('user', 14)}${esc(meta.label.split('（')[0])}</span>
          <select class="select role-select" id="role-select" aria-label="切换当前角色（无需登录）" title="切换当前用户角色（无需登录）">
            ${roles.map((r) => `<option value="${esc(r.key)}" ${r.key === role ? 'selected' : ''}>${esc(r.label)}</option>`).join('')}
          </select>
          ${role === 'approver' ? `<select class="select role-select" id="approver-select" aria-label="审批人身份" title="审批人子身份（采购经理 / 财务 / 负责人）">
            ${Object.entries(aIds).map(([k, v]) => `<option value="${esc(k)}" ${k === aSel ? 'selected' : ''}>${esc(v.label || k)}</option>`).join('')}
          </select>` : ''}
        </div>
        <span class="chip ${erpOk ? '' : 'chip-danger'}" title="业务数据源状态">${icon('database', 14)}${erpOk ? '业务数据已连接' : '业务数据不可用'}</span>
        <span class="chip date" title="ERP 看板当前期间">${icon('calendar', 14)}看板期间 ${esc(latest || '—')}</span>
        <button class="icon-btn" id="btn-refresh" title="刷新当前页面" aria-label="刷新">${icon('refresh', 17)}</button>
        <button class="icon-btn" id="btn-sync" title="重新同步数据" aria-label="同步">${icon('sync', 17)}</button>
      </div>`;
    const roleSel = $('#role-select');
    if (roleSel) roleSel.addEventListener('change', () => {
      State.identity.role = roleSel.value || 'admin';
      if (State.identity.role === 'approver') State.identity.approver_identity = State.identity.approver_identity || 'purchasing_manager';
      normalizeIdentity(); renderTopbar(); renderSidebar();
      toast(`已切换角色：${roleMeta().label}（后续请求按新角色校验）`, 'success');
      if (State.route === 'roles') {
        if (canViewRoles()) { if (window.Pages.roles) window.Pages.roles(); }
        else { State.roles = null; renderRolesForbidden(); }
      }
    });
    const apSel = $('#approver-select');
    if (apSel) apSel.addEventListener('change', () => {
      State.identity.approver_identity = apSel.value;
      saveIdentity(State.identity.role, apSel.value);
      renderTopbar();
      toast(`审批人身份：${(approverIdentities()[apSel.value] || {}).label || apSel.value}`, 'success');
      if (State.route === 'roles' && canViewRoles() && window.Pages.roles) window.Pages.roles();
    });
    const btn = $('#btn-refresh'); if (btn) btn.addEventListener('click', () => refreshRoute(true));
    const sync = $('#btn-sync');
    if (sync) sync.addEventListener('click', () => {
      openModal('重新同步数据', `<div class="notice info" style="margin-bottom:12px">${icon('info', 16)}<div>将重新从业务系统拉取最新数据，首次加载约需 20-60 秒。</div></div>
        <div class="flex" style="justify-content:flex-end"><button class="btn btn-ghost" data-modal-close>取消</button><button class="btn btn-primary" id="sync-confirm">${icon('sync', 15)}确认同步</button></div>`);
      const c = $('#sync-confirm'); if (c) c.addEventListener('click', async () => { c.disabled = true; c.innerHTML = '<span class="spinner sm"></span>正在同步…'; try { const r = await api.post('/api/refresh', { scope: 'all' }); toast('已开始重新同步数据…', 'success'); closeModal(); State.overview = null; State.health = null; initHealth(); refreshRoute(false); } catch (e) { toast(e.message || '同步失败', 'error'); c.disabled = false; } });
    });
  }

  function initHealth() { api.get('/api/health').then((h) => { State.health = h; renderSidebar(); renderTopbar(); }).catch(() => { renderSidebar(); renderTopbar(); }); }

  async function refreshOverview(force) {
    if (!State.overview || force) { const res = await api.get('/api/overview'); State.overview = res.data; renderSidebar(); }
    return State.overview;
  }

  async function onRoute() {
    const hash = (location.hash || '').replace(/^#\/?/, '').split('?')[0];
    const route = ROUTES[hash] ? hash : 'overview';
    State.route = route; document.body.dataset.route = route; renderSidebar(); renderTopbar(); window.scrollTo({ top: 0 });
    if (!State.overview) { refreshOverview(false).then(() => {}).catch((e) => { if (!State.health || State.health.erp == null) { /* ignore */ } }); }
    if (route === 'roles' && !canViewRoles()) { $('#view').onclick = null; renderRolesForbidden(); return; }
    const fn = window.Pages[route];
    if (!fn) { $('#view').innerHTML = errorHTML('页面不存在'); return; }
    $('#view').onclick = null; $('#view').onchange = null;
    await fn();
  }
  async function refreshRoute(silentToast) {
    const route = State.route;
    if (route === 'overview') State.overview = null;
    if (route === 'supply-chain') State.supply.data = null;
    if (route === 'selection') State.selection.options = null;
    if (route === 'finance') { State.finance.lastBridge = null; State.finance.lastDiffs = null; }
    if (route === 'advertising') { State.ads.data = null; State.ads.plan = null; State.ads.budget = null; State.ads.campaignPage = 1; }
    if (route !== 'customer-service') State.chat.latest = State.chat.latest;
    const fn = window.Pages[route]; if (fn) await fn();
    if (silentToast) toast('已刷新', 'success');
  }

  // ------------------------------------------------------------------ shared builders
  function kpiCard({ label, value, small, sub, iconName, tone = '', goRoute, title }) {
    return `<div class="kpi ${goRoute ? 'kpi-click' : ''}" ${goRoute ? `data-go="${goRoute}"` : ''} ${title ? `title="${esc(title)}"` : ''}>
      <div class="kpi-top"><span class="kpi-label">${esc(label)}</span><span class="kpi-icon ${tone}">${icon(iconName, 17)}</span></div>
      <div class="kpi-value">${value}${small ? `<small>${small}</small>` : ''}</div>
      <div class="kpi-sub">${sub || ''}</div></div>`;
  }
  function pageHead(title, desc, actionsHtml = '') {
    return `<div class="page-head"><div><h1 class="page-title">${title}</h1><p class="page-desc">${desc}</p></div><div class="page-actions">${actionsHtml}</div></div>`;
  }
  const notice = (text, type = '', iconName = 'info') => `<div class="notice ${type}">${icon(iconName, 16)}<div>${text}</div></div>`;

  window.Core = { State, api, callAgent, $, $$, esc, num, yuan, wan, pct, icon, badge, toast, openModal, closeModal, loadingHTML, errorHTML, token, alive, go, notice, kpiCard, pageHead, listPager, engineLabel, CAT_LABEL, CAT_BADGE, nowHM, WEEKDAYS, refreshOverview, renderSidebar, renderTopbar, refreshRoute };
  window.Pages = window.Pages || {};

  // =====================================================================
  // 1. 运营总览（真实 ERP 数据）
  // =====================================================================
  window.Pages.overview = async function renderOverview() {
    const view = $('#view'); const tk = token();
    view.innerHTML = loadingHTML('正在汇总经营数据…', '首次加载可能需要 10-40 秒，之后加载会更快。');
    let data;
    try { data = await refreshOverview(true); } catch (e) { if (alive(tk)) view.innerHTML = errorHTML(e.message); return; }
    if (!alive(tk)) return;
    const k = data.kpis;
    const ads = data.ads_brief || {}, am = ads.metrics || {};
    const fin = data.finance_brief || {}, sup = data.supply_brief || {};
    const sales = data.sales_monthly || [];
    const cats = data.category_inventory || [];
    const chart = Charts.lineChart({
      labels: sales.map((m) => m.month.slice(2)), height: 262,
      series: [{ name: '全店月订单量（单）', color: '#3b5bfd', values: sales.map((m) => m.orders), area: true }],
      yFormat: (v) => (v >= 10000 ? (v / 10000).toFixed(v % 10000 === 0 ? 0 : 1) + '万' : Math.round(v).toLocaleString()),
    });
    const catColors = ['#3b5bfd', '#ff6a3d', '#0f9f6e', '#8b5cf6', '#f59e0b', '#0ea5e9', '#e5487a', '#64748b'];
    const catTotal = cats.reduce((a, b) => a + b.value, 0) || 1;
    const donut = Charts.donut(cats.map((c, i) => ({ label: c.category, value: c.value, color: catColors[i % catColors.length] })), { centerValue: (catTotal / 10000).toFixed(1), centerLabel: '库存货值（万元）', size: 178 });
    const lr = k.last_research;
    const researchCard = lr ? `<div class="alert-item" data-go="selection" style="cursor:pointer;border-bottom:none;padding-bottom:0">
        <div class="alert-dot low">${icon('compass', 15)}</div><div class="grow"><div class="alert-title">${esc(lr.keyword || '')} · ${lr.total_score == null ? '—' : lr.total_score} 分 ${esc(lr.grade || '')} · ${esc(lr.recommendation || '')}</div>
        <div class="alert-detail">${esc(lr.created_at || '')} · 状态 ${esc(lr.status || '')} · 置信度 ${esc(lr.data_confidence || '—')}</div></div>${icon('chevronRight', 15)}</div>` : `<div class="empty" style="padding:12px 6px">尚未执行选品调研，<a href="#/selection" style="color:#2f49e0;font-weight:600">立即启动九步调研 →</a></div>`;
    const alertsHtml = (data.alerts || []).length ? data.alerts.map((a) => {
      const ic = a.type === 'inventory' ? 'box' : a.type === 'finance' ? 'ledger' : a.type === 'quality' ? 'shield' : 'alert';
      return `<div class="alert-item" data-go="${a.route}" style="cursor:pointer"><div class="alert-dot ${a.level === 'high' ? 'high' : a.level === 'low' ? 'low' : 'medium'}">${icon(ic, 15)}</div><div class="grow"><div class="alert-title">${esc(a.title)}</div><div class="alert-detail">${esc(a.detail)}</div></div>${icon('chevronRight', 15)}</div>`;
    }).join('') : `<div class="empty">当前没有需要处理的预警事项</div>`;
    const warnHtml = (data.warnings || []).length ? notice('部分板块数据降级：' + esc(data.warnings.join('；')), 'warn', 'alert') : '';
    view.innerHTML = `
      ${pageHead('运营总览', `经营数据驾驶舱：库存 ${num(k.sku_count)} 个 SKU、补货建议 ${num(sup.group_counts ? Object.values(sup.group_counts).reduce((a, b) => a + b, 0) : 0)} 条、应付 ${num(k.ap_count)} 笔，全部来自真实业务数据。`)}
      <div class="hero">
        <div class="hero-main">
          <h2>真实经营数据已接入，${(k.urgent_replenishment || 0) + (k.finance_attention || 0) > 0 ? `有 ${k.urgent_replenishment} 个紧急补货与 ${k.finance_attention} 项对账事项待关注` : '各项指标运行平稳'}</h2>
          <p>看板期间 ${esc(data.dashboard_period || '—')}。五大 Agent 已就绪，建议优先处理断货风险 SKU 与应付/发票差异。</p>
          <div class="hero-actions">
            <button class="btn btn-light" data-go="customer-service">${icon('headset', 15)}开始客服对话</button>
            <button class="btn btn-outline" data-go="supply-chain">${icon('supply', 15)}查看补货与货件</button>
            <button class="btn btn-outline" data-go="selection">${icon('compass', 15)}启动选品调研</button>
            <button class="btn btn-outline" data-go="finance">${icon('ledger', 15)}财务对账</button>
          </div>
          <div class="hero-stats">
            <div class="hero-stat">库存数量<b>${num(k.inventory_qty)} 件</b></div>
            <div class="hero-stat">可用库存<b>${num(k.inventory_available)} 件</b></div>
            <div class="hero-stat">库存货值<b>${wan(k.inventory_value, 1)}</b></div>
            <div class="hero-stat">待审批 / 待采购<b>${num(k.pending_approvals)} / ${num(k.pending_purchase)}</b></div>
          </div>
        </div>
        <div class="hero-side">
          <div class="hero-side-card"><div class="k">${icon('megaphone', 13)} 全量广告汇总</div><div class="v">${esc((am['ROAS'] || {}).value || '—')} <small>ROAS · ACOS ${esc((am['整体 ACOS'] || {}).value || '—')}</small></div></div>
          <div class="hero-side-card"><div class="k">${icon('alert', 13)} 待处理事项</div><div class="v">${num(k.urgent_replenishment)} <small>紧急补货 · 对账关注 ${num(k.finance_attention)} 项</small></div></div>
        </div>
      </div>
      ${warnHtml}
      <div class="kpi-grid">
        ${kpiCard({ label: '在册 SKU', value: num(k.sku_count), small: '个', iconName: 'box', tone: '', goRoute: 'supply-chain', sub: `库存 ${num(k.inventory_qty)} 件 · 可用 ${num(k.inventory_available)} 件` })}
        ${kpiCard({ label: '库存货值（成本口径）', value: (k.inventory_value / 10000).toFixed(1), small: '万元', iconName: 'wallet', tone: 't-accent', goRoute: 'supply-chain', sub: `待采购 ${num(k.pending_purchase)} · 待销售 ${num(k.pending_sales)} · 在途 ${num(k.shipping_quantity)}` })}
        ${kpiCard({ label: '紧急补货（ERP 看板）', value: num(k.urgent_replenishment), small: '个', iconName: 'alert', tone: 't-danger', goRoute: 'supply-chain', sub: `补货建议 ${num(k.replen_suggested_skus)} 个 SKU 有建议量 · 合计 ${num(k.replen_suggested_qty)} 件` })}
        ${kpiCard({ label: '对账异常 / 关注事项', value: num(k.finance_attention), small: '项', iconName: 'ledger', tone: 't-warn', goRoute: 'finance', sub: `高 ${num(k.finance_high)} 项 · 未验证应付凭证 ${num(k.ap_unverified)} 笔` })}
        ${kpiCard({ label: '全量广告 ROAS', value: esc((am['ROAS'] || {}).value || '—'), iconName: 'megaphone', tone: 't-violet', goRoute: 'advertising', sub: `花费 ${esc((am['广告花费'] || {}).value || '—')} · 归因销售 ${esc((am['广告销售额'] || {}).value || '—')}` })}
      </div>
      <div class="grid g-2-1 mt-16">
        <div class="card">
          <div class="card-head"><div><div class="card-title">${icon('trend', 17)}全店月订单量（近 12 个月）</div><div class="card-sub">来源：全店月销售统计（多币种合并计数）· 最新有数据月份 ${esc(k.sales_latest_month || '—')}</div></div><span class="badge b-brand">真实数据</span></div>
          <div class="card-body">${sales.length ? chart : '<div class="empty">暂无月销售数据</div>'}
            <div class="tiny faint" style="margin-top:8px">注：9 月以前包含历史批量订单（如大额耳机订单），10-11 月为近期零售订单，规模差异来自源系统订单批次；看板不做跨期同比结论。</div>
          </div>
        </div>
        <div class="card">
          <div class="card-head"><div><div class="card-title">${icon('pie', 17)}品类库存货值构成</div><div class="card-sub">ERP 库存 × 商品采购成本（按一级类目汇总）</div></div></div>
          <div class="card-body">
            ${cats.length ? `<div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap">
              <div style="width:164px;flex-shrink:0">${donut}</div>
              <div class="legend-list grow">${cats.slice(0, 6).map((c, i) => `<div class="legend-row"><i style="background:${catColors[i % catColors.length]}"></i><span class="nm" title="${esc(c.category)}">${esc(c.category)}</span><b>${c.share}%</b><span class="tiny faint">${wan(c.value, 1)}</span></div>`).join('')}</div></div>` : '<div class="empty">暂无库存品类数据</div>'}
          </div>
        </div>
      </div>
      <div class="section-head"><h2>五大 Agent</h2><span>全部基于真实业务数据</span></div>
      <div class="agent-grid">
        ${data.agents.map((a) => {
          const st = (data.agent_status || {})[a.id] || { headline: '就绪', detail: '' };
          const ico = a.icon === 'headset' ? 'cs' : a.icon === 'supply' ? 'supply' : a.icon === 'compass' ? 'selection' : a.icon === 'ledger' ? 'finance' : 'ads';
          return `<button class="agent-card" data-go="${a.route}">
            <div class="agent-top"><div class="agent-ico ico-${ico}">${icon(a.icon, 21)}</div>
              <div><div class="agent-name">${esc(a.name)}</div><div class="agent-tag">${esc(a.desc)}</div></div></div>
            <div class="agent-desc">${esc(({ customer_service: '依据 ERP 真实订单、退货单与商品数据回答六类问题；信息不足主动追问，不编造、不越权；ERP 不可用时返回降级提示。', supply_chain: '汇总 local/FBA/海外仓库存与批次质量，解读 ERP 补货建议并做 MOQ/覆盖天数复核，协同货件 ETA 与采购到货。', selection: '按九步流程执行选品调研：Amazon 搜索/Google Trends + ERP 商品成本、报价与库存，输出带置信度、缺失提示与终止规则的综合报告。', finance: '应付与采购单逐笔核对，应收、发票、汇率与利润报表口径检查。', advertising: '按统一口径计算 ROAS/ACOS/CPC/CVR，输出策略建议与预算分配测算。' }[a.id] || ''))}</div>
            <div class="agent-foot"><div class="agent-live">${esc(st.headline)}<small>${esc(st.detail || '')}</small></div><span class="agent-go">进入 ${icon('arrowRight', 14)}</span></div>
          </button>`;
        }).join('')}
      </div>
      <div class="grid g-2-1 mt-16">
        <div class="card">
          <div class="card-head"><div><div class="card-title">${icon('alert', 17)}待处理事项</div><div class="card-sub">聚合库存告警、紧急补货与对账异常，点击可直达对应工作台</div></div><span class="badge b-neutral">${(data.alerts || []).length} 项</span></div>
          <div class="card-body" style="padding-top:6px">${alertsHtml}</div>
        </div>
        <div class="card">
          <div class="card-head"><div><div class="card-title">${icon('compass', 17)}最近选品调研</div><div class="card-sub">最近一次选品调研结论，点击可进入选品分析</div></div></div>
          <div class="card-body">${researchCard}</div>
        </div>
      </div>`;
    view.onclick = (e) => { const g = e.target.closest('[data-go]'); if (g) go(g.dataset.go); };
  };

  // =====================================================================
  // 2. 智能售后客服（真实 ERP 数据）
  // =====================================================================
  const FALLBACK_SAMPLES = [
    { label: '商品价格材质', category: 'product', text: '男士纯棉圆领T恤（TS04-IV-2XL）多少钱？是什么材质？' },
    { label: '订单状态', category: 'order', text: '订单 CS-DEMO-20261119-001 现在是什么状态？发货了吗？' },
    { label: '物流查询', category: 'logistics', text: '订单 CS-DEMO-20261119-001 的快递到哪了？' },
    { label: '退款进度', category: 'after_sales', text: '订单 MY-DEMO-R001-SO 的退款申请现在到哪一步了？' },
    { label: '促销咨询', category: 'promotion', text: 'T恤现在有什么满减活动？买两件能便宜多少？' },
    { label: '投诉赔偿', category: 'complaint', text: '订单 MY-DEMO-R001-SO 退款太慢了，太气人了！你们必须赔偿我 100 元，不然我就去投诉！' },
  ];
  const SAMPLE_ORDER = ['product', 'order', 'logistics', 'after_sales', 'promotion', 'complaint'];

  function chatGroupedSamples() {
    const groups = {};
    (State.chat.samples || FALLBACK_SAMPLES).forEach((s) => { (groups[s.category] = groups[s.category] || []).push(s); });
    return groups;
  }

  window.Pages['customer-service'] = async function renderCustomerService() {
    const view = $('#view'); const tk = token();
    view.innerHTML = loadingHTML('正在准备客服工作台…');
    if (!State.chat.samples) {
      try { const res = await callAgent('customer_service', 'samples', {}); State.chat.samples = res.data.samples; }
      catch (e) { State.chat.samples = FALLBACK_SAMPLES.slice(); }
    }
    if (!alive(tk)) return;
    view.innerHTML = `
      ${pageHead('客服、退货与合规知识 Agent', '依据真实订单、退货单与商品数据回答商品、订单、物流、售后、促销、投诉六类问题；带来源草稿、RMA 与合规预审，不编造、不越权承诺，3C 安全信号立即升级。', `
        <span class="badge b-success">${icon('database', 12)}真实业务数据</span>
        <button class="btn btn-ghost btn-sm" id="cs-rules">${icon('file', 14)}业务规则与数据源</button>`)}
      <div class="cs-layout">
        <div class="card chat-card">
          <div class="chat-head">
            <div class="chat-avatar">${icon('bot', 21)}</div>
            <div><div class="chat-title">平台智能客服 <span class="badge b-accent">六类场景</span><span class="badge b-neutral">多轮上下文</span></div>
              <div class="chat-status" id="chat-status">在线 · 订单/退货/商品实时查询 ERP</div></div>
            <div class="chat-head-actions">
              <button class="btn btn-ghost btn-sm" id="cs-new">${icon('plus', 14)}新对话</button>
            </div>
          </div>
          <div class="chat-scroll" id="chat-scroll"></div>
          <div class="chat-foot">
            <div class="chat-suggest" id="chat-suggest"></div>
            <div class="chat-input">
              <textarea id="chat-input" rows="1" placeholder="请输入您的问题，例如：订单 CS-DEMO-20261119-001 现在是什么状态？" maxlength="800"></textarea>
              <button class="chat-send" id="chat-send" title="发送（Enter）" aria-label="发送">${icon('send', 17)}</button>
            </div>
            <div class="chat-hint"><span>Enter 发送 · Shift + Enter 换行</span><span id="chat-mode-hint">数据来自真实业务系统</span></div>
          </div>
        </div>
        <div class="cs-side">
          <div class="card">
            <div class="card-head"><div><div class="card-title">${icon('spark', 16)}示例问题</div><div class="card-sub">覆盖六类场景，全部锚定 ERP 真实订单/退货单/商品</div></div></div>
            <div class="card-body" style="padding-top:10px"><div class="side-scroll" id="cs-samples"></div></div>
          </div>
          <div class="card">
            <div class="card-head"><div><div class="card-title">${icon('layers', 16)}本轮处置信息</div><div class="card-sub">识别场景、业务依据与订单/退货摘要</div></div></div>
            <div class="card-body" id="cs-meta" style="padding-top:10px"></div>
          </div>
        </div>
      </div>
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('shield', 16)}退货率与 3C 安全分流</div><div class="card-sub">计算同口径数量退货率；3C 异常发热冒烟立即升级产品安全，不拆机指导、不下安全结论</div></div></div>
        <div class="card-body">
          <div class="flex flex-wrap" style="gap:8px;align-items:center">
            <span class="tiny muted">退货件数</span><input class="input" id="v12-ret" type="number" value="10" style="width:80px">
            <span class="tiny muted">同口径履约件数</span><input class="input" id="v12-ful" type="number" value="200" style="width:100px">
            <button class="btn btn-primary btn-sm" data-v12-rr>${icon('target', 14)}计算退货率</button>
            <input class="input" id="v12-3c" placeholder="3C 客诉原话，如：充电器发热冒烟" style="max-width:320px">
            <button class="btn btn-soft btn-sm" data-v12-3c-run>${icon('alert', 14)}安全分流</button>
          </div>
          <div id="v12-service-result" class="mt-12"></div>
        </div>
      </div>`;
    const ta = $('#chat-input'); const scroller = $('#chat-scroll');
    const sendNow = () => { const v = ta.value.trim(); if (!v || State.chat.loading) return; ta.value = ''; autoGrow(); chatSend(v); };
    $('#chat-send').addEventListener('click', sendNow);
    ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendNow(); } });
    ta.addEventListener('input', autoGrow);
    $('#cs-new').addEventListener('click', () => { State.chat.sid = 'cs-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6); State.chat.messages = []; State.chat.latest = null; State.chat.loading = false; renderChatMessages(); renderChatSide(); renderSuggest(); renderChatInputState(); ta.focus(); });
    $('#cs-rules').addEventListener('click', openRulesModal);
    view.onclick = (e) => {
      const s = e.target.closest('[data-send]'); if (s) { if (!State.chat.loading) chatSend(s.dataset.send); return; }
      if (e.target.closest('[data-v12-rr]')) { v12Service('return_rate'); return; }
      if (e.target.closest('[data-v12-3c-run]')) { v12Service('triage_3c'); return; }
    };
    function autoGrow() { ta.style.height = 'auto'; ta.style.height = Math.min(120, Math.max(24, ta.scrollHeight)) + 'px'; }
    renderChatMessages(); renderChatSide(); renderSuggest(); renderSamples(); renderChatInputState();
    setTimeout(() => { if ($('#chat-input')) $('#chat-input').focus(); }, 60);
  };

  async function v12Service(action) {
    const box = $('#v12-service-result'); if (!box) return;
    const payload = action === 'return_rate'
      ? { returned_qty: ($('#v12-ret').value === '' ? null : Number($('#v12-ret').value)),
          fulfilled_qty: ($('#v12-ful').value === '' ? null : Number($('#v12-ful').value)) }
      : { message: ($('#v12-3c').value || '').trim() };
    if (action === 'triage_3c' && !payload.message) { toast('请输入 3C 客诉原话', 'error'); return; }
    try {
      const r = await callAgent('customer_service', action, payload);
      const d = r.data || {};
      const headline = action === 'return_rate'
        ? `数量退货率：${d.return_rate === '未知' ? '未知' : Number(d.return_rate).toFixed(1) + '%'} · 置信度 ${d.confidence} · ${d.note}`
        : `分流：${d.category} · ${d.escalate ? '立即升级 ' + d.owner + '（不拆机指导、不下安全结论）' : '按对应处理方向跟进'} · 客户指令仅作待处理文本`;
      box.innerHTML = `<div class="notice ${(action === 'triage_3c' && d.escalate) ? 'danger' : 'info'}">${icon('shield', 15)}<div>${esc(headline)}</div></div>`;
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }

  function renderSamples() {
    const el = $('#cs-samples'); if (!el) return;
    const groups = chatGroupedSamples();
    el.innerHTML = SAMPLE_ORDER.map((cat) => {
      const list = groups[cat] || []; if (!list.length) return '';
      return `<div class="sample-cat">${icon('chevronRight', 12)}${CAT_LABEL[cat]}<span class="badge ${CAT_BADGE[cat]}" style="margin-left:auto">${list.length}</span></div>` + list.map((s) => `<button class="sample-q" data-send="${esc(s.text)}">${esc(s.text)}</button>`).join('');
    }).join('');
  }
  function renderSuggest() {
    const el = $('#chat-suggest'); if (!el) return;
    const asked = new Set(State.chat.messages.filter((m) => m.role === 'user').map((m) => m.content));
    const pool = (State.chat.samples || FALLBACK_SAMPLES).filter((s) => !asked.has(s.text));
    const picks = []; const seen = new Set();
    for (const s of pool) { if (picks.length >= 3) break; if (!seen.has(s.category)) { picks.push(s); seen.add(s.category); } }
    for (const s of pool) { if (picks.length >= 3) break; if (!picks.includes(s)) picks.push(s); }
    el.innerHTML = picks.map((s) => `<button class="suggest-chip" data-send="${esc(s.text)}" title="${esc(s.text)}">${esc(s.label)}：${esc(s.text.length > 24 ? s.text.slice(0, 24) + '…' : s.text)}</button>`).join('');
  }
  function sampleWelcome() {
    const groups = chatGroupedSamples();
    const icons = { product: 'box', order: 'file', logistics: 'supply', after_sales: 'shield', promotion: 'flame', complaint: 'alert' };
    return `<div class="chat-welcome"><div class="welcome-badge">${icon('bot', 27)}</div>
      <h3>您好，我是平台智能客服</h3>
      <p>我会实时查询 ERP 的真实订单、退货单与商品资料来回答您的问题；信息不足时先向您确认，不会编造事实或越权承诺。当前 ERP 未提供促销活动数据，相关咨询我会如实说明。</p>
      <div class="welcome-grid">${SAMPLE_ORDER.map((cat) => {
        const s = (groups[cat] || [])[0]; if (!s) return '';
        return `<button class="welcome-card" data-send="${esc(s.text)}"><b><span class="badge ${CAT_BADGE[cat]}" style="padding:2px 6px">${icon(icons[cat], 11)}</span>${CAT_LABEL[cat]}</b><span>${esc(s.text)}</span></button>`;
      }).join('')}</div></div>`;
  }
  function messageHTML(m) {
    if (m.role === 'user') return `<div class="msg user"><div class="avatar">${icon('user', 15)}</div><div class="msg-body"><div class="msg-meta"><span>${esc(m.time || '')}</span></div><div class="bubble">${esc(m.content)}</div></div></div>`;
    if (m.error) return `<div class="msg assistant"><div class="avatar">${icon('bot', 16)}</div><div class="msg-body"><div class="bubble">${esc(m.content)}</div></div></div>`;
    const r = m.meta || {}; const d = r.data || {}; const meta = r.meta || {};
    const ev = (r.evidence || []).map((e) => `<div class="evidence-item">${icon('file', 11)}<span><b>${esc(e.source || '依据')}</b>${e.ref ? ' · ' + esc(e.ref) : ''}${e.detail ? ' — ' + esc(e.detail) : ''}</span></div>`).join('');
    const tags = [
      badge(d.category_label || CAT_LABEL[d.category] || '通用咨询', CAT_BADGE[d.category] || 'b-neutral'),
      d.subcategory ? `<span class="badge outline">${esc(d.subcategory)}</span>` : '',
      meta.degraded ? badge('服务降级 · 不编造', 'b-warning', 'alert') : '',
      meta.guardrail_blocked ? badge('护栏已拦截', 'b-danger', 'shield') : '',
    ].join('');
    return `<div class="msg assistant"><div class="avatar">${icon('bot', 16)}</div><div class="msg-body">
      <div class="msg-meta"><span>智能客服</span><span>·</span><span>${esc(m.time || '')}</span></div>
      <div class="bubble">${esc(m.content)}</div><div class="msg-tags">${tags}</div>
      ${ev ? `<div class="evidence">${ev}</div>` : ''}
      ${(r.warnings || []).length ? `<div class="evidence"><div class="evidence-item">${icon('alert', 11)}<span>${esc(r.warnings.join('；'))}</span></div></div>` : ''}</div></div>`;
  }
  function renderChatMessages() {
    const sc = $('#chat-scroll'); if (!sc) return;
    if (!State.chat.messages.length) { sc.innerHTML = sampleWelcome(); return; }
    sc.innerHTML = State.chat.messages.map(messageHTML).join('') + (State.chat.loading ? `<div class="msg assistant"><div class="avatar">${icon('bot', 16)}</div><div class="typing"><i></i><i></i><i></i></div></div>` : '');
    sc.scrollTop = sc.scrollHeight;
  }
  function renderChatSide() {
    const el = $('#cs-meta'); if (!el) return;
    const latest = State.chat.latest;
    if (!latest) { el.innerHTML = `<div class="empty" style="padding:16px 6px">${icon('layers', 24)}<div style="margin-top:8px">发送一条咨询后，这里会显示识别场景、ERP 依据、订单/退货摘要与护栏状态。</div></div>`; return; }
    const d = latest.data || {}; const m = latest.meta || {}; const ev = latest.evidence || [];
    const os = d.order_summary, rs = d.return_summary;
    el.innerHTML = `
      <div class="meta-grid">
        <div class="meta-box"><div class="k">识别场景</div><div class="v">${esc(d.category_label || CAT_LABEL[d.category] || '—')}</div></div>
        <div class="meta-box"><div class="k">子场景</div><div class="v">${esc(d.subcategory || '—')}</div></div>
        <div class="meta-box"><div class="k">置信度</div><div class="v">${Math.round((d.confidence || 0) * 100)}%</div></div>
        <div class="meta-box"><div class="k">核验状态</div><div class="v">${m.guardrail_blocked ? '<span class="diff-pos">已拦截</span>' : '<span class="diff-zero">通过</span>'}</div></div>
        <div class="meta-box"><div class="k">服务状态</div><div class="v">${m.degraded ? '<span style="color:#b45f06">降级响应</span>' : '正常'}</div></div>
      </div>
      ${os ? `<div class="sample-cat" style="margin-top:12px">${icon('file', 12)} 本轮关联订单</div>
        <div class="meta-box" style="line-height:1.75"><div class="strong" style="font-size:12.4px;font-family:Consolas,monospace">${esc(os.order_sn)}</div>
        <div class="tiny muted" style="margin-top:3px">状态 ${esc(os.status_text || '—')} · 金额 ${esc(os.amount)} ${esc(os.currency || '')} · 退款 ${esc(os.refund_status || '—')}</div>
        <div class="tiny muted">承运商 ${esc(os.carrier || '—')} · 运单 ${esc(os.tracking_no || '—')}</div></div>` : ''}
      ${rs ? `<div class="sample-cat" style="margin-top:10px">${icon('layers', 12)} 本轮关联退货单</div>
        <div class="meta-box" style="line-height:1.75"><div class="strong" style="font-size:12.2px;font-family:Consolas,monospace">${esc(rs.return_no)}</div>
        <div class="tiny muted" style="margin-top:3px">状态 ${esc(rs.state_label)} · 申请退款 ${esc(rs.refund_amount)} ${esc(rs.currency || '')}</div></div>` : ''}
      ${m.guardrail_violations && m.guardrail_violations.length ? `<div class="notice danger" style="margin-top:10px;padding:8px 10px">${icon('shield', 14)}<div>检测到风险表达（${esc(m.guardrail_violations.map((v) => v.type).join('、'))}），已拦截并替换为安全话术。</div></div>` : ''}
      ${(latest.warnings || []).length ? `<div class="notice warn" style="margin-top:10px;padding:8px 10px">${icon('alert', 14)}<div>${esc(latest.warnings.join('；'))}</div></div>` : ''}
      <div class="sample-cat" style="margin-top:14px">${icon('file', 12)}回复依据（${ev.length}）</div>
      ${ev.length ? ev.map((e) => `<div class="evidence-item" style="margin-bottom:5px">${icon('chevronRight', 11)}<span><b>${esc(e.source || '')}</b>${e.ref ? ' · ' + esc(e.ref) : ''}${e.detail ? '<br>' + esc(e.detail) : ''}</span></div>`).join('') : '<div class="tiny faint">本轮回复无需外部业务数据（通用兜底或安全边界场景）</div>'}
      `;
  }
  function renderChatInputState() {
    const btn = $('#chat-send'); if (btn) btn.disabled = State.chat.loading;
    const st = $('#chat-status'); if (st) st.textContent = State.chat.loading ? '正在查询 ERP 并核对业务规则…' : `在线 · 已载入 ${(State.chat.samples || []).length} 条示例 · 订单/退货/商品实时查询 ERP`;
  }
  async function chatSend(text) {
    text = (text || '').trim(); if (!text || State.chat.loading) return;
    State.chat.messages.push({ role: 'user', content: text, time: nowHM() }); State.chat.loading = true;
    renderChatMessages(); renderSuggest(); renderChatInputState();
    const payload = { message: text };
    try {
      const res = await callAgent('customer_service', 'chat', payload, State.chat.sid);
      State.chat.messages.push({ role: 'assistant', content: (res.data && res.data.reply) || '', time: nowHM(), meta: res }); State.chat.latest = res;
    } catch (err) {
      State.chat.messages.push({ role: 'assistant', content: '抱歉，服务暂时不可用，请稍后重试。', time: nowHM(), error: true }); toast(err.message || '客服请求失败', 'error');
    } finally { State.chat.loading = false; renderChatMessages(); renderChatSide(); renderSuggest(); renderChatInputState(); }
  }
  function openRulesModal() {
    openModal('业务规则与数据来源', `
      <div class="notice info" style="margin-bottom:12px">${icon('database', 16)}<div>客服 Agent 的订单、退货单、商品与库存信息全部来自真实业务数据。</div></div>
      <div class="sample-cat">四条核心业务规则</div>
      <ul class="bullet-list">
        <li class="pos">${icon('check', 14)}<span><b>不编造原则：</b>不得编造订单状态、物流轨迹、商品参数、促销活动或时间；不得擅自承诺退款、赔偿、库存或送达时间。</span></li>
        <li class="pos">${icon('check', 14)}<span><b>凭据回答原则：</b>结论仅依据真实订单、退货单、商品与库存数据及平台规则。</span></li>
        <li class="pos">${icon('check', 14)}<span><b>权限边界原则：</b>不执行、不假装执行取消订单、改地址、退款等操作；不索取验证码、密码等敏感信息，不披露成本/供应商等内部信息。</span></li>
        <li class="pos">${icon('check', 14)}<span><b>先问后答原则：</b>缺少订单号、型号等关键信息时先追问，不臆测。</span></li>
      </ul>
      <div class="sample-cat" style="margin-top:14px">数据源与覆盖范围</div>
      <div class="tiny muted" style="line-height:1.85">
        · 订单：状态、金额、支付/履约/退款状态、承运商、运单号、明细<br>
        · 退货：申请、审核、收货、退款进度及时间线<br>
        · 商品：售价、材质、品牌、类目、描述<br>
        · 库存：可用库存<br>
        · 促销活动：当前数据未提供 → 明确告知无法确认，不编造<br>
        · 物流轨迹：仅提供承运商与运单号，无轨迹节点 → 不臆测位置或丢件
      </div>
      <div class="sample-cat" style="margin-top:14px">异常处理边界</div>
      <div class="tiny muted" style="line-height:1.8">业务数据不可用时返回降级提示，不猜测、不编造；越权承诺、虚假执行、敏感索取等不当回复会被拦截并改用安全话术。</div>`);
  }

  // =====================================================================
  // 3. 智能供应链（真实 ERP 数据）
  // =====================================================================
  const HEALTH_BADGE = { stockout_risk: 'b-danger', low: 'b-warning', healthy: 'b-success', high: 'b-neutral', nodata: 'b-neutral' };
  const HEALTH_BAR = { stockout_risk: 'danger', low: 'warn', healthy: 'ok', high: 'neutral', nodata: 'neutral' };
  const URGENCY_BADGE = { urgent: 'b-danger', watch: 'b-warning', healthy: 'b-success', other: 'b-neutral' };

  window.Pages['supply-chain'] = async function renderSupplyChain() {
    const view = $('#view'); const tk = token();
    view.innerHTML = loadingHTML('正在加载供应链数据…', '首次加载可能需要 15-30 秒，之后加载会更快。');
    let ov, plan, log;
    try {
      if (!State.supply.data) {
        const [a, b, c] = await Promise.all([callAgent('supply_chain', 'inventory_overview', {}), callAgent('supply_chain', 'replenishment_plan', {}), callAgent('supply_chain', 'logistics_coordination', {})]);
        State.supply.data = { overview: a.data, plan: b.data, logistics: c.data, raw: [a.summary, b.summary, c.summary] };
      }
      ov = State.supply.data.overview; plan = State.supply.data.plan; log = State.supply.data.logistics;
    } catch (e) { if (alive(tk)) view.innerHTML = errorHTML(e.message); return; }
    if (!alive(tk)) return;
    const s = ov.summary, ps = plan.summary, ls = log.summary;
    view.innerHTML = `
      ${pageHead('供应链计划 Agent', '基于真实库存、销量、在途与报价，按规则计算补货数量（遇到停止条件即停止）、筛选并评分供应商、生成采购草稿并进入审批。', `<span class="badge b-warning">${icon('info', 12)}建议需人工确认</span>`)}
      <div class="kpi-grid" style="grid-template-columns:repeat(5,minmax(0,1fr))">
        ${kpiCard({ label: '库存数量 / 可用', value: num(s.total_qty), small: '件', iconName: 'box', tone: '', sub: `可用 ${num(s.available)} · 锁定 ${num(s.reserved)} · 次品 ${num(s.defective)}` })}
        ${kpiCard({ label: '断货风险 SKU', value: num(s.risk_count), small: '个', iconName: 'alert', tone: 't-danger', sub: `库存偏低 ${s.health_counts.low} · 健康 ${s.health_counts.healthy} · 无销量数据 ${s.health_counts.nodata}` })}
        ${kpiCard({ label: 'ERP 紧急补货建议', value: num(ps.by_group.urgent), small: '条', iconName: 'flame', tone: 't-warn', sub: `关注 ${ps.by_group.watch} · 充足 ${ps.by_group.healthy} · 未分级 ${ps.by_group.other}` })}
        ${kpiCard({ label: '建议补货金额', value: (ps.estimated_cost / 10000).toFixed(0), small: '万元', iconName: 'wallet', tone: 't-accent', sub: `${num(ps.suggested_skus)} 个 SKU · 合计 ${num(ps.total_suggested_qty)} 件` })}
        ${kpiCard({ label: '物流协同待处理', value: num(ls.po_overdue_count + ls.pending_shipments + ls.in_transit_transfers), small: '项', iconName: 'supply', tone: 't-cyan', sub: `采购超期 ${ls.po_overdue_count} · 待发货货件 ${ls.pending_shipments} · 在途调拨 ${ls.in_transit_transfers}` })}
      </div>
      <div class="card mt-16">
        <div class="card-body" style="padding-bottom:0"><div class="tabs" id="sc-tabs">
          <button class="tab ${State.supply.tab === 'inventory' ? 'active' : ''}" data-tab="inventory">${icon('box', 15)}库存总览 <span class="count">${s.sku_count} SKU</span></button>
          <button class="tab ${State.supply.tab === 'plan' ? 'active' : ''}" data-tab="plan">${icon('clipboard', 15)}补货计划 <span class="count">${plan.plan.length}</span></button>
          <button class="tab ${State.supply.tab === 'logistics' ? 'active' : ''}" data-tab="logistics">${icon('supply', 15)}物流协同 <span class="count">${ls.shipment_total} 货件</span></button>
        </div></div>
        <div id="sc-content"></div>
      </div>
      <div class="card mt-16" id="sc-pending-card">
        <div class="card-head"><div><div class="card-title">${icon('shield', 16)}待审批采购单</div><div class="card-sub">端到端运行生成、等待审批的采购草稿：审批人（采购经理 / 财务 / 负责人）可在此直接批准或驳回</div></div></div>
        <div class="card-body" id="sc-pending"><div class="tiny muted">加载中…</div></div>
      </div>
      <div class="card mt-16" id="sc-po-card">
        <div class="card-head"><div><div class="card-title">${icon('clipboard', 16)}采购单列表</div><div class="card-sub">供应链计划生成的采购单及审批 / 回执状态</div></div><span class="badge b-neutral" id="sc-po-count">—</span></div>
        <div class="card-body" id="sc-po-list"><div class="tiny muted">加载中…</div></div>
      </div>
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('shield', 16)}补货计算与控制面</div><div class="card-sub">计算净缺口与建议量、停止条件、审批路由与供应商评分</div></div></div>
        <div class="card-body">
          <div class="flex flex-wrap" style="gap:8px">
            <input class="input" id="v12-sku" placeholder="SKU，如 SKT-BK-M" style="max-width:180px">
            <input class="input" id="v12-key" placeholder="幂等键（可选）" style="max-width:140px">
            <button class="btn btn-primary btn-sm" data-v12-plan>${icon('spark', 14)}计算补货</button>
            <button class="btn btn-soft btn-sm" data-v12-sup>${icon('layers', 14)}供应商评分</button>
            <button class="btn btn-soft btn-sm" data-v12-run>${icon('play', 14)}端到端运行</button>
            <input class="input" id="v12-runid" placeholder="运行 ID（自动填入）" style="max-width:230px">
            <button class="btn btn-soft btn-sm" data-v12-approve>${icon('check', 14)}批准采购单</button>
            <button class="btn btn-soft btn-sm" data-v12-reject>${icon('alert', 14)}驳回</button>
            <button class="btn btn-soft btn-sm" data-v12-resume>${icon('refresh', 14)}恢复运行</button>
            <button class="btn btn-ghost btn-sm" data-v12-policy>${icon('file', 14)}策略版本</button>
          </div>
          <div class="tiny faint" style="margin-top:6px;line-height:1.7">流程：补货计算 → 供应商评分 → 采购草稿与审批单（待审批）→ 审批人批准后生成回执并跟踪到货（已完成）。审批请先切到「审批人」角色。</div>
          <div id="v12-supply-result" class="mt-12"></div>
        </div>
      </div>
      <div class="card mt-16" id="sc-audit-card">
        <div class="card-head"><div><div class="card-title">${icon('clipboard', 16)}审计看板</div><div class="card-sub">按动作类型、风险等级、结果、对象与时间范围过滤，并展示按结果 / 风险的聚合统计</div></div></div>
        <div class="card-body">
          <div class="flex flex-wrap" style="gap:8px;align-items:end">
            <label class="tiny muted">动作类型<select class="select" id="audit-filter-action" style="margin-top:4px;width:132px"><option value="">全部</option><option value="replenishment">补货计算</option><option value="procurement">采购评估</option><option value="purchase_order">采购单</option><option value="erp_write">回执写入</option></select></label>
            <label class="tiny muted">风险等级<select class="select" id="audit-filter-risk" style="margin-top:4px;width:108px"><option value="">全部</option><option value="low">低风险</option><option value="medium">中风险</option><option value="high">高风险</option></select></label>
            <label class="tiny muted">结果<select class="select" id="audit-filter-outcome" style="margin-top:4px;width:132px"><option value="">全部</option><option value="ok">成功</option><option value="STOPPED">已停止</option><option value="PENDING_APPROVAL">待审批</option><option value="COMPLETED">已完成</option><option value="REJECTED">已驳回</option><option value="DENIED">已拒绝</option><option value="FAILED">失败</option><option value="confirmed">已确认</option></select></label>
            <label class="tiny muted">对象<input class="input" id="audit-filter-object" placeholder="SKU / 采购单号" style="margin-top:4px;width:150px"></label>
            <label class="tiny muted">开始日期<input class="input" id="audit-filter-from" type="date" style="margin-top:4px;width:138px"></label>
            <label class="tiny muted">结束日期<input class="input" id="audit-filter-to" type="date" style="margin-top:4px;width:138px"></label>
            <button class="btn btn-primary btn-sm" data-audit-query>${icon('search', 14)}查询</button>
            <button class="btn btn-ghost btn-sm" data-audit-reset>重置</button>
          </div>
          <div id="v12-audit-result" class="mt-12"><div class="tiny muted">加载中…</div></div>
        </div>
      </div>`;
    view.onclick = (e) => {
      const tab = e.target.closest('[data-tab]'); if (tab) { State.supply.tab = tab.dataset.tab; State.supply.expanded = null; drawSupply(); return; }
      const f = e.target.closest('[data-filter]'); if (f) { State.supply.filter = f.dataset.filter; State.supply.invPage = 1; State.supply.expanded = null; drawSupply(); return; }
      const ipb = e.target.closest('[data-inv-page]'); if (ipb) { if (ipb.disabled) return; State.supply.invPage = Number(ipb.dataset.invPage) || 1; State.supply.expanded = null; drawSupply(); const ic = $('#sc-content'); if (ic) ic.scrollIntoView({ behavior: 'smooth', block: 'start' }); return; }
      const isz = e.target.closest('[data-inv-size]'); if (isz) { State.supply.invSize = Number(isz.dataset.invSize) || 10; State.supply.invPage = 1; State.supply.expanded = null; drawSupply(); return; }
      const pg = e.target.closest('[data-pgroup]'); if (pg) { State.supply.planGroup = pg.dataset.pgroup; State.supply.planPage = 1; drawSupply(); return; }
      const pgb = e.target.closest('[data-plan-page]'); if (pgb) { if (pgb.disabled) return; State.supply.planPage = Number(pgb.dataset.planPage) || 1; drawSupply(); const sc = $('#sc-content'); if (sc) sc.scrollIntoView({ behavior: 'smooth', block: 'start' }); return; }
      const psz = e.target.closest('[data-plan-size]'); if (psz) { State.supply.planSize = Number(psz.dataset.planSize) || 10; State.supply.planPage = 1; drawSupply(); return; }
      if (e.target.closest('[data-v12-plan]')) { v12Supply('plan_replenishment'); return; }
      if (e.target.closest('[data-v12-sup]')) { v12Supply('select_supplier'); return; }
      if (e.target.closest('[data-v12-run]')) { v12Supply('run_pipeline'); return; }
      if (e.target.closest('[data-v12-approve]')) { v12Supply('approve_order'); return; }
      if (e.target.closest('[data-v12-reject]')) { v12Supply('reject_order'); return; }
      if (e.target.closest('[data-v12-resume]')) { v12Supply('resume_run'); return; }
      if (e.target.closest('[data-audit-query]')) { queryAudit(); return; }
      if (e.target.closest('[data-audit-reset]')) {
        ['audit-filter-action', 'audit-filter-risk', 'audit-filter-outcome', 'audit-filter-object', 'audit-filter-from', 'audit-filter-to'].forEach((id) => { const el = $('#' + id); if (el) el.value = ''; });
        queryAudit(); return;
      }
      if (e.target.closest('[data-v12-policy]')) { v12Supply('policy_versions'); return; }
      const poDetailBtn = e.target.closest('[data-po-detail]');
      if (poDetailBtn) { showPoDetail(poDetailBtn.dataset.poDetail); return; }
      const aprRun = e.target.closest('[data-v12-approve-run]');
      if (aprRun) { v12Supply('approve_order', aprRun.dataset.v12ApproveRun); return; }
      const rejRun = e.target.closest('[data-v12-reject-run]');
      if (rejRun) { v12Supply('reject_order', rejRun.dataset.v12RejectRun); return; }
      const row = e.target.closest('[data-sku]'); if (row && !e.target.closest('[data-no-toggle]')) { const id = row.dataset.sku; State.supply.expanded = State.supply.expanded === id ? null : id; drawSupply(); }
    };
    drawSupply();
    loadPending();
    loadPurchaseOrders();
    queryAudit();
  };

  async function queryAudit() {
    const box = $('#v12-audit-result'); if (!box) return;
    const val = (id) => (($('#' + id) || {}).value || '').trim();
    const payload = {};
    const action = val('audit-filter-action'); if (action) payload.action_type = action;
    const risk = val('audit-filter-risk'); if (risk) payload.risk = risk;
    const outcome = val('audit-filter-outcome'); if (outcome) payload.outcome = outcome;
    const obj = val('audit-filter-object'); if (obj) payload.object_ref = obj;
    const from = val('audit-filter-from'); const to = val('audit-filter-to');
    if (from && to && from > to) { toast('开始日期不能晚于结束日期', 'error'); return; }
    if (from) payload.date_from = from;
    if (to) payload.date_to = to;
    box.innerHTML = `<div class="loading-block" style="padding:14px"><div class="spinner sm"></div><span>查询中…</span></div>`;
    try {
      const r = await callAgent('supply_chain', 'audit_ledger', payload);
      box.innerHTML = v12AuditHTML(r.data || {});
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }

  async function loadPurchaseOrders() {
    const box = $('#sc-po-list'); if (!box) return;
    const cnt = $('#sc-po-count');
    try {
      const r = await callAgent('supply_chain', 'purchase_orders', {});
      const d = r.data || {};
      const pos = d.purchase_orders || [];
      if (cnt) cnt.textContent = `${pos.length} 张`;
      if (!pos.length) {
        box.innerHTML = `<div class="tiny muted" style="line-height:1.8">暂无采购单。在下方「补货计算与控制面」输入 SKU 点击「端到端运行」后生成。</div>`;
        return;
      }
      const stMap = { PENDING_APPROVAL: ['待审批', 'b-warning'], confirmed: ['已确认', 'b-info'], rejected: ['已驳回', 'b-neutral'], failed: ['失败', 'b-danger'], DENIED: ['已拒绝', 'b-danger'] };
      const apMap = { PENDING: '待审批', APPROVED: '已批准', EXECUTED: '已执行', REJECTED: '已驳回', DRAFT: '草稿' };
      box.innerHTML = `<div class="table-wrap"><table class="tbl"><thead><tr><th>采购单号</th><th>回执号</th><th>SKU</th><th>供应商</th><th class="num">数量</th><th class="num">金额（¥）</th><th>状态</th><th>审批状态</th><th>创建日期</th><th>操作</th></tr></thead><tbody>
        ${pos.map((x) => {
          const st = stMap[x.status] || [x.status || '—', 'b-neutral'];
          return `<tr>
            <td class="nowrap" style="font-family:Consolas,monospace;font-size:11.5px">${esc(x.po_id || '—')}</td>
            <td class="nowrap" style="font-family:Consolas,monospace;font-size:11.5px">${esc(x.erp_po_no || '—')}</td>
            <td>${esc(x.sku_key || '—')}</td>
            <td>${esc(x.supplier_name || x.supplier_id || '—')}</td>
            <td class="num">${num(x.qty)}</td>
            <td class="num">${num(x.total)}</td>
            <td>${badge(st[0], st[1])}</td>
            <td class="tiny">${esc(apMap[x.approval_status] || x.approval_status || '—')}</td>
            <td class="tiny">${esc(String(x.created_at || '').slice(0, 10))}</td>
            <td class="nowrap"><button class="btn btn-ghost btn-sm" data-po-detail="${esc(x.po_id || '')}">${icon('search', 13)}查看详情</button></td>
          </tr>`; }).join('')}
        </tbody></table></div>`;
    } catch (e) {
      box.innerHTML = `<div class="tiny" style="color:#c03430">加载采购单列表失败：${esc(e.message || String(e))}</div>`;
    }
  }

  function poDetailHTML(d) {
    const stMap = { PENDING_APPROVAL: ['待审批', 'b-warning'], confirmed: ['已确认', 'b-info'], rejected: ['已驳回', 'b-neutral'], failed: ['失败', 'b-danger'], DENIED: ['已拒绝', 'b-danger'] };
    const apMap = { PENDING: '待审批', APPROVED: '已批准', EXECUTED: '已执行', REJECTED: '已驳回', DRAFT: '草稿' };
    const routeMap = { auto: '自动执行', approval: '人工审批', multi_approval: '多级审批', deny: '策略拒绝' };
    const riskMap = { low: '低风险', medium: '中风险', high: '高风险' };
    const st = stMap[d.status] || [d.status || '—', 'b-neutral'];
    const ap = d.approval || {};
    const rc = d.erp_receipt || {};
    const arr = d.arrival || {};
    const calc = d.calculation || {};
    const sup = d.supplier || {};
    const kv = (k, v) => `<div class="kv"><div class="k">${esc(k)}</div><div class="v">${v == null || v === '' ? '—' : v}</div></div>`;
    const hist = (ap.history || []).map((h) => `<tr><td class="tiny">${esc(h.at || '—')}</td><td class="tiny">${esc(h.actor || 'system')}</td><td class="tiny">${esc(h.action || `${h.from || ''} → ${h.to || ''}`)}</td><td class="tiny">${esc(h.to || '—')}${Array.isArray(h.remaining_approvers) && h.remaining_approvers.length ? `（待：${esc(h.remaining_approvers.join('、'))}）` : ''}</td></tr>`).join('');
    return `
      <div class="flex wrap" style="gap:6px;margin-bottom:10px">${badge(st[0], st[1])}${badge(apMap[d.approval_status] || d.approval_status || '—', 'b-neutral')}${d.erp_po_no ? badge('回执 ' + d.erp_po_no, 'b-success') : badge('未生成回执', 'b-neutral')}</div>
      <div class="kv-grid">
        ${kv('采购单号', `<span style="font-family:Consolas,monospace">${esc(d.po_id || '—')}</span>`)}
        ${kv('SKU', esc(d.sku_key || '—'))}
        ${kv('供应商', `${esc(d.supplier_name || d.supplier_id || '—')}${d.supplier_id ? ` <small>${esc(d.supplier_id)}</small>` : ''}`)}
        ${kv('数量 / 单价 / 总金额', `${num(d.qty)} × ${num(d.unit_price, 2)} = <b>${esc(d.currency || 'CNY')} ${num(d.total, 2)}</b>`)}
        ${kv('审批路由 / 风险', `${esc(routeMap[d.approval_route] || d.approval_route || '—')} / ${esc(riskMap[d.risk_level] || d.risk_level || '—')}`)}
        ${kv('审批单号', esc(d.approval_id || ap.approval_id || '—'))}
        ${kv('审批链', esc((ap.required_approvers || []).join(' → ') || '—'))}
        ${kv('已完成审批人', esc((ap.approved_by || []).join('、') || '—'))}
        ${kv('运行 ID', esc(d.run_id || '—'))}
        ${kv('幂等键', esc(d.idempotency_key || '—'))}
        ${kv('创建日期', esc(d.created_at || '—'))}
        ${kv('更新时间', esc(d.updated_at || '—'))}
      </div>
      <div class="sample-cat" style="margin-top:14px">${icon('shield', 12)} 审批流转</div>
      ${hist ? `<div class="table-wrap"><table class="tbl"><thead><tr><th>时间</th><th>操作人</th><th>动作</th><th>状态</th></tr></thead><tbody>${hist}</tbody></table></div>` : '<div class="tiny muted">暂无审批流转记录（待审批状态在提交前仅保留当前审批链）。</div>'}
      <div class="sample-cat" style="margin-top:14px">${icon('database', 12)} ERP 回执</div>
      ${rc.po_no ? `<div class="kv-grid">${kv('回执号', esc(rc.po_no))}${kv('回执状态', esc(rc.status || '—'))}${kv('幂等重放', rc.idempotent_replay ? '是' : '否')}${kv('说明', esc(rc.message || '—'))}</div>` : '<div class="tiny muted">尚未生成 ERP 回执（需审批通过后写入）。</div>'}
      <div class="sample-cat" style="margin-top:14px">${icon('supply', 12)} 到货跟踪</div>
      ${arr.eta ? `<div class="kv-grid">${kv('预计到货（ETA）', esc(arr.eta))}${kv('状态', esc(arr.status === 'arrived' ? '已到货' : '运输途中'))}${kv('交期（天）', esc(arr.lead_days != null ? arr.lead_days : '—'))}${kv('观察日', esc(arr.as_of || '—'))}</div>` : '<div class="tiny muted">暂无到货跟踪信息。</div>'}
      ${calc.suggested_qty != null ? `<div class="sample-cat" style="margin-top:14px">${icon('spark', 12)} 补货计算依据</div><div class="kv-grid">${kv('日均销量', esc(calc.daily_sales))}${kv('目标库存', esc(calc.target_stock))}${kv('净缺口', esc(calc.net_gap))}${kv('建议补货量', esc(calc.suggested_qty))}${kv('有效在途', esc(calc.effective_in_transit))}${kv('采购货值', `¥${num(calc.cargo_value_cny, 2)}`)}</div>` : ''}
      ${Array.isArray(sup.reasons) && sup.reasons.length ? `<div class="sample-cat" style="margin-top:14px">${icon('layers', 12)} 供应商推荐理由</div><ul class="tiny" style="margin:0;padding-left:18px;line-height:1.8">${sup.reasons.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}
      <details style="margin-top:14px"><summary class="tiny muted" style="cursor:pointer">查看原始数据</summary><pre class="tiny" style="white-space:pre-wrap;word-break:break-all;background:#f6f8fc;padding:10px;border-radius:10px;margin-top:8px">${esc(JSON.stringify(d, null, 2))}</pre></details>`;
  }

  async function showPoDetail(poId) {
    if (!poId) return;
    openModal('采购单详情', `<div class="loading-block" style="padding:16px"><div class="spinner sm"></div><span>加载中…</span></div>`);
    try {
      const r = await callAgent('supply_chain', 'purchase_order_detail', { po_id: poId });
      openModal(`采购单详情 · ${esc(r.data.po_id || poId)}`, poDetailHTML(r.data || {}));
    } catch (e) {
      openModal('采购单详情', errorHTML(e.message || String(e)));
    }
  }

  async function loadPending() {
    const box = $('#sc-pending'); if (!box) return;
    try {
      const r = await callAgent('supply_chain', 'pending_approvals', {});
      const d = r.data || {};
      const runs = d.runs || [];
      if (!runs.length) {
        box.innerHTML = `<div class="tiny muted" style="line-height:1.8">当前没有待审批采购单。由计划员 / 采购员在下方「补货计算与控制面」输入 SKU 点击「端到端运行」生成；审批人批准或驳回后会自动离开此列表。<br>（待审批记录会保存，服务重启后可继续审批）</div>`;
        return;
      }
      box.innerHTML = `<div class="tiny muted" style="margin-bottom:8px">共 ${runs.length} 张待审批。${esc(d.note || '')}</div>
        <div class="table-wrap"><table class="tbl"><thead><tr><th>运行 ID</th><th>采购单草稿</th><th>供应商</th><th class="num">数量</th><th class="num">货值（¥）</th><th>审批路由 / 风险</th><th>审批链</th><th>操作</th></tr></thead><tbody>
        ${runs.map((x) => { const po = x.purchase_order || {}; const ap = x.approval || {}; return `<tr>
          <td class="nowrap" style="font-family:Consolas,monospace;font-size:11.5px">${esc(x.run_id || '')}<div class="tiny faint">${esc((x.as_of || '').slice(0, 10))} · ${esc(x.sku_key || '')}</div></td>
          <td class="nowrap" style="font-family:Consolas,monospace;font-size:11.5px">${esc(po.po_id || '—')}</td>
          <td>${esc(po.supplier_id || '—')}</td>
          <td class="num">${num(po.qty)}</td>
          <td class="num">${num(po.total)}</td>
          <td>${esc(po.approval_route || '—')} <span class="tiny faint">/ ${esc(po.risk || '—')}</span></td>
          <td class="tiny">${esc((ap.required_approvers || []).join(' / ') || '—')} · ${esc(ap.state || '—')}</td>
          <td class="nowrap"><button class="btn btn-primary btn-sm" data-v12-approve-run="${esc(x.run_id || '')}">批准</button>
            <button class="btn btn-ghost btn-sm" data-v12-reject-run="${esc(x.run_id || '')}">驳回</button></td></tr>`; }).join('')}
        </tbody></table></div>`;
    } catch (e) {
      box.innerHTML = `<div class="tiny" style="color:#c03430">加载待审批列表失败：${esc(e.message || String(e))}</div>`;
    }
  }

  const V12_STATUS = {
    COMPLETED: ['已完成', 'b-success'], PENDING_APPROVAL: ['待审批', 'b-warning'], STOPPED: ['已停止', 'b-danger'],
    FAILED: ['失败', 'b-danger'], REJECTED: ['已驳回', 'b-neutral'], DENIED: ['已拒绝', 'b-danger'],
    PENDING: ['待审批', 'b-warning'], APPROVED: ['已批准', 'b-success'], EXECUTED: ['已执行', 'b-success'],
    DRAFT: ['草稿', 'b-neutral'], confirmed: ['已确认', 'b-success'], rejected: ['已驳回', 'b-danger'],
  };
  const V12_ROUTE = {
    auto: ['自动执行', 'b-success'], approval: ['人工审批', 'b-warning'],
    multi_approval: ['多级审批', 'b-danger'], deny: ['策略拒绝', 'b-danger'],
  };
  const V12_RISK = { low: '低风险', medium: '中风险', high: '高风险' };
  const v12Badge = (st) => { const m = V12_STATUS[st] || [st || '—', 'b-neutral']; return `<span class="badge ${m[1]}">${esc(m[0])}</span>`; };
  const v12RouteBadge = (code, prefix) => {
    const m = V12_ROUTE[code] || [code || '—', 'b-neutral'];
    return `<span class="badge ${m[1]}">${icon('shield', 11)}${prefix ? `${esc(prefix)} · ` : ''}${esc(m[0])}</span>`;
  };
  const v12Chips = (items) => {
    const rows = (items || []).filter(Boolean);
    return rows.length ? `<div class="v12-mchips">${rows.map(([k, v]) => `<span class="v12-mchip"><span class="mk">${esc(k)}</span><span class="mv">${v}</span></span>`).join('')}</div>` : '';
  };
  const v12Kpi = (label, value, sub, tone) => `<div class="v12-kpi ${tone || ''}"><div class="k">${esc(label)}</div><div class="v">${value}</div>${sub ? `<div class="s">${sub}</div>` : ''}</div>`;
  const v12Banner = (tone, ic, title, sub, chips) => `<div class="v12-banner ${tone}"><span class="v12-bicon">${icon(ic, 18)}</span><div class="v12-bmain"><div class="v12-btitle">${title}</div>${sub ? `<div class="v12-bsub">${sub}</div>` : ''}${chips || ''}</div></div>`;
  const v12Stop = (d, title, chips) => v12Banner('danger', 'alert', esc(title || '计算已停止'), `${esc(d.stop_label || '命中停止条件')}${d.stop_reason ? ` <code class="v12-code">${esc(d.stop_reason)}</code>` : ''}`, chips || '');
  const v12FlowNode = (idx, ic, label, value, sub, tone) => `<div class="v12-flow-node ${tone || ''}">
      <div class="v12-fn-head"><span class="v12-fn-ic">${icon(ic, 14)}</span><span class="v12-fn-label">${esc(label)}</span><span class="v12-fn-idx">${esc(idx)}</span></div>
      <div class="v12-fn-val">${value}</div>
      <div class="v12-fn-sub">${sub}</div>
    </div>`;
  const v12Drow = (k, v, opts) => `<div class="v12-drow${opts && opts.block ? ' block' : ''}"><span class="dk">${esc(k)}</span><span class="dv">${v}</span></div>`;

  function v12ResultHTML(action, d) {
    if (['run_pipeline', 'approve_order', 'reject_order', 'resume_run'].includes(action)) return v12RunHTML(d);
    if (action === 'plan_replenishment') return v12PlanHTML(d);
    if (action === 'select_supplier') return v12SupplierHTML(d);
    if (action === 'audit_ledger') return v12AuditHTML(d);
    if (action === 'policy_versions') return v12PolicyHTML(d);
    return `<div class="v12-res">${v12Banner('info', 'check', esc(d.status || '已完成'), '')}</div>`;
  }

  function v12PlanHTML(d) {
    const chips = v12Chips([
      ['观察日', esc(d.as_of || '—')],
      ['幂等键', `<code>${esc(d.idempotency_key || '—')}</code>`],
      ['规则版本', esc(d.policy_version || 'v1')],
      ['计算方式', '确定性规则'],
    ]);
    if (d.status === 'STOPPED') {
      return `<div class="v12-res">${v12Stop(d, '补货计算已停止（遇阻即停）', chips)}
        <div class="v12-note">${icon('shield', 13)}<span>按业务规则遇阻即停：不硬凑数量、不擅自减量；请核实销量 / 库存 / 规则 / 预算或幂等键后重试。</span></div>
        </div>`;
    }
    const c = d.calculation || {};
    const route = d.approval_route || '';
    const lead = c.lead_time_days, safety = c.safety_days;
    const hasInv = c.on_hand != null || c.fba != null;
    const daily = num(c.daily_sales, 2);
    const targetStock = num(c.target_stock, 2);
    const netGap = num(c.net_gap, 2);
    const inTransit = num(c.effective_in_transit);
    const usedShipments = (c.used_shipments || []).length;
    const flow = `<div class="v12-flow">
      ${v12FlowNode('01', 'target', '目标库存', `${targetStock}<small>件</small>`, (lead != null && safety != null) ? `日均 ${daily} ×（交期 ${num(lead)} + 安全 ${num(safety)}）` : '日均销量 ×（交期 + 安全天数）', '')}
      <div class="v12-flow-arrow">${icon('arrowRight', 16)}</div>
      ${v12FlowNode('02', 'layers', '净缺口', `${netGap}<small>件</small>`, hasInv ? `目标 ${targetStock} − 现存 ${num(c.on_hand)} − FBA ${num(c.fba)} − 在途 ${inTransit}` : '目标库存 − 现存 − FBA − 有效在途', '')}
      <div class="v12-flow-arrow">${icon('arrowRight', 16)}</div>
      ${v12FlowNode('03', 'cart', '建议补货量', `${num(c.suggested_qty)}<small>件</small>`, `⌈max(${netGap}, ${num(c.moq)}) ÷ ${num(c.carton)}⌉ × ${num(c.carton)}`, 'accent')}
      <div class="v12-flow-arrow">${icon('arrowRight', 16)}</div>
      ${v12FlowNode('04', 'wallet', '采购货值', `¥${num(c.cargo_value_cny, 2)}`, `${num(c.suggested_qty)} × ¥${num(c.unit_cost, 2)}`, 'money')}
    </div>`;
    const facts = [
      ['日均销量', `${daily} <em>件/天</em>`],
      ['交期 / 安全天数', (lead != null && safety != null) ? `${num(lead)} <em>天</em> / ${num(safety)} <em>天</em>` : '—'],
      ['现存 / FBA', hasInv ? `${num(c.on_hand)} <em>件</em> / ${num(c.fba)} <em>件</em>` : '—'],
      ['有效在途', `${inTransit} <em>件</em>${usedShipments ? ` · 抵扣 ${usedShipments} 个货件` : ''}`],
      ['MOQ / 箱规', `${num(c.moq)} <em>件</em> / ${num(c.carton)} <em>件</em>`],
      ['单位成本', `¥${num(c.unit_cost, 2)}`],
      ['目标到仓日', esc(c.target_arrival || '—')],
      ['审批路由', route ? `${esc((V12_ROUTE[route] || [route])[0])} <em>${esc(route)}</em>` : '—'],
    ];
    const factsHTML = `<div class="v12-facts">${facts.map(([k, v]) => `<div class="v12-fact"><div class="k">${esc(k)}</div><div class="v">${v}</div></div>`).join('')}</div>`;
    const src = [];
    if (d.sales_window_source) src.push(`销量口径：${esc(d.sales_window_source)}`);
    if (d.in_transit_source) src.push(`在途口径：${esc(d.in_transit_source)}`);
    return `<div class="v12-res">
      ${v12Banner('ok', 'check', `补货计算完成 · ${esc(d.sku || '')} ${route ? v12RouteBadge(route, '审批路由') : ''}`, '按规则逐步计算，关键输入与结果均可复核', chips)}
      <div class="v12-panel">
        <div class="v12-ptitle">${icon('spark', 13)} 补货计算链路<span class="v12-ptitle-sub">从目标库存到采购货值</span></div>
        ${flow}
      </div>
      <div class="v12-panel">
        <div class="v12-ptitle">${icon('layers', 13)} 关键输入与参数</div>
        ${factsHTML}
      </div>
      ${src.length ? `<div class="v12-note">${icon('database', 13)}<span>${src.join('；')}</span></div>` : ''}
      <div class="v12-note">${icon('shield', 13)}<span>本结果为诊断与建议，实际采购须人工确认。</span></div>

    </div>`;
  }

  function v12SupplierHTML(d) {
    if (d.status === 'STOPPED' || !d.recommended) {
      return `<div class="v12-res">${v12Stop(d, d.stop_reason === 'no_compliant_supplier' ? '无可推荐供应商' : '供应商评分已停止')}
        <div class="v12-note">${icon('info', 13)}<span>所有候选供应商合规校验未通过（仅 compliance=ok 可进入评分）或主数据状态非启用；按规则不输出推荐，不编造排序。</span></div>
        </div>`;
    }
    const w = d.recommended; const cands = d.candidates || [];
    const reasons = (d.reasons || []).map((r) => `<li>${esc(r)}</li>`).join('');
    const rows = cands.map((c, i) => `<tr class="${c.supplier_id === w.supplier_id ? 'v12-win' : ''}">
      <td class="num">${i + 1}</td><td class="strong">${esc(c.supplier_id)}${c.supplier_id === w.supplier_id ? ' <span class="badge b-success">推荐</span>' : ''}</td>
      <td>${esc(c.name || '—')}</td><td class="num">¥${num(c.price, 2)}</td><td class="num">${c.lead_time_days} 天</td><td class="num">${num(c.moq)}</td>
      <td class="num">${num((c.scores || {}).price, 1)} / ${num((c.scores || {}).lead_time, 1)} / ${num((c.scores || {}).quality, 1)} / ${num((c.scores || {}).moq, 1)}</td>
      <td class="num strong">${num(c.total_score, 2)}</td></tr>`).join('');
    return `<div class="v12-res">
      ${v12Banner('ok', 'check', `推荐供应商：${esc(w.name || w.supplier_id)}（${esc(w.supplier_id)}）<span class="score-pill">${num(w.total_score, 2)} 分</span>`,
        `价格 40% · 交期 30% · 质量 20% · MOQ 10%；合规硬过滤后归一化评分（最优者 100）`)}
      <div class="v12-kpis" style="grid-template-columns:repeat(4,minmax(0,1fr))">
        ${v12Kpi('单价 / 交期', `¥${num(w.price, 2)} <small>· ${w.lead_time_days} 天</small>`, esc(w.quality_note || '无质量备注'), 'accent')}
        ${v12Kpi('MOQ', `${num(w.moq)}<small>件</small>`, '起订量下限校验')}
        ${v12Kpi('候选供应商', `${cands.length}<small>家</small>`, `合规剔除 ${(d.excluded || []).length} 家`)}
        ${v12Kpi('推荐理由', `${(d.reasons || []).length}<small>条</small>`, '含价格 / 交期取舍')}
      </div>
      <div class="v12-panel"><div class="v12-ptitle">${icon('info', 13)} 推荐理由</div><ul class="v12-list">${reasons || '<li>—</li>'}</ul></div>
      <div class="v12-panel"><div class="v12-ptitle">${icon('layers', 13)} 候选供应商评分排序<span class="v12-ptitle-sub">价格 / 交期 / 质量 / MOQ 分 → 综合分</span></div>
        <div class="table-wrap"><table class="tbl v12-tbl"><thead><tr><th class="num">#</th><th>供应商</th><th>名称</th><th class="num">单价</th><th class="num">交期</th><th class="num">MOQ</th><th class="num">分项得分</th><th class="num">综合分</th></tr></thead>
        <tbody>${rows || '<tr><td colspan="8"><div class="empty">无候选供应商</div></td></tr>'}</tbody></table></div></div>

    </div>`;
  }

  function v12RunHTML(d) {
    const status = String(d.status || '—');
    const repl = d.replenishment || {}; const calc = repl.calculation || {};
    const sup = d.supplier || {}; const po = d.purchase_order || {};
    const ap = d.approval || {}; const arr = d.arrival || {}; const rcpt = po.erp_receipt || {};
    const winner = sup.recommended || {};
    const apState = ap.state || '';
    const stopAtRepl = repl.status === 'STOPPED';
    const stopAtSup = !stopAtRepl && sup.status === 'STOPPED';
    const s1Done = calc.suggested_qty != null;
    const s2Done = !!(winner.supplier_id);
    const s3Done = !!po.po_id;
    const routeCode = po.approval_route || repl.approval_route || '';
    const riskCode = po.risk || '';
    const history = Array.isArray(ap.history) ? ap.history : [];
    const lastActor = ap.approver || (history.filter((h) => h.actor).slice(-1)[0] || {}).actor || '';
    const historyText = history.length
      ? history.map((h) => `${h.from || ''}→${h.to || ''}${h.actor ? `（${h.actor}）` : ''}`).join('  ·  ')
      : '';

    // ERP 回执：审批驳回只是「未写入」，不是回执校验失败；只有 FAILED 才算未通过
    const erpSub = rcpt.po_no ? `${rcpt.po_no}`
      : (status === 'PENDING_APPROVAL' ? '待审批后写入'
      : (status === 'REJECTED' ? '审批驳回，未写入'
      : (status === 'DENIED' ? '未写入'
      : ((status === 'FAILED' || po.status === 'rejected') ? '已拒绝' : '—'))));
    const erpSt = (stopAtRepl || stopAtSup) ? 'skip'
      : rcpt.po_no ? 'done'
      : ((status === 'FAILED' || (po.status === 'rejected' && status !== 'REJECTED')) ? 'fail'
      : (status === 'PENDING_APPROVAL' ? 'wait'
      : ((status === 'REJECTED' || status === 'DENIED') ? 'skip' : 'wait')));

    const steps = [
      { t: '① 补货计算', sub: s1Done ? `建议 ${num(calc.suggested_qty)} 件` : (stopAtRepl ? (repl.stop_label || repl.stop_reason || '已停止') : '—'), st: stopAtRepl ? 'fail' : (s1Done ? 'done' : 'wait') },
      { t: '② 供应商评分', sub: s2Done ? `推荐 ${winner.supplier_id} · ${num(winner.total_score, 2)} 分` : (stopAtSup ? '无合规供应商' : '—'), st: stopAtRepl ? 'skip' : (stopAtSup ? 'fail' : (s2Done ? 'done' : 'wait')) },
      { t: '③ 采购草稿', sub: s3Done ? `${po.po_id} · ${num(po.qty)} 件` : (status === 'DENIED' ? '策略拒绝，未创建' : '—'), st: (stopAtRepl || stopAtSup) ? 'skip' : (status === 'DENIED' ? 'fail' : (s3Done ? 'done' : 'wait')) },
      { t: '④ 审批', sub: apState ? `${(V12_STATUS[apState] || [apState])[0]}${lastActor ? ` · ${lastActor}` : ''}` : (status === 'DENIED' ? '策略拒绝' : '—'), st: (stopAtRepl || stopAtSup) ? 'skip' : (!apState ? (status === 'DENIED' ? 'skip' : 'wait') : apState === 'REJECTED' ? 'fail' : (apState === 'PENDING' ? (status === 'PENDING_APPROVAL' ? 'active' : 'wait') : 'done')) },
      { t: '⑤ ERP 回执', sub: erpSub, st: erpSt },
      { t: '⑥ 到货跟踪', sub: arr.eta ? `${String(arr.eta).slice(0, 10)} · ${arr.status === 'arrived' ? '已到货' : '计划到货'}` : (status === 'PENDING_APPROVAL' ? '待审批后生成' : '—'), st: (stopAtRepl || stopAtSup) ? 'skip' : arr.eta ? 'done' : (status === 'PENDING_APPROVAL' ? 'wait' : (status === 'REJECTED' || status === 'DENIED' || status === 'FAILED' ? 'skip' : 'wait')) },
    ];
    const stepsHTML = steps.map((x) => `<div class="v12-step ${x.st}"><span class="v12-dot">${x.st === 'done' ? icon('check', 14) : x.st === 'fail' ? icon('x', 14) : x.st === 'active' ? icon('clock', 14) : x.st === 'skip' ? '–' : '·'}</span><div class="v12-stitle">${x.t}</div><div class="v12-sstep-sub">${esc(x.sub)}</div></div>`).join('');

    const tone = status === 'COMPLETED' ? 'ok' : (status === 'PENDING_APPROVAL' ? 'info' : ((status === 'STOPPED' || status === 'FAILED' || status === 'DENIED') ? 'danger' : 'warn'));
    const ic = status === 'COMPLETED' ? 'check' : (status === 'PENDING_APPROVAL' ? 'clock' : (status === 'REJECTED' ? 'x' : 'alert'));
    const titleMap = { COMPLETED: '端到端运行已完成', PENDING_APPROVAL: '端到端运行完成 · 等待审批人处理', STOPPED: '端到端运行已停止（遇阻即停）', FAILED: '端到端运行失败', REJECTED: '采购单已被驳回', DENIED: '采购单已被策略拒绝' };
    const subMap = {
      COMPLETED: '补货 → 供应商 → 采购草稿 → 审批 → 回执 → 到货跟踪，全链路完成',
      PENDING_APPROVAL: '已生成采购草稿并进入审批状态机，等待审批人批准或驳回',
      STOPPED: '任一环节遇阻即停：不擅自减量、不继续下单',
      FAILED: 'ERP 回执校验未通过或流程失败，未形成有效采购',
      REJECTED: '审批人已驳回采购单，未写入 ERP',
      DENIED: '策略判定拒绝该写操作，未生成审批单、未写入 ERP',
    };
    const title = `${titleMap[status] || '端到端运行结果'} ${v12Badge(status)}`;
    const chips = v12Chips([
      ['运行 ID', `<code>${esc(d.run_id || '—')}</code>`],
      ['SKU', esc(d.sku_key || '—')],
      ['观察日', esc(String(d.as_of || '—').slice(0, 10))],
      ['检查点', esc(d.checkpoint || '—')],
      ['幂等键', `<code>${esc(d.idempotency_key || '—')}</code>`],
      d.idempotent_replay ? ['幂等重放', '复用原运行，不新建草稿'] : null,
    ]);

    const kpiHTML = s3Done ? `<div class="v12-kpis">
      ${v12Kpi('建议补货量', s1Done ? `${num(calc.suggested_qty)}<small>件</small>` : `${num(po.qty)}<small>件</small>`, s1Done ? `净缺口 ${num(calc.net_gap, 2)} 件 · MOQ ${num(calc.moq)} / 箱规 ${num(calc.carton)}` : '', 'accent')}
      ${v12Kpi('采购货值', po.total != null ? `¥${num(po.total, 2)}` : (calc.cargo_value_cny != null ? `¥${num(calc.cargo_value_cny, 2)}` : '—'), po.unit_price != null ? `单价 ¥${num(po.unit_price, 2)} × 数量 ${num(po.qty)} 件` : (calc.unit_cost != null ? `单位成本 ¥${num(calc.unit_cost, 2)}` : ''))}
      ${v12Kpi('推荐供应商', (winner.supplier_id || po.supplier_id) ? `${esc(winner.name || po.supplier_id || '—')}${winner.supplier_id ? `<small>${esc(winner.supplier_id)}</small>` : ''}` : '—', winner.supplier_id ? `${num(winner.total_score, 2)} 分 · 交期 ${num(winner.lead_time_days)} 天 · MOQ ${num(winner.moq)}` : '')}
      ${v12Kpi('审批路由 / 风险', routeCode ? `${esc((V12_ROUTE[routeCode] || [routeCode])[0])}<small>${esc(V12_RISK[riskCode] || riskCode || '—')}</small>` : '—', (ap.required_approvers || []).length ? `审批链：${esc((ap.required_approvers || []).join(' → '))}` : (routeCode ? `策略版本 ${esc(repl.policy_version || 'v1')}` : ''))}
    </div>` : '';

    const erpBadge = rcpt.po_no ? '<span class="badge b-success">已确认</span>'
      : ((status === 'FAILED' || (po.status === 'rejected' && status !== 'REJECTED')) ? '<span class="badge b-danger">未通过</span>'
      : (status === 'PENDING_APPROVAL' ? '<span class="badge b-warning">待写入</span>' : '<span class="badge b-neutral">未写入</span>'));
    const arrBadge = arr.eta ? `<span class="badge ${arr.status === 'arrived' ? 'b-success' : 'b-info'}">${arr.status === 'arrived' ? '已到货' : '计划到货'}</span>`
      : (status === 'PENDING_APPROVAL' ? '<span class="badge b-warning">待生成</span>' : '<span class="badge b-neutral">未生成</span>');
    const docsHTML = s3Done ? `<div class="v12-docs">
      <div class="v12-doc">
        <div class="v12-doc-head"><span class="v12-doc-ic">${icon('cart', 14)}</span><span>采购草稿</span>${v12Badge(po.status || '—')}</div>
        <div class="v12-drows">
          ${v12Drow('采购单号', `<span class="v12-mono">${esc(po.po_id || '—')}</span>`)}
          ${v12Drow('供应商', `${esc(po.supplier_id || '—')}${winner.name ? ` · ${esc(winner.name)}` : ''}`)}
          ${v12Drow('数量 × 单价', `${num(po.qty)} 件 × ¥${num(po.unit_price, 2)}`)}
          ${v12Drow('合计金额', `<b>¥${num(po.total, 2)}</b>`)}
          ${v12Drow('审批路由 / 风险', routeCode ? `${v12RouteBadge(routeCode)}<span class="v12-risk">${esc(V12_RISK[riskCode] || riskCode || '—')}</span>` : '—')}
        </div>
      </div>
      <div class="v12-doc">
        <div class="v12-doc-head"><span class="v12-doc-ic violet">${icon('shield', 14)}</span><span>审批流转</span>${apState ? v12Badge(apState) : '<span class="badge b-neutral">无审批单</span>'}</div>
        <div class="v12-drows">
          ${v12Drow('审批单号', ap.approval_id ? `<span class="v12-mono">${esc(ap.approval_id)}</span>` : '—')}
          ${v12Drow('审批链', (ap.required_approvers || []).length ? esc((ap.required_approvers || []).join(' → ')) : '—')}
          ${v12Drow('审批人', lastActor ? esc(lastActor) : (apState === 'PENDING' ? '等待审批人处理' : '—'))}
          ${v12Drow('状态机流转', historyText ? `<span class="v12-mono">${esc(historyText)}</span>` : '—', { block: true })}
        </div>
      </div>
      <div class="v12-doc">
        <div class="v12-doc-head"><span class="v12-doc-ic ok">${icon('database', 14)}</span><span>ERP 回执</span>${erpBadge}</div>
        <div class="v12-drows">
          ${v12Drow('PO 号', rcpt.po_no ? `<span class="v12-mono">${esc(rcpt.po_no)}</span>` : '—')}
          ${v12Drow('回执状态', esc(rcpt.status || (status === 'PENDING_APPROVAL' ? '待审批通过后写入' : '—')))}
          ${v12Drow('写入方式', rcpt.stub ? '回执' : (rcpt.po_no ? '—' : (status === 'PENDING_APPROVAL' ? '审批通过后生成' : '未写入')))}
          ${v12Drow('重复请求', rcpt.idempotent_replay ? '同一请求返回同一回执' : (rcpt.po_no ? '首次写入' : '—'))}
          ${v12Drow('回执说明', esc(rcpt.message || (status === 'PENDING_APPROVAL' ? '等待审批人批准后生成回执' : '—')), { block: true })}
        </div>
      </div>
      <div class="v12-doc">
        <div class="v12-doc-head"><span class="v12-doc-ic cyan">${icon('supply', 14)}</span><span>到货跟踪</span>${arrBadge}</div>
        <div class="v12-drows">
          ${v12Drow('预计到货日', arr.eta ? `<span class="v12-mono">${esc(String(arr.eta).slice(0, 10))}</span>` : '—')}
          ${v12Drow('到货状态', arr.eta ? (arr.status === 'arrived' ? '已到货' : '计划到货') : (status === 'PENDING_APPROVAL' ? '审批通过后生成' : '—'))}
          ${v12Drow('供应商交期', arr.lead_days != null ? `${num(arr.lead_days)} 天` : (winner.lead_time_days != null ? `${num(winner.lead_time_days)} 天` : '—'))}
          ${v12Drow('观察日', esc(String(arr.as_of || d.as_of || '—').slice(0, 10)))}
          ${v12Drow('计算口径', 'ETA = 下单日 + 供应商交期', { block: true })}
        </div>
      </div>
    </div>` : '';

    const notes = [];
    if (status === 'PENDING_APPROVAL') notes.push('下一步：切到「审批人」角色（采购经理 / 财务 / 负责人），在页面顶部「待审批采购单」列表点「批准 / 驳回」。');
    const stopCode = d.stop_reason || repl.stop_reason || sup.stop_reason;
    const stopLabel = repl.stop_label || sup.stop_label || '';
    if (status === 'STOPPED') notes.push(`停止原因：${stopLabel || stopCode || '遇阻即停'}${stopCode ? `（${stopCode}）` : ''}；按业务规则遇阻即停，不擅自减量。`);
    if (status === 'REJECTED') notes.push(`${lastActor || '审批人'} 已驳回采购单，未写入 ERP；可调整方案后重新发起运行。`);
    if (status === 'DENIED') notes.push('规则判定为拒绝：写操作被拦截，未生成审批单、未写入业务数据；请确认自治档与规则版本。');
    if (status === 'FAILED') notes.push('ERP 回执校验未通过，流程失败；未形成有效采购，请核对供应商主数据与采购数量。');
    if (rcpt.message) notes.push(`ERP 回执说明：${rcpt.message}${rcpt.idempotent_replay ? '（幂等返回同一回执）' : ''}`);
    if ((sup.reasons || []).length) notes.push(`推荐理由：${(sup.reasons || []).join('；')}`);
    if (status === 'COMPLETED' && arr.eta) notes.push(`到货跟踪：ETA ${String(arr.eta).slice(0, 10)}（下单日 + 供应商交期 ${num(arr.lead_days)} 天），状态 ${arr.status === 'arrived' ? '已到货' : '计划到货'}。`);
    if (d.idempotent_replay) notes.push('幂等重放：同幂等键同数量重复提交，返回原运行记录，未新建草稿 / PO / 回执。');
    if (status === 'PENDING_APPROVAL') notes.push('审批回执与到货跟踪将在审批通过后生成；运行记录与审批进度已保存，服务重启后可继续恢复。');
    const notesHTML = notes.length ? `<div class="v12-panel"><div class="v12-ptitle">${icon('info', 13)} 运行说明</div><ul class="v12-list">${notes.map((n) => `<li>${esc(n)}</li>`).join('')}</ul></div>` : '';

    return `<div class="v12-res">
      ${v12Banner(tone, ic, title, subMap[status] || '端到端运行结果', chips)}
      <div class="v12-panel">
        <div class="v12-ptitle">${icon('supply', 13)} 端到端链路<span class="v12-ptitle-sub">补货 → 供应商 → 采购草稿 → 审批 → ERP 回执 → 到货</span></div>
        <div class="v12-steps">${stepsHTML}</div>
      </div>
      ${kpiHTML}
      ${docsHTML}
      ${notesHTML}

    </div>`;
  }

  function v12AuditHTML(d) {
    const recs = d.records || [];
    const ob = d.by_outcome || {}; const br = d.by_risk || {};
    const outcomeChips = Object.entries(ob).map(([k, v]) => `<span class="badge b-neutral">${esc(k)} · ${num(v)}</span>`).join(' ') || '<span class="faint">—</span>';
    const riskChips = Object.entries(br).map(([k, v]) => `<span class="badge b-neutral">${esc(k)} · ${num(v)}</span>`).join(' ') || '<span class="faint">—</span>';
    const rows = recs.slice(0, 20).map((r) => `<tr><td class="nowrap tiny">${esc(String(r.created_at || '').replace('T', ' ').slice(0, 19))}</td><td>${esc(r.action_type || '—')}</td><td class="strong">${esc(r.object_ref || '—')}</td><td>${esc(r.risk_level || '—')}</td><td>${esc(r.outcome || '—')}</td><td class="tiny">${esc(r.policy_version || '—')}</td><td class="tiny">${esc(r.idempotency_key || '—')}</td></tr>`).join('');
    return `<div class="v12-res">
      ${v12Banner('info', 'clipboard', `审计看板 · ${num(d.total)} 条记录`, '当前筛选条件下的动作记录与聚合统计')}
      <div class="v12-kpis" style="grid-template-columns:repeat(3,minmax(0,1fr))">
        ${v12Kpi('记录数', `${num(d.total)}<small>条</small>`, '当前筛选条件', 'accent')}
        ${v12Kpi('按结果', outcomeChips, '')}
        ${v12Kpi('按风险等级', riskChips, '')}
      </div>
      ${rows ? `<div class="v12-panel"><div class="v12-ptitle">${icon('clipboard', 13)} 记录明细（展示前 ${Math.min(20, recs.length)} / ${num(d.total)} 条）</div><div class="table-wrap"><table class="tbl v12-tbl"><thead><tr><th>时间</th><th>动作</th><th>对象</th><th>风险</th><th>结果</th><th>规则版本</th><th>请求标识</th></tr></thead><tbody>${rows}</tbody></table></div></div>` : ''}

    </div>`;
  }

  function v12PolicyHTML(d) {
    const vs = d.versions || {};
    const cards = Object.entries(vs).map(([k, v]) => `<div class="v12-panel"><div class="v12-ptitle">${icon('file', 13)} ${esc(k)} <span class="badge b-neutral">生效 ${esc(v.effective_from || '—')}</span></div>
      <div class="tiny muted" style="line-height:1.8">低风险上限 &lt; ¥${num(v.low_max)} → 自动通过；中风险 ¥${num(v.low_max)}–¥${num(v.high_min)} → 需审批；高风险 &gt; ¥${num(v.high_min)} → 多人审批<br>${esc(v.note || '')}</div></div>`).join('');
    return `<div class="v12-res">${v12Banner('info', 'file', `策略版本 ${Object.keys(vs).join(' / ')}`, '同一金额可按不同规则版本复算为不同风险档')}${cards}</div>`;
  }

  async function v12Supply(action, runIdArg) {
    const box = $('#v12-supply-result'); if (!box) return;
    const sku = (($('#v12-sku') || {}).value || '').trim();
    const key = (($('#v12-key') || {}).value || '').trim();
    if (runIdArg) { const ri = $('#v12-runid'); if (ri) ri.value = runIdArg; }
    const runId = String(runIdArg || '').trim() || (($('#v12-runid') || {}).value || '').trim() || State.supply.v12RunId || '';
    const needSku = ['plan_replenishment', 'select_supplier', 'run_pipeline'].includes(action);
    const needRun = ['approve_order', 'reject_order', 'resume_run'].includes(action);
    if (needSku && !sku) { toast('请输入 SKU', 'error'); return; }
    if (needRun && !runId) { toast('请先执行端到端运行或填写运行 ID', 'error'); return; }
    const callAction = action === 'reject_order' ? 'approve_order' : action;
    let payload = {};
    if (action === 'plan_replenishment') payload = { sku, idempotency_key: key || undefined };
    else if (action === 'select_supplier') payload = { sku };
    else if (action === 'run_pipeline') payload = { sku, idempotency_key: key || undefined };
    else if (action === 'approve_order') payload = { run_id: runId, action: 'approve' };
    else if (action === 'reject_order') payload = { run_id: runId, action: 'reject' };
    else if (action === 'resume_run') payload = { run_id: runId };
    box.innerHTML = `<div class="loading-block" style="padding:14px"><div class="spinner sm"></div><span>${action === 'run_pipeline' ? '端到端运行中（补货→采购→审批单）…' : '确定性计算中…'}</span></div>`;
    try {
      const r = await callAgent('supply_chain', callAction, payload);
      const d = r.data || {};
      if (action === 'run_pipeline' && d.run_id) {
        State.supply.v12RunId = d.run_id;
        const ri = $('#v12-runid'); if (ri) ri.value = d.run_id;
      }
      box.innerHTML = v12ResultHTML(action, d);
      if (['run_pipeline', 'approve_order', 'reject_order', 'resume_run'].includes(action)) { loadPending(); loadPurchaseOrders(); }
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }

  function drawSupply() {
    const view = $('#view'); if (!view || !State.supply.data) return;
    $$('#sc-tabs .tab').forEach((t) => t.classList.toggle('active', t.dataset.tab === State.supply.tab));
    const el = $('#sc-content'); if (!el) return;
    const d = State.supply.data;
    if (State.supply.tab === 'plan') el.innerHTML = supplyPlanHTML(d.plan);
    else if (State.supply.tab === 'logistics') el.innerHTML = supplyLogisticsHTML(d.logistics);
    else el.innerHTML = supplyInventoryHTML(d.overview);
  }

  function supplyInventoryHTML(ov) {
    const s = ov.summary; const filter = State.supply.filter || 'all';
    const list = ov.skus.filter((x) => filter === 'all' || x.health === filter);
    const order = ['all', 'stockout_risk', 'low', 'healthy', 'high', 'nodata'];
    const labels = { all: '全部', ...s.health_labels };
    const counts = { all: s.sku_count, ...s.health_counts };
    const chips = order.map((k) => `<button class="fchip ${filter === k ? 'active' : ''}" data-filter="${k}">${labels[k]}<span class="n">${counts[k] || 0}</span></button>`).join('');
    const size = PLAN_SIZES.includes(Number(State.supply.invSize)) ? Number(State.supply.invSize) : 10;
    const total = list.length;
    const pages = Math.max(1, Math.ceil(total / size));
    const page = Math.min(Math.max(1, Number(State.supply.invPage || 1)), pages);
    State.supply.invPage = page;
    const pageList = list.slice((page - 1) * size, page * size);
    const rows = pageList.map((x) => {
      const expanded = State.supply.expanded === x.sku;
      const cov = x.coverage_days; const width = Math.min(100, Math.max(4, (cov == null ? 0 : cov / 60 * 100)));
      const covTxt = cov == null ? '—' : `${cov} 天`;
      const scopeMini = [x.local ? `本地 ${num(x.local)}` : '', x.fba ? `FBA ${num(x.fba)}` : '', x.overseas ? `海外 ${num(x.overseas)}` : '', x.other ? `其他 ${num(x.other)}` : ''].filter(Boolean).join(' · ') || '—';
      const main = `<tr class="clickable ${expanded ? 'expanded' : ''}" data-sku="${esc(x.sku)}">
        <td><div class="cell-main">${esc(x.name)}</div><div class="cell-sub">${esc(x.sku)} · ${esc(x.category || '未分类')}</div></td>
        <td class="num"><span class="strong">${num(x.stock)}</span><div class="cell-sub">可用 ${num(x.available)} · 次品 ${num(x.defective)}</div></td>
        <td><div class="tiny muted">${esc(scopeMini)}</div></td>
        <td class="num">${x.daily_sales != null ? x.daily_sales : '—'}</td>
        <td style="min-width:132px"><div class="bar-row"><div class="bar ${HEALTH_BAR[x.health]}"><i style="width:${width}%"></i></div><span class="val">${covTxt}</span></div></td>
        <td>${badge(x.health_label, HEALTH_BADGE[x.health])}</td>
        <td>${x.urgency ? badge(String(x.urgency), URGENCY_BADGE[x.urgency_group] || 'b-neutral') : '<span class="faint">—</span>'}</td>
        <td class="num">${x.repl_suggested_qty > 0 ? `<span class="strong" style="color:#2f49e0">${num(x.repl_suggested_qty)} 件</span>` : '<span class="faint">—</span>'}</td>
        <td class="right faint">${icon(expanded ? 'chevronDown' : 'chevronRight', 15)}</td></tr>`;
      if (!expanded) return main;
      const whs = (x.warehouses || []).map((w) => `<span class="badge outline">${esc(w.name)} · ${esc(({ local: '本地', fba: 'FBA', overseas: '海外', other: '其他' })[w.scope] || w.scope)}</span>`).join(' ');
      const detail = `<tr class="detail-tr"><td colspan="9"><div class="detail-panel">
        <div class="grid g3" style="gap:12px">
          <div class="kv"><div class="k">库存货值（成本口径）</div><div class="v">${yuan(x.stock_value)} <small>${num(x.stock)} 件</small></div></div>
          <div class="kv"><div class="k">可用 + 在途 / 覆盖天数</div><div class="v">${num(x.position)} 件 <small>${covTxt}（日均 ${x.daily_sales != null ? x.daily_sales : '—'}）</small></div></div>
          <div class="kv"><div class="k">ERP 补货建议</div><div class="v">${x.repl_suggested_qty > 0 ? num(x.repl_suggested_qty) + ' 件' : '—'} <small>${esc(x.urgency || '未分级')} · ${esc(x.status_text || '—')}</small></div></div>
          <div class="kv"><div class="k">采购交期 / 安全天数 / MOQ</div><div class="v" style="font-size:13px">${x.lead_days || x.product_lead_days || '—'} 天 / ${x.safety_days || '—'} 天 / ${x.moq || x.product_moq || '—'} 件</div></div>
          <div class="kv"><div class="k">预计断货日 / 建议采购日</div><div class="v" style="font-size:13px">${esc(x.stockout_date || '—')} / ${esc(x.suggested_purchase_date || '—')} ${x.stockout_overdue ? badge('断货日已过', 'b-danger') : ''}</div></div>
          <div class="kv"><div class="k">采购成本 / 售价 / 供应商</div><div class="v" style="font-size:13px">${yuan(x.cost)} / ${yuan(x.price)} · ${esc(x.supplier_name || '—')}</div></div>
        </div>
        <div class="sample-cat" style="margin-top:12px">${icon('layers', 12)} 仓储分布（${(x.warehouses || []).length} 个仓库）</div>
        <div class="chips-cell">${whs || '<span class="faint">—</span>'}</div>
        ${x.store_name ? `<div class="tiny faint" style="margin-top:8px">补货建议来源店铺：${esc(x.store_name)} · 建议单号 ${esc(x.repl_recommendation_no || '—')}</div>` : ''}
        <div class="tiny faint" style="margin-top:8px">健康度口径：覆盖天数 =（可用库存 + 在途）÷ ERP 日均销量；&lt; 采购交期 → 断货风险；&lt; 交期+安全天数 → 库存偏低；&gt; 120 天 → 库存偏高。库存总计与 ERP dashboard 的 inventory_quantity（76,456 件）一致，其中 69 条批次未归入三口径，标记为「其他」。</div>
      </div></td></tr>`;
      return main + detail;
    }).join('');
    return `<div class="card-body" style="padding-top:14px">
      ${s.risk_count > 0 ? notice(`当前有 <b>${s.risk_count}</b> 个 SKU 处于断货风险（可用+在途不足以覆盖采购交期），<b>${s.urgent_count}</b> 个 SKU 被 ERP 标记为紧急补货。建议优先处理红色 SKU，并结合「补货计划」确认建议量。`, 'warn', 'alert') : notice('当前没有断货风险 SKU。', 'success', 'check')}
      <div class="flex between flex-wrap" style="margin:14px 0 10px"><div class="filters">${chips}</div><div class="tiny faint">当前筛选 ${num(total)} 个 SKU · 共 ${s.sku_count} 个 SKU · ${s.inventory_rows} 条库存批次 · 库存货值 ${yuan(s.stock_value)} · 更新于 ${esc((ov.meta || {}).as_of || '')}</div></div>
      ${total ? listPager('inv', total, page, size) : ''}
      <div class="table-wrap" style="margin-top:8px"><table class="tbl">
        <thead><tr><th>商品（SKU / 类目）</th><th class="num">库存 / 可用</th><th>渠道分布（件）</th><th class="num">日均销量</th><th>覆盖天数</th><th>健康度</th><th>ERP 紧急度</th><th class="num">建议补货</th><th></th></tr></thead>
        <tbody>${rows || `<tr><td colspan="9"><div class="empty">该健康度下暂无 SKU</div></td></tr>`}</tbody></table></div>
      ${total ? listPager('inv', total, page, size) : ''}
      <div class="tiny faint" style="margin-top:10px">数据来源：真实库存、批次质量、补货建议与商品资料。点击任意 SKU 行查看补货上下文与仓储分布。</div>
    </div>`;
  }

  const PLAN_SIZES = [10, 20, 50, 100];

  function listPager(kind, total, page, size) {
    const pages = Math.max(1, Math.ceil(total / size));
    const cur = Math.min(Math.max(1, page), pages);
    const start = total ? (cur - 1) * size + 1 : 0;
    const end = Math.min(total, cur * size);
    const nums = [];
    let from = Math.max(1, cur - 3), to = Math.min(pages, from + 6);
    from = Math.max(1, to - 6);
    if (from > 1) { nums.push(1); if (from > 2) nums.push('…'); }
    for (let i = from; i <= to; i++) nums.push(i);
    if (to < pages) { if (to < pages - 1) nums.push('…'); nums.push(pages); }
    const numBtn = (n) => `<button class="pg-btn ${n === cur ? 'active' : ''}" data-${kind}-page="${n}" ${n === cur ? 'aria-current="page"' : ''}>${n}</button>`;
    return `<div class="pager">
      <span class="tiny muted">第 ${start}–${end} 条 / 共 ${total} 条 · 第 ${cur} / ${pages} 页</span>
      <div class="pager-btns">
        <button class="pg-btn" ${cur <= 1 ? 'disabled' : ''} data-${kind}-page="${cur - 1}" title="上一页">‹ 上一页</button>
        ${nums.map((n) => n === '…' ? '<span class="pg-gap">…</span>' : numBtn(n)).join('')}
        <button class="pg-btn" ${cur >= pages ? 'disabled' : ''} data-${kind}-page="${cur + 1}" title="下一页">下一页 ›</button>
      </div>
      <div class="pager-size"><span class="tiny faint">每页</span>${PLAN_SIZES.map((n) => `<button class="pg-size ${n === size ? 'active' : ''}" data-${kind}-size="${n}">${n}</button>`).join('')}<span class="tiny faint">条</span></div>
    </div>`;
  }

  function supplyPlanHTML(plan) {
    const s = plan.summary; const g = State.supply.planGroup || 'all';
    const list = plan.plan.filter((p) => g === 'all' || p.urgency_group === g);
    const gl = { all: '全部', urgent: '紧急', watch: '关注', healthy: '充足', other: '未分级' };
    const gc = { all: s.total, ...s.by_group };
    const chips = ['all', 'urgent', 'watch', 'healthy', 'other'].map((k) => `<button class="fchip ${g === k ? 'active' : ''}" data-pgroup="${k}">${gl[k]}<span class="n">${gc[k] || 0}</span></button>`).join('');
    const size = PLAN_SIZES.includes(Number(State.supply.planSize)) ? Number(State.supply.planSize) : 10;
    const total = list.length;
    const pages = Math.max(1, Math.ceil(total / size));
    const page = Math.min(Math.max(1, Number(State.supply.planPage || 1)), pages);
    State.supply.planPage = page;
    const pageList = list.slice((page - 1) * size, page * size);
    const rows = pageList.map((p) => `<tr>
      <td class="plan-status-cell">${badge(p.urgency_label, URGENCY_BADGE[p.urgency_group] || 'b-neutral')}<div class="cell-sub">${esc(p.urgency || '—')}</div></td>
      <td class="plan-product-cell"><div class="cell-main">${esc(p.name)}</div><div class="cell-sub">${esc(p.sku)}</div><div class="cell-sub" title="${esc(p.store_name)}">店铺：${esc(p.store_name || '—')}</div></td>
      <td class="num"><div class="plan-stack"><span>${p.daily_sales != null ? p.daily_sales : '—'} 件/日</span><span class="tiny muted">可用+在途 ${num(p.position)}</span><span class="tiny muted">覆盖 ${p.coverage_days == null ? '—' : p.coverage_days + ' 天'} · 交期/安全 ${p.lead_days}/${p.safety_days} 天</span></div></td>
      <td class="num"><div class="plan-stack"><span class="strong qty-primary">${num(p.erp_suggested_qty)}</span><span class="tiny muted">复核 ${p.domain_suggested_qty == null ? '—' : num(p.domain_suggested_qty)}${p.suggested_diff ? `（差 ${p.suggested_diff > 0 ? '+' : ''}${num(p.suggested_diff)}）` : ''}</span></div></td>
      <td class="num">${p.moq} ${p.moq_ok === false ? badge('不匹配', 'b-danger') : p.moq_ok === true ? badge('OK', 'b-success') : ''}</td>
      <td class="plan-state-cell"><div class="tiny">${esc(p.status_text || '—')}</div><div class="cell-sub">${p.stockout_date ? `<span class="${p.stockout_overdue ? 'diff-pos' : 'muted'}">预计断货 ${esc(String(p.stockout_date).slice(0, 10))}</span>` : '预计断货日 —'}</div></td>
      <td class="num">${p.estimated_cost > 0 ? yuan(p.estimated_cost) : '—'}</td>
      <td class="plan-advice-cell"><div class="tiny muted" style="line-height:1.6">${esc(p.advice)}</div></td></tr>`).join('');
    return `<div class="card-body" style="padding-top:14px">
      ${notice(`补货建议：共 ${s.total} 条，以下均为诊断与建议，需采购/运营人工确认。`, 'info', 'info')}
      ${s.moq_mismatch > 0 || s.stockout_overdue > 0 ? notice(`发现 <b>${s.moq_mismatch}</b> 条 ERP 建议量不是 MOQ 整数倍、<b>${s.stockout_overdue}</b> 条预计断货日已早于今天，建议优先复核。`, 'warn', 'alert') : ''}
      <div class="stat-strip" style="grid-template-columns:repeat(6,minmax(0,1fr));margin:14px 0">
        <div class="stat"><div class="k">紧急 / 关注</div><div class="v" style="color:#c03430">${s.by_group.urgent} <small>/ ${s.by_group.watch} 条</small></div><div class="s">ERP 紧急度分组（含 P1 等高优先）</div></div>
        <div class="stat"><div class="k">建议补货 SKU</div><div class="v">${num(s.suggested_skus)} <small>个</small></div><div class="s">建议量 &gt; 0 的 SKU</div></div>
        <div class="stat"><div class="k">合计建议补货量</div><div class="v">${num(s.total_suggested_qty)} <small>件</small></div><div class="s">ERP suggested_qty 合计</div></div>
        <div class="stat"><div class="k">预计采购金额</div><div class="v">${yuan(s.estimated_cost)}</div><div class="s">建议量 × ERP 商品采购成本</div></div>
        <div class="stat"><div class="k">MOQ 不匹配</div><div class="v" style="color:${s.moq_mismatch ? '#c03430' : '#0e1a2b'}">${s.moq_mismatch} <small>条</small></div><div class="s">ERP 建议量非 MOQ 整数倍</div></div>
        <div class="stat"><div class="k">断货日已过</div><div class="v" style="color:${s.stockout_overdue ? '#b45f06' : '#0e1a2b'}">${s.stockout_overdue} <small>条</small></div><div class="s">预计断货日早于系统当前日期</div></div>
      </div>
      <div class="filters" style="margin-bottom:10px">${chips}<span class="tiny faint" style="margin-left:auto;align-self:center">当前筛选 ${num(total)} 条 · 每页 ${size} 条</span></div>
      ${total ? listPager('plan', total, page, size) : ''}
      <div class="table-wrap plan-table-wrap" style="margin-top:8px"><table class="tbl plan-tbl">
        <thead><tr><th>紧急度</th><th>商品 / 店铺</th><th class="num">销量 / 库存 / 覆盖</th><th class="num">ERP 建议量 / 复核</th><th class="num">MOQ</th><th>状态 / 断货日</th><th class="num">预计金额</th><th>建议</th></tr></thead>
        <tbody>${rows || `<tr><td colspan="8"><div class="empty">该分组下暂无补货建议</div></td></tr>`}</tbody></table></div>
      ${total ? listPager('plan', total, page, size) : ''}
      <div class="tiny faint" style="margin-top:10px">数据来源：补货建议与商品资料；独立复核量按「日均 ×（交期+安全天数）−（可用+在途）」计算，仅用于发现口径偏差，不替代原有补货建议。</div>
    </div>`;
  }

  function statusBars(list, total) {
    return (list || []).map((x) => `<div class="bar-row" style="margin-bottom:7px"><span class="tiny muted" style="width:78px;flex-shrink:0">${esc(x.status)}</span><div class="bar"><i style="width:${Math.max(2, x.share)}%"></i></div><span class="val" style="width:78px">${num(x.count)} · ${x.share}%</span></div>`).join('') || `<div class="empty">${total ? '' : '暂无数据'}</div>`;
  }

  function supplyLogisticsHTML(log) {
    const s = log.summary;
    const overdueRows = log.overdue_purchase_orders.map((p) => `<tr>
      <td class="strong" style="font-family:Consolas,monospace;font-size:11.8px">${esc(p.order_sn)}</td><td>${esc(p.supplier_name || '—')}</td>
      <td class="num">${num(p.amount, 2)} ${esc(p.purchase_currency || '')}</td><td class="nowrap">${esc(p.planned_arrival || '—')}</td>
      <td class="num"><span class="diff-pos">${p.overdue_days} 天</span></td><td class="num">${num(p.pending_qty)}</td><td>${esc(p.warehouse_name || '—')}</td></tr>`).join('');
    const shipRows = log.overdue_shipments.map((x) => `<tr><td class="strong" style="font-family:Consolas,monospace;font-size:11.8px">${esc(x.shipment_id)}</td><td>${esc(x.shipment_name || '—')}</td><td>${esc(x.warehouse_name)} → ${esc(x.destination)}</td><td>${esc(x.carrier || '—')}</td><td>${badge(x.status_text || '—', 'b-warning')}</td><td class="nowrap">${esc(x.expected_arrival_date || '—')}</td><td class="num"><span class="diff-pos">${x.overdue_days} 天</span></td></tr>`).join('');
    const transferRows = log.transfers.map((t) => `<tr><td class="strong" style="font-family:Consolas,monospace;font-size:11.8px">${esc(t.order_sn)}</td><td>${esc(t.warehouse_name)} → ${esc(t.destination_name)}</td><td class="num">${num(t.quantity)}</td><td class="num">${num(t.in_transit_quantity)}</td><td>${badge(t.state || '—', 'b-warning')}</td><td class="nowrap">${esc(String(t.created_at || '').slice(0, 16))}</td></tr>`).join('');
    return `<div class="card-body" style="padding-top:14px">
      ${notice(`口径：货件 <b>ETA 已超期</b> = 状态非「已接收/已签收/部分签收/已取消」且预计到达日早于系统当前日期；采购单 <b>计划到货日已过</b> = 状态「待到货」且 planned_arrival 早于今天。以下为协同建议。`, 'info', 'supply')}
      <div class="stat-strip" style="grid-template-columns:repeat(6,minmax(0,1fr));margin:14px 0">
        <div class="stat"><div class="k">货件总数</div><div class="v">${num(s.shipment_total)} <small>个</small></div><div class="s">待配货/待发货 ${s.pending_shipments} · 运输中 ${s.in_transit_shipments}</div></div>
        <div class="stat"><div class="k">ETA 已超期货件</div><div class="v" style="color:${s.overdue_eta_count ? '#c03430' : '#0e1a2b'}">${s.overdue_eta_count} <small>个</small></div><div class="s">有 ETA 的货件 ${s.eta_known} 个</div></div>
        <div class="stat"><div class="k">调拨单 / 在途</div><div class="v">${num(s.transfer_total)} <small>/ ${s.in_transit_transfers} 张</small></div><div class="s">调拨状态以已接收为主</div></div>
        <div class="stat"><div class="k">采购单待到货</div><div class="v">${num(s.po_waiting_arrival)} <small>张</small></div><div class="s">其中计划到货日已过 ${s.po_overdue_count} 张</div></div>
        <div class="stat"><div class="k">待审核 / 待提交</div><div class="v">${num(s.po_pending_approval)} <small>/ ${s.po_pending_submit} 张</small></div><div class="s">采购单流转中；看板待审批 ${s.pending_approvals != null ? s.pending_approvals : '—'}</div></div>
        <div class="stat"><div class="k">待收货采购单</div><div class="v">${num(s.po_pending_receive != null ? s.po_pending_receive : '—')} <small>张</small></div><div class="s">待到货 + 部分入库（在途待收）</div></div>
      </div>
      <div class="grid g2" style="gap:16px">
        <div class="card" style="box-shadow:none;background:#fbfcff"><div class="card-body">
          <div class="card-title" style="font-size:14px;margin-bottom:10px">${icon('supply', 16)}货件状态分布 <span class="badge b-neutral" style="margin-left:6px">${s.shipment_total} 个</span></div>
          ${statusBars(log.shipment_status, s.shipment_total)}
        </div></div>
        <div class="card" style="box-shadow:none;background:#fbfcff"><div class="card-body">
          <div class="card-title" style="font-size:14px;margin-bottom:10px">${icon('file', 16)}采购单状态分布 <span class="badge b-neutral" style="margin-left:6px">${s.po_total} 张</span></div>
          ${statusBars(log.po_status, s.po_total)}
        </div></div>
      </div>
      <div class="card-title" style="font-size:14px;margin:20px 0 8px">${icon('alert', 16)}货件 ETA 已超期${s.overdue_eta_count > log.overdue_shipments.length ? `（展示最早 ${log.overdue_shipments.length} / 共 ${s.overdue_eta_count}）` : ''}</div>
      ${shipRows ? `<div class="table-wrap"><table class="tbl"><thead><tr><th>货件ID</th><th>货件名称</th><th>仓库 → 目的地</th><th>承运商</th><th>状态</th><th>预计到达</th><th class="num">超期</th></tr></thead><tbody>${shipRows}</tbody></table></div>` : `<div class="empty" style="padding:16px">${s.pending_shipments ? '当前待配货/待发货货件均未填写预计到达日，无法判定 ETA 超期；未提供预计到达日的货件不纳入超期统计。' : '没有 ETA 超期货件'}</div>`}
      <div class="card-title" style="font-size:14px;margin:20px 0 8px">${icon('clock', 16)}采购单计划到货日已过（状态「待到货」）${s.po_overdue_count > log.overdue_purchase_orders.length ? `<span class="badge b-neutral" style="margin-left:6px">展示最早 ${log.overdue_purchase_orders.length} / 共 ${s.po_overdue_count} 张</span>` : ''}</div>
      ${overdueRows ? `<div class="table-wrap"><table class="tbl"><thead><tr><th>采购单号</th><th>供应商</th><th class="num">金额</th><th>计划到货日</th><th class="num">超期</th><th class="num">待收数量</th><th>收货仓</th></tr></thead><tbody>${overdueRows}</tbody></table></div>` : `<div class="empty">没有超期的待到货采购单</div>`}
      <div class="card-title" style="font-size:14px;margin:20px 0 8px">${icon('layers', 16)}在途调拨单 <span class="badge b-neutral" style="margin-left:6px">${s.in_transit_transfers} 张</span></div>
      ${transferRows ? `<div class="table-wrap"><table class="tbl"><thead><tr><th>调拨单号</th><th>调出 → 调入</th><th class="num">数量</th><th class="num">在途</th><th>状态</th><th>创建时间</th></tr></thead><tbody>${transferRows}</tbody></table></div>` : `<div class="empty">ERP 中 ${s.transfer_total} 张调拨单当前均为已接收状态（in_transit_quantity = 0），无在途调拨。</div>`}
      <div class="tiny faint" style="margin-top:12px">数据来源：真实货件、调拨单、采购单与待审批统计。</div>
    </div>`;
  }

  // ------------------------------------------------------------------ boot
  async function init() {
    try { State.roleOptions = await api.get('/api/role-options'); } catch (e) { State.roleOptions = null; }
    normalizeIdentity();
    try { State.health = await api.get('/api/health'); } catch (e) { State.health = null; }
    renderSidebar(); renderTopbar();
    window.addEventListener('hashchange', onRoute);
    if (!location.hash) location.hash = '#/overview'; else onRoute();
    // 健康状态在首屏后再轻量刷新一次，避免阻塞
    setTimeout(() => { if (!State.health) initHealth(); }, 1500);
  }
  window.addEventListener('DOMContentLoaded', init);
})();
