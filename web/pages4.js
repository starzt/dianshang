/* 平台治理：用户与角色（需求文档 §5 / §12.2）＋ 管理员配置 ＋ 维护人员面板（无需登录，顶部切换角色） */
(function () {
  'use strict';
  const { State, api, $, $$, esc, icon, badge, toast, loadingHTML, errorHTML, pageHead, token, alive } = window.Core;
  const Pages = window.Pages;

  function roleLabel(cat, key) {
    const r = ((cat && cat.roles) || []).find((x) => x.key === key);
    return r ? r.label : key;
  }
  function currentMeta(cat) {
    return ((cat && cat.roles) || []).find((x) => x.key === ((State.identity && State.identity.role) || 'admin')) || { key: 'admin', label: '管理员', module: '平台通用', description: '', needs: '', permission_labels: ['全部权限'] };
  }
  function fmtBytes(n) {
    const v = Number(n || 0);
    if (v < 1024) return v + ' B';
    if (v < 1024 * 1024) return (v / 1024).toFixed(1) + ' KB';
    return (v / 1024 / 1024).toFixed(1) + ' MB';
  }
  function collect(root, attr) {
    const out = {};
    $$('[' + attr + ']', root).forEach((el) => { out[el.getAttribute(attr)] = el.value; });
    return out;
  }
  function fieldInput(item, attr, key) {
    const v = item.value == null ? '' : item.value;
    if (item.options) return `<select class="select" ${attr}="${esc(key)}">${item.options.map((o) => `<option value="${esc(o)}" ${String(o) === String(v) ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select>`;
    const num = item.type === 'float' || item.type === 'int';
    return `<input class="input" ${attr}="${esc(key)}" type="${num ? 'number' : 'text'}" value="${esc(v)}" ${num ? `step="${esc(item.step != null ? item.step : (item.type === 'int' ? 1 : 0.01))}" ${item.min != null ? `min="${esc(item.min)}"` : ''} ${item.max != null ? `max="${esc(item.max)}"` : ''}` : ''}>`;
  }

  Pages.roles = async function renderRoles() {
    const view = $('#view'); const tk = token();
    view.innerHTML = loadingHTML('加载用户与角色目录、权限矩阵与平台治理面板…');
    if (!State.roles) {
      try { State.roles = await api.get('/api/roles'); } catch (e) { if (alive(tk)) view.innerHTML = errorHTML(e.message); return; }
    }
    State.adminConfig = null; State.adminConfigError = null; State.maintenance = null; State.maintenanceError = null;
    try { const r = await api.get('/api/admin/config'); State.adminConfig = r.config; } catch (e) { State.adminConfigError = e; }
    try { const r = await api.get('/api/maintenance/status'); State.maintenance = r; } catch (e) { State.maintenanceError = e; }
    if (!alive(tk)) return;
    drawRoles();
  };

  function drawRoles() {
    const view = $('#view'); const cat = State.roles || { roles: [], actions: [], flows: {}, approver_identities: {} };
    if (!view) return;
    const meta = currentMeta(cat);
    const role = (State.identity && State.identity.role) || 'admin';
    const roleCards = (cat.roles || []).map((r) => `<div class="role-card ${r.key === role ? 'active' : ''}">
        <div class="flex between" style="gap:8px;align-items:flex-start"><div><div class="role-name">${esc(r.label)}</div><div class="tiny faint" style="font-family:Consolas,monospace">${esc(r.key)}</div></div>${r.key === role ? badge('当前角色', 'b-brand', 'check') : badge(r.module, 'b-neutral')}</div>
        <div class="tiny muted" style="margin-top:8px;line-height:1.65"><b>所属模块：</b>${esc(r.module)}<br><b>描述：</b>${esc(r.description)}<br><b>主要需求：</b>${esc(r.needs)}</div>
        <div class="flex wrap" style="margin-top:8px;gap:4px">${(r.permission_labels || []).map((x) => `<span class="role-perm">${esc(x)}</span>`).join('')}</div>
      </div>`).join('');
    const matrixRows = (cat.roles || []).map((r) => `<tr><td class="strong">${esc(r.label)}<div class="tiny faint" style="font-family:Consolas,monospace">${esc(r.key)}</div></td><td>${esc(r.module)}</td><td>${(r.permission_labels || []).map((x) => badge(x, x.startsWith('只读') ? 'b-neutral' : 'b-brand')).join(' ')}</td></tr>`).join('');
    const byAgent = {};
    (cat.actions || []).forEach((a) => { (byAgent[a.agent] = byAgent[a.agent] || []).push(a); });
    const actionDetails = Object.entries(byAgent).map(([agent, acts]) => `<details class="role-details"><summary>${esc(acts[0].agent_label)} · ${acts.length} 个动作</summary>
        <div class="table-wrap" style="margin-top:8px"><table class="tbl"><thead><tr><th>动作</th><th>所需权限</th><th>允许角色</th></tr></thead><tbody>
          ${acts.map((a) => `<tr><td><span class="strong" style="font-family:Consolas,monospace">${esc(a.action)}</span></td><td class="tiny">${esc(a.permission_label)}</td><td class="tiny">${a.roles.map((k) => esc(roleLabel(cat, k))).join('、')}</td></tr>`).join('')}
        </tbody></table></div></details>`).join('');
    const flows = Object.entries(cat.flows || {}).map(([name, steps]) => `<div class="flow-row"><span class="badge b-brand">${esc(name)}</span><div class="flow-steps">${steps.map((s, i) => `<span>${esc(s)}</span>${i < steps.length - 1 ? `<em>${icon('chevronRight', 12)}</em>` : ''}`).join('')}</div></div>`).join('');
    const adminError = State.adminConfigError;
    const adminPanel = adminError ? `<div class="notice warn">${icon('alert', 15)}<div><b>管理员配置不可用：</b>${esc(adminError.message)}<br>仅「管理员」角色可读写运行配置；当前角色：${esc(meta.label)}。可在顶部切换器切换为管理员后查看/编辑。</div></div>` : (() => {
      const cfg = State.adminConfig || { settings: {}, api_key: {}, llm: {} };
      const fields = Object.entries(cfg.settings || {}).map(([k, it]) => `<div class="field"><label>${esc(it.label)} <span class="tiny faint">${esc(k)}</span></label>${fieldInput(it, 'data-cfg-key', k)}</div>`).join('');
      const ak = cfg.api_key || {};
      return `<div class="notice info" style="margin-bottom:10px">${icon('shield', 15)}<div><b>API Key（只读）：</b>${ak.configured ? `已配置 · 来源 ${esc(ak.source || '环境变量')} · ${esc(ak.value || '***')}` : '未配置（使用离线规则引擎）'}。${esc(ak.note || '')}</div></div>
        <div class="form-row-3" style="gap:10px">${fields}</div>
        <div class="flex between flex-wrap" style="margin-top:10px;gap:8px"><div class="tiny faint">LLM 当前：${esc((cfg.llm || {}).provider || '—')} / ${esc((cfg.llm || {}).model || '—')}（${(cfg.llm || {}).enabled ? '已启用' : '未启用'}）· 运行期文件 ${esc(cfg.runtime_file || '')}</div>
          <button class="btn btn-primary btn-sm" data-save-admin>${icon('check', 14)}保存管理员配置</button></div>`;
    })();
    const maintError = State.maintenanceError;
    const maintPanel = maintError ? `<div class="notice warn">${icon('alert', 15)}<div><b>维护面板不可用：</b>${esc(maintError.message)}<br>仅「维护人员 / 管理员」可查看与执行维护操作；当前角色：${esc(meta.label)}。</div></div>` : (() => {
      const m = State.maintenance || {}; const c = m.caches || {};
      const stat = (label, obj) => `<div class="stat"><div class="k">${esc(label)}</div><div class="v" style="font-size:15px">${esc(obj.count != null ? obj.count + ' 个' : (obj.exists ? '存在' : '无'))}</div><div class="s">${fmtBytes(obj.bytes)}</div></div>`;
      const mcfg = (m.runtime_config && m.runtime_config.settings) || {};
      const mfields = Object.entries(mcfg).filter(([, it]) => it.maintainer).map(([k, it]) => `<div class="field"><label>${esc(it.label)} <span class="tiny faint">${esc(k)}</span></label>${fieldInput(it, 'data-mcfg-key', k)}</div>`).join('');
      return `<div class="stat-strip" style="grid-template-columns:repeat(4,minmax(0,1fr));margin-bottom:10px">
          ${stat('ERP 响应缓存', c.erp || {})}${stat('爬虫缓存', c.crawler || {})}${stat('工具缓存', c.research_tools || {})}${stat('调研缓存', c.research_cache || {})}
        </div>
        <div class="tiny muted" style="line-height:1.8;margin-bottom:8px">版本 ${esc(m.version || '—')} · 运行 ${esc(m.server_time || '—')} · 模型 ${esc(((m.llm || {}).provider) || '—')} / ${esc(((m.llm || {}).model) || '—')} · Trends 代理 ${esc(((m.crawler || {}).trends_resolved_proxy) || '直连')} · 默认策略版本 <b>${esc(((m.policy_versions || {}).active_default) || '—')}</b></div>
        <div class="flex wrap" style="gap:6px;margin-bottom:10px">
          <button class="btn btn-soft btn-sm" data-maint="clear_crawler_cache">${icon('refresh', 14)}清理爬虫/工具缓存</button>
          <button class="btn btn-soft btn-sm" data-maint="clear_erp_cache">${icon('database', 14)}清理 ERP 缓存</button>
          <button class="btn btn-soft btn-sm" data-maint="refresh_all_cache">${icon('sync', 14)}清理全部缓存</button>
          <button class="btn btn-ghost btn-sm" data-maint="list_tools">${icon('layers', 14)}查看工具清单</button>
          <span class="tiny muted" style="margin-left:8px">默认策略版本</span><select class="select" id="maint-policy" style="width:90px"><option value="v1" ${((m.policy_versions || {}).active_default) === 'v1' ? 'selected' : ''}>v1</option><option value="v2" ${((m.policy_versions || {}).active_default) === 'v2' ? 'selected' : ''}>v2</option></select>
          <button class="btn btn-ghost btn-sm" data-maint-set-policy>${icon('check', 14)}切换策略版本</button>
        </div>
        <details class="role-details" open><summary>维护配置（爬虫 / Trends / 模型 / 规则 / 策略版本）</summary><div class="form-row-3" style="gap:10px;margin-top:8px">${mfields}</div>
          <div style="margin-top:8px"><button class="btn btn-primary btn-sm" data-save-maint>${icon('check', 14)}保存维护配置</button></div></details>
        <div id="maint-out" class="mt-12"></div>`;
    })();
    view.innerHTML = `
      ${pageHead('用户与角色', '需求文档 §5 用户与角色 / §12.2 权限控制：无需登录，顶部切换器选择角色；所有角色全模块只读可见，业务动作按角色授权，越权后端返回 403；审批人合并为一个角色并可切换采购经理 / 财务 / 负责人子身份。', `
        ${badge('当前角色：' + meta.label, 'b-brand', 'user')}${State.identity.role === 'approver' ? badge('审批身份：' + ((cat.approver_identities || {})[State.identity.approver_identity] || {}).label, 'b-info') : ''}`)}
      <div class="card">
        <div class="card-body">
          <div class="flex between flex-wrap" style="gap:12px;align-items:flex-start">
            <div><div class="card-title" style="font-size:16px">${icon('user', 17)}当前身份：${esc(meta.label)} <span class="tiny faint" style="font-family:Consolas,monospace">${esc(meta.key)}</span></div>
              <div class="tiny muted" style="margin-top:6px;line-height:1.75"><b>所属模块：</b>${esc(meta.module || '平台通用')} · <b>描述：</b>${esc(meta.description || '')}<br><b>主要需求：</b>${esc(meta.needs || '')}</div>
              <div class="flex wrap" style="margin-top:8px;gap:4px">${(meta.permission_labels || []).map((x) => `<span class="role-perm">${esc(x)}</span>`).join('')}</div></div>
            <div class="tiny faint" style="max-width:330px;line-height:1.75">角色选择保存在浏览器 localStorage，并随每个请求发送请求头 <code>X-Role</code>（审批人另带 <code>X-Approver-Identity</code>）。默认角色由 <code>DEFAULT_ROLE</code> 环境变量决定（未设置时为管理员）。</div>
          </div>
        </div>
      </div>

      <div class="section-head"><h2>11 类用户角色（§5.1）</h2><span>点击顶部角色切换器即可切换当前身份，无需登录</span></div>
      <div class="role-grid">${roleCards}</div>

      <div class="section-head"><h2>角色权限矩阵（§12.2）</h2><span>read 能力对所有角色开放；越权动作由后端 403 拒绝</span></div>
      <div class="card"><div class="card-body"><div class="table-wrap"><table class="tbl"><thead><tr><th>角色</th><th>所属模块</th><th>权限能力</th></tr></thead><tbody>${matrixRows}</tbody></table></div>
        <div style="margin-top:10px">${actionDetails}</div>
      </div></div>

      <div class="section-head"><h2>用户关系说明（§5.2）</h2><span>用户 → 系统 → 数据 → 输出结果</span></div>
      <div class="card"><div class="card-body">${flows}</div></div>

      <div class="section-head"><h2>平台治理面板</h2><span>管理员配置（仅管理员可写；API Key 只读）· 维护面板（维护人员 / 管理员）</span></div>
      <div class="grid g2">
        <div class="card"><div class="card-head"><div><div class="card-title">${icon('settings', 17)}管理员配置</div><div class="card-sub">利润目标、模型、默认站点/时间范围、缓存与爬虫参数；保存后热更新并写入 data/runtime_config.json</div></div>${badge('管理员', 'b-brand')}</div><div class="card-body">${adminPanel}</div></div>
        <div class="card"><div class="card-head"><div><div class="card-title">${icon('layers', 17)}维护人员面板</div><div class="card-sub">监控运行、清理缓存、查看工具清单、切换默认策略版本、维护爬虫/模型/规则配置</div></div>${badge('维护人员 / 管理员', 'b-info')}</div><div class="card-body">${maintPanel}</div></div>
      </div>`;

    view.onclick = async (e) => {
      const saveAdmin = e.target.closest('[data-save-admin]');
      if (saveAdmin) {
        saveAdmin.disabled = true;
        try { const r = await api.post('/api/admin/config', { settings: collect(view, 'data-cfg-key') }); toast(r.message || '管理员配置已保存', 'success'); await Pages.roles(); }
        catch (err) { toast(err.message || '保存失败', 'error'); saveAdmin.disabled = false; }
        return;
      }
      const maintBtn = e.target.closest('[data-maint]');
      if (maintBtn) {
        const action = maintBtn.dataset.maint; const out = $('#maint-out'); if (out) out.innerHTML = '<span class="spinner sm"></span> 执行中…';
        try {
          const r = await api.post('/api/maintenance/actions', { action });
          if (action === 'list_tools') { if (out) out.innerHTML = `<pre class="json-box">${esc(JSON.stringify(r.agents || [], null, 2))}</pre>`; return; }
          toast(r.message || '维护操作完成', 'success');
          await Pages.roles();
          const o2 = $('#maint-out'); if (o2) o2.innerHTML = `<div class="notice info">${icon('check', 15)}<div>${esc(r.message || '完成')} ${esc(JSON.stringify(r.removed || {}))}</div></div>`;
        } catch (err) { if (out) out.innerHTML = `<div class="notice danger">${icon('alert', 15)}<div>${esc(err.message || '维护操作失败')}</div></div>`; toast(err.message || '维护操作失败', 'error'); }
        return;
      }
      if (e.target.closest('[data-maint-set-policy]')) {
        const v = ($('#maint-policy') || {}).value;
        try { const r = await api.post('/api/maintenance/actions', { action: 'set_policy_version', version: v }); toast(r.message || '默认策略版本已更新', 'success'); await Pages.roles(); }
        catch (err) { toast(err.message || '切换失败', 'error'); }
        return;
      }
      if (e.target.closest('[data-save-maint]')) {
        const btn = e.target.closest('[data-save-maint]'); btn.disabled = true;
        try { const r = await api.post('/api/maintenance/actions', { action: 'set_config', settings: collect(view, 'data-mcfg-key') }); toast(r.message || '维护配置已保存', 'success'); await Pages.roles(); }
        catch (err) { toast(err.message || '保存失败', 'error'); btn.disabled = false; }
      }
    };
  }
})();
