/* 二级页面：选品分析（九步调研 · 真实数据）/ 财务对账（真实 ERP 应收应付/发票/汇率） */
(function () {
  'use strict';
  const { State, api, callAgent, $, $$, esc, num, yuan, wan, pct, icon, badge, toast, openModal, closeModal, loadingHTML, errorHTML, token, alive, notice, kpiCard, pageHead, listPager, nowHM } = window.Core;
  const Pages = window.Pages;

  // =====================================================================
  // 4. 选品分析 · 九步调研
  // =====================================================================
  const STATUS_META = {
    ok: { label: '完成', cls: 'b-success', ic: 'check' }, degraded: { label: '降级', cls: 'b-warning', ic: 'alert' },
    missing: { label: '数据缺失', cls: 'b-neutral', ic: 'info' }, failed: { label: '失败', cls: 'b-danger', ic: 'x' },
    skipped: { label: '已跳过', cls: 'b-neutral', ic: 'clock' },
  };
  const CONF_LABEL = { High: '高', Medium: '中', Low: '低' };
  const CONF_CLS = { High: 'b-success', Medium: 'b-info', Low: 'b-warning' };
  const GROUP_LABEL = { urgent: '紧急', watch: '关注', healthy: '充足', other: '未分级' };
  const LIVE_STEP = {
    pending: ['待执行', 'b-neutral'], running: ['运行中', 'b-info'], completed: ['完成', 'b-success'],
    failed: ['失败', 'b-danger'], skipped: ['跳过', 'b-neutral'],
  };

  function selNewSession() {
    const st = State.selection;
    st.sid = 'sel-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    st.messages = []; st.result = null; st.parsed = null; st.loading = false; st.expanded = {}; st.progress = null; st._progressSig = null;
    renderSelChat(); renderSelMeta(); renderSelSuggest(); renderSelInputState();
    const ta = $('#sel-input'); if (ta) ta.focus();
  }

  Pages.selection = async function renderSelection() {
    const view = $('#view'); const tk = token(); const st = State.selection;
    if (!st.sid) st.sid = 'sel-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    if (!st.options) {
      view.innerHTML = loadingHTML('正在准备选品问答窗口…');
      try {
        const o = await callAgent('selection', 'options', {});
        st.options = o.data;
      } catch (e) { if (alive(tk)) view.innerHTML = errorHTML(e.message); return; }
      try { const h = await callAgent('selection', 'history', {}); st.history = h.data.runs || []; } catch (e) { st.history = []; }
    }
    if (!alive(tk)) return;
    const opts = st.options || {};
    view.innerHTML = `
      ${pageHead('选品调研 Agent', '输入品类关键词或自然语言问题，自动解析站点、SKU、售价、成本等参数，按九步流程完成选品调研并生成报告；支持追问补全、参数微调重跑与历史报告查看。', `
        <span class="badge b-neutral">${icon('database', 12)}真实业务数据</span>
        <button class="btn btn-ghost btn-sm" id="sel-history">${icon('file', 14)}调研记录 ${st.history.length ? '(' + st.history.length + ')' : ''}</button>
        <button class="btn btn-ghost btn-sm" id="sel-new">${icon('plus', 14)}新对话</button>`)}
      <div class="sel-workbench">
        <div class="card chat-card sel-chat-card">
          <div class="chat-head">
            <div class="chat-avatar sel-avatar">${icon('compass', 21)}</div>
            <div><div class="chat-title">选品调研问答 <span class="badge b-accent">九步流程</span><span class="badge b-neutral">参数自动解析</span></div>
              <div class="chat-status" id="sel-status">在线 · 输入问题开始选品调研</div></div>
            <div class="chat-head-actions"><span class="tiny faint" id="sel-engine"></span></div>
          </div>
          <div class="chat-scroll" id="sel-chat-scroll"></div>
          <div class="chat-foot sel-chat-foot" id="sel-chat-foot">
            <div class="chat-suggest" id="sel-suggest"></div>
            <div class="chat-input">
              <textarea id="sel-input" rows="1" placeholder="例如：帮我调研针织半身裙在美国站的机会，SKU SKT-BK-M，售价 36.99 美元，起订量 50，试销 100 件" maxlength="800"></textarea>
              <button class="chat-send" id="sel-send" title="发送（Enter）" aria-label="发送">${icon('send', 17)}</button>
            </div>
            <div class="chat-hint"><span>Enter 发送 · Shift + Enter 换行</span><span>自动解析关键词/站点/SKU/售价/成本/MOQ/试销；缺信息先追问，不编造外部数据</span></div>
          </div>
        </div>
        <div class="cs-side sel-side">
          <div class="card">
            <div class="card-head"><div><div class="card-title">${icon('spark', 16)}示例提问</div><div class="card-sub">点击即发送，基于真实商品与报价</div></div></div>
            <div class="card-body"><div class="side-scroll" id="sel-samples"></div></div>
          </div>
          <div class="card">
            <div class="card-head"><div><div class="card-title">${icon('layers', 16)}本轮解析与结论</div><div class="card-sub">识别参数、报告得分、置信度与口径提示</div></div></div>
            <div class="card-body" id="sel-meta"></div>
          </div>
        </div>
      </div>
      `;
    const ta = $('#sel-input');
    const sendNow = () => { const v = ta.value.trim(); if (!v || st.loading) return; ta.value = ''; autoGrow(); selSend(v); };
    $('#sel-send').addEventListener('click', sendNow);
    ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendNow(); } });
    ta.addEventListener('input', autoGrow);
    $('#sel-new').addEventListener('click', selNewSession);
    $('#sel-history').addEventListener('click', openHistory);
    view.onclick = (e) => {
      const q = e.target.closest('[data-sel-send]'); if (q && !st.loading) { selSend(q.dataset.selSend); return; }
      const stg = e.target.closest('button[data-stage]');
      if (stg) {
        const key = (stg.dataset.run || 'current') + ':' + stg.dataset.stage;
        st.expanded = st.expanded || {}; st.expanded[key] = !st.expanded[key];
        const sc = $('#sel-chat-scroll'); const top = sc ? sc.scrollTop : 0;
        renderSelChat(); if (sc) sc.scrollTop = top;
        return;
      }
      if (e.target.closest('[data-load-run]')) { loadRun(e.target.closest('[data-load-run]').dataset.loadRun); return; }
      if (e.target.closest('[data-md-download]')) { downloadMdReport(e.target.closest('[data-md-download]').dataset.mdDownload); return; }
    };
    function autoGrow() { ta.style.height = 'auto'; ta.style.height = Math.min(120, Math.max(24, ta.scrollHeight)) + 'px'; }
    renderSelChat(); renderSelMeta(); renderSelSuggest(); renderSelSamples(); renderSelInputState();
    setTimeout(() => { if ($('#sel-input')) $('#sel-input').focus(); }, 60);
  }

  async function downloadMdReport(runId) {
    try {
      const res = await api.get('/api/research/markdown?run_id=' + encodeURIComponent(runId || ''));
      const md = res.markdown || '';
      const filename = res.filename || (runId || 'research') + '.md';
      const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = filename;
      document.body.appendChild(a); a.click();
      document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      toast('已下载 Markdown 报告：' + filename, 'success');
    } catch (e) { toast(e.message || '下载报告失败', 'error'); }
  }

  function selWelcome(opts) {
    return `<div class="chat-welcome"><div class="welcome-badge sel-avatar">${icon('compass', 27)}</div>
      <h3>您好，我是选品调研助手</h3>
      <p>用一句话告诉我您想调研什么，我会自动识别关键词、站点、SKU、售价、成本、重量、MOQ、试销与头程，然后进入九步调研流程并展示完整报告。信息不全时我会先追问，外部数据不可用时如实降级。</p>
      <div class="welcome-grid">${(opts.examples || []).map((x) => `<button class="welcome-card" data-sel-send="${esc(x.question)}"><b>${icon('compass', 11)}${esc(x.label.split('（')[0])}</b><span>${esc(x.question)}</span></button>`).join('')}</div>
      <div class="tiny faint" style="margin-top:14px">流程规则：趋势下行 → 第 2 步后提前终止；净利率低于 ${Math.round((opts.target_margin || 0.25) * 100)}% → 第 7 步后提前终止；缺失维度不计入并重新归一化权重。</div>
    </div>`;
  }

  function selMessageHTML(m, idx) {
    if (m.role === 'user') return `<div class="msg user" id="sel-msg-${idx}"><div class="avatar">${icon('user', 15)}</div><div class="msg-body"><div class="msg-meta"><span>${esc(m.time || '')}</span></div><div class="bubble">${esc(m.content)}</div></div></div>`;
    if (m.error) return `<div class="msg assistant" id="sel-msg-${idx}"><div class="avatar">${icon('compass', 16)}</div><div class="msg-body"><div class="bubble">${esc(m.content)}</div></div></div>`;
    const r = m.result; const meta = m.meta || {};
    const tags = [
      badge(r ? (r.status === 'completed' ? '九步完成' : '提前终止') : (m.parsed_params && m.parsed_params.keyword ? '参数已解析' : '追问确认'),
        r ? (r.status === 'completed' ? 'b-success' : 'b-danger') : 'b-info', r ? 'check' : 'info'),
      r && r.data_confidence ? badge('置信度 ' + esc(r.data_confidence), r.data_confidence === '高' ? 'b-success' : r.data_confidence === '低' ? 'b-warning' : 'b-info') : '',
      r && r.score ? badge(`${r.score.total} 分 · ${r.score.grade} 级`, r.score.grade === 'A' ? 'b-success' : r.score.grade === 'B' ? 'b-info' : 'b-warning') : '',
      meta.engine ? `<span class="badge outline">九步调研引擎</span>` : '',
    ].join('');
    const notes = (m.warnings || []).length ? `<div class="evidence"><div class="evidence-item">${icon('alert', 11)}<span>${esc(m.warnings.join('；'))}</span></div></div>` : '';
    return `<div class="msg assistant" id="sel-msg-${idx}"><div class="avatar">${icon('compass', 16)}</div><div class="msg-body">
      <div class="msg-meta"><span>选品调研助手</span><span>·</span><span>${esc(m.time || '')}</span></div>
      <div class="bubble">${esc(m.content)}</div><div class="msg-tags">${tags}</div>${notes}
      ${r && r.stages ? reportHTML(r, r.run_id || ('r' + idx)) : ''}
    </div></div>`;
  }

  function selLiveStepsHTML(steps) {
    return (steps || []).map((s, i) => {
      const sm = LIVE_STEP[s.status] || LIVE_STEP.pending;
      return `<div class="stage-step live-${esc(s.status || 'pending')}" data-live-step="${esc(s.key || i)}"><span class="stage-step-no">${i + 1}</span><span class="grow">${esc(s.name)}</span>${badge(sm[0], sm[1], s.status === 'running' ? 'refresh' : s.status === 'completed' ? 'check' : s.status === 'failed' ? 'x' : null)}</div>`;
    }).join('');
  }

  function selProgressSig(prog) {
    const steps = (prog && prog.steps) || [];
    return steps.map((s) => `${s.key}:${s.status}`).join('|') + '|' + (prog && prog.current || '');
  }

  function updateSelLiveProgress(prog) {
    const st = State.selection;
    const steps = (prog.steps && prog.steps.length) ? prog.steps : ((st.options && st.options.steps) || []).map((s, i) => ({ key: s.key, name: s.name, status: 'pending', index: i + 1 }));
    const cur = document.getElementById('sel-live-current');
    const box = document.getElementById('sel-live-steps');
    const currentStep = steps.find((s) => s.status === 'running');
    if (cur) cur.textContent = currentStep ? `正在执行第 ${currentStep.index || ''} 步：${currentStep.name}…` : '正在执行九步选品调研，阶段状态实时更新…';
    if (box) box.innerHTML = selLiveStepsHTML(steps);
  }

  function renderSelChat() {
    const sc = $('#sel-chat-scroll'); if (!sc) return;
    const st = State.selection; const opts = st.options || {};
    const prog = st.progress || {};
    const liveSteps = (prog.steps && prog.steps.length) ? prog.steps : (opts.steps || []).map((s, i) => ({ key: s.key, name: s.name, status: 'pending', index: i + 1 }));
    const currentStep = liveSteps.find((s) => s.status === 'running');
    st._progressSig = selProgressSig({ steps: liveSteps, current: prog.current });
    const loading = st.loading ? `<div class="msg assistant" id="sel-loading"><div class="avatar">${icon('compass', 16)}</div><div class="msg-body">
      <div class="msg-meta"><span>选品调研助手</span><span>·</span><span>执行中</span></div>
      <div class="bubble"><div class="flex" style="gap:8px;align-items:center"><span class="spinner sm"></span><span id="sel-live-current">${currentStep ? `正在执行第 ${currentStep.index || ''} 步：${esc(currentStep.name)}…` : '正在执行九步选品调研，阶段状态实时更新…'}</span></div></div>
      <div class="card mt-8" style="max-width:680px"><div class="card-body" style="padding:10px 12px">
        <div class="tiny muted" style="line-height:1.7">各阶段执行状态实时更新（运行中 / 完成 / 失败 / 跳过）。</div>
        <div class="stage-steps live-steps" id="sel-live-steps">${selLiveStepsHTML(liveSteps)}</div>
      </div></div></div></div>` : '';
    sc.innerHTML = (st.messages || []).length ? st.messages.map(selMessageHTML).join('') + loading : selWelcome(opts) + loading;
    sc.scrollTop = sc.scrollHeight;
  }

  function renderSelSamples() {
    const el = $('#sel-samples'); if (!el) return;
    const opts = State.selection.options || {};
    // 右侧栏保持精简：2 条直接调研 + 2 条追问示例（完整问题放 title，点击仍发送完整示例）
    const main = (opts.examples || []).slice(0, 2).map((x, i) => `<button class="sample-q" data-sel-send="${esc(x.question)}" title="${esc(x.question)}"><b>${i + 1}. ${esc(x.label.split('（')[0])}</b><span class="sq-q">${esc(x.question)}</span></button>`).join('');
    const follow = (opts.followup_examples || []).slice(2, 4).map((x) => `<button class="sample-q sample-follow" data-sel-send="${esc(x)}" title="${esc(x)}">${esc(x)}</button>`).join('');
    el.innerHTML = `<div class="sample-cat" style="margin-top:0">${icon('spark', 12)} 直接发起调研</div>${main}
      <div class="sample-cat" style="margin-top:8px">${icon('chevronRight', 12)} 追问示例（需先完成一次调研）</div><div class="sel-follow-grid">${follow}</div>`;
  }

  function renderSelSuggest() {
    const el = $('#sel-suggest'); if (!el) return;
    const st = State.selection; const opts = st.options || {};
    const pool = st.result ? (opts.followup_examples || []).slice(0, 3) : (opts.examples || []).map((x) => x.question).slice(0, 3);
    el.innerHTML = pool.map((q) => `<button class="suggest-chip" data-sel-send="${esc(q)}" title="${esc(q)}">${esc(q.length > 26 ? q.slice(0, 26) + '…' : q)}</button>`).join('');
  }

  function renderSelMeta() {
    const el = $('#sel-meta'); if (!el) return;
    const st = State.selection; const r = st.result; const p = st.parsed || (st.messages || []).slice().reverse().find((m) => m.parsed_params)?.parsed_params;
    if (!r && !p) {
      el.innerHTML = `<div class="empty" style="padding:16px 6px">${icon('compass', 24)}<div style="margin-top:8px">输入问题后，这里会显示自动识别的参数、调研结论、置信度与口径提示。</div></div>`;
      return;
    }
    const sc = r && r.score ? r.score : null;
    const params = (st.messages || []).slice().reverse().find((m) => m.parsed_params)?.parsed_params || p || {};
    const a = (r && r.assumptions) || {};
    const priceSrc = a.price_source || (params.price_usd && !a.price_usd ? '用户输入' : '旧版未记录');
    const costSrc = a.cost_source || (params.cost_cny && !a.cost_cny ? '用户输入' : '—');
    const boxes = [
      ['关键词', params.keyword || (r && r.keyword) || '—'], ['目标站点', params.marketplace || (r && r.marketplace) || '—'],
      ['ERP SKU', params.sku || (r && r.erp_sku) || '未指定', `商品：${a.product_name || '—'}；SKU 来源：${a.sku_source || '—'}`],
      ['售价 / 成本', `$${params.price_usd || a.price_usd || '—'} / ¥${params.cost_cny || a.cost_cny || '—'}`, `售价：${priceSrc}；成本：${costSrc}`],
      ['MOQ / 试销', `${params.moq || (a.moq == null ? '报价' : a.moq)} / ${params.trial_qty || a.trial_qty || 100} 件`], ['重量 / 头程', `${params.weight_kg || a.weight_kg || '—'}kg / ¥${params.extra_freight_cny || a.extra_freight_cny || 0}`],
    ].map(([k, v, tip]) => `<div class="meta-box"${tip ? ` title="${esc(tip)}"` : ''}><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div></div>`).join('');
    el.innerHTML = `<div class="meta-grid">${boxes}</div>
      ${r && sc ? `<div class="meta-grid" style="margin-top:6px">
        <div class="meta-box"><div class="k">综合得分 / 等级</div><div class="v">${sc.total} 分 · ${sc.grade} 级</div></div>
        <div class="meta-box"><div class="k">数据置信度</div><div class="v">${esc(r.data_confidence || '—')}</div></div>
      </div><div class="sample-cat" style="margin-top:8px">${icon('check', 12)} 结论</div>
      <div class="tiny muted" style="line-height:1.55">${esc(sc.recommendation || '')}${r.abort_reason ? '<br>提前终止：' + esc(r.abort_reason) : ''}</div>
      <div class="sample-cat" style="margin-top:6px">${icon('file', 12)} 报告编号</div><div class="tiny faint">${esc(r.run_id || '—')}</div>` : ''}
      ${(State.selection.options && State.selection.options.notes || []).length ? `<div class="sample-cat" style="margin-top:8px">${icon('info', 12)} 口径说明</div><div class="tiny faint" style="line-height:1.55">${(State.selection.options.notes || []).slice(0, 2).map(esc).join('<br>')}</div>` : ''}`;
  }

  function renderSelInputState() {
    const btn = $('#sel-send'); if (btn) btn.disabled = State.selection.loading;
    const st = $('#sel-status'); if (st) st.textContent = State.selection.loading ? '正在执行九步选品调研…' : '在线 · 输入问题开始选品调研';
    const eng = $('#sel-engine'); if (eng) eng.textContent = State.selection.result ? '最近报告 ' + (State.selection.result.run_id || '').slice(-8) : '';
  }

  async function selSend(text) {
    const st = State.selection; text = (text || '').trim();
    if (!text || st.loading) return;
    st.messages.push({ role: 'user', content: text, time: nowHM() });
    st.loading = true;
    const pid = 'PR' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    st.progress = { progress_id: pid, status: 'running', steps: (st.options && st.options.steps || []).map((x) => ({ ...x, status: 'pending' })) };
    let pollStopped = false;
    let pollTimer = null;
    const pollProgress = async () => {
      if (pollStopped || !st.loading) return;
      try {
        const p = await callAgent('selection', 'progress', { progress_id: pid });
        if (!pollStopped && st.progress && st.progress.progress_id === pid && p.data) {
          const nextSig = selProgressSig(p.data);
          const changed = nextSig !== st._progressSig;
          st.progress = p.data;
          if (changed) {
            st._progressSig = nextSig;
            updateSelLiveProgress(p.data);
          }
        }
      } catch (e) { /* 忽略单次轮询失败 */ }
      if (!pollStopped) pollTimer = setTimeout(pollProgress, 350);
    };
    pollTimer = setTimeout(pollProgress, 120);
    renderSelChat(); renderSelInputState();
    try {
      const res = await callAgent('selection', 'ask', { message: text, progress_id: pid }, st.sid);
      const d = res.data || {};
      st.messages.push({ role: 'assistant', content: d.reply || res.summary || '', time: nowHM(),
        result: d.stages ? d : null, parsed_params: d.parsed_params, meta: res.meta,
        warnings: res.warnings, evidence: res.evidence, error: false });
      if (d.stages) { st.result = d; st.expanded = {}; }
      if (d.parsed_params) st.parsed = d.parsed_params;
      if (d.stages) {
        try { const h = await callAgent('selection', 'history', {}); st.history = h.data.runs || []; } catch (e) { /* ignore */ }
        const histBtn = $('#sel-history'); if (histBtn) histBtn.innerHTML = `${icon('file', 14)}调研记录 (${st.history.length})`;
        toast(`调研完成：${d.keyword} · ${d.score.total} 分 ${d.score.grade} 级`, d.status === 'completed' ? 'success' : '');
      }
    } catch (e) {
      st.messages.push({ role: 'assistant', content: '调研请求失败：' + (e.message || '未知错误'), time: nowHM(), error: true });
      toast(e.message || '调研失败', 'error');
    }
    pollStopped = true; if (pollTimer) clearTimeout(pollTimer); st.progress = null;
    st.loading = false; renderSelChat(); renderSelMeta(); renderSelSuggest(); renderSelInputState();
    const target = document.getElementById('sel-msg-' + (st.messages.length - 1));
    if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    const ta = $('#sel-input'); if (ta) ta.focus();
  }

  async function loadRun(runId) {
    const st = State.selection;
    try {
      const r = await callAgent('selection', 'get_run', { run_id: runId });
      const d = r.data;
      st.result = d; st.expanded = {}; closeModal();
      st.messages.push({ role: 'user', content: '查看历史调研：' + d.keyword + '（' + runId + '）', time: nowHM() });
      st.messages.push({ role: 'assistant', content: `已载入历史调研报告 ${runId}：${d.keyword} · ${d.score.total} 分 ${d.score.grade} 级。如需继续追问该报告或调整参数，请重新说明关键词。`,
        time: nowHM(), result: d, parsed_params: d.assumptions || {}, meta: r.meta, error: false });
      renderSelChat(); renderSelMeta(); renderSelSuggest(); renderSelInputState();
      const target = document.getElementById('sel-msg-' + (st.messages.length - 1));
      if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (e) { toast(e.message || '读取调研记录失败', 'error'); }
  }

  function openHistory() {
    const st = State.selection; const runs = st.history || [];
    openModal('选品调研记录', runs.length ? `<div class="table-wrap"><table class="tbl"><thead><tr><th>时间</th><th>关键词</th><th>站点</th><th>ERP SKU</th><th>状态</th><th class="num">得分</th><th>等级</th><th></th></tr></thead><tbody>
        ${runs.map((r) => `<tr><td class="nowrap tiny">${esc((r.created_at || '').slice(5, 16))}</td><td class="strong">${esc(r.keyword)}</td><td>${esc(r.marketplace)}</td><td>${esc(r.sku || '—')}</td>
          <td>${badge(r.status === 'completed' ? '完成' : '提前终止', r.status === 'completed' ? 'b-success' : 'b-danger')}</td><td class="num strong">${r.total_score == null ? '—' : r.total_score}</td><td>${esc(r.grade || '—')}</td>
          <td><button class="btn btn-soft btn-sm" data-load-run="${esc(r.run_id)}">查看报告</button></td></tr>`).join('')}
      </tbody></table></div>` : `<div class="empty">暂无调研记录</div>`);
    $('#modal-root').addEventListener('click', function handler(e) { const b = e.target.closest('[data-load-run]'); if (b) { $('#modal-root').removeEventListener('click', handler); loadRun(b.dataset.loadRun); } }, true);
  }

  function hlBoxes(stage) {
    return `<div class="hl-grid">${(stage.highlights || []).map((h) => `<div class="hl-box"><div class="k">${esc(h.label)}</div><div class="v">${esc(h.value)}</div>${h.sub ? `<div class="s">${esc(h.sub)}</div>` : ''}</div>`).join('')}</div>`;
  }

  function tableHTML(headers, rows, emptyText) {
    if (!rows || !rows.length) return `<div class="empty" style="padding:16px">${esc(emptyText || '暂无数据')}</div>`;
    return `<div class="table-wrap"><table class="tbl"><thead><tr>${headers.map((h) => `<th>${h}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`;
  }

  function stageDetailHTML(s) {
    const d = s.data || {};
    if (s.key === 'market') {
      if (!(d.sample || []).length) return `<div class="tiny muted">无样本数据。${d.amazon_error ? 'Amazon 错误：' + esc(d.amazon_error) : ''}</div>`;
      const rows = d.sample.slice(0, 15).map((x, i) => `<tr><td class="num">${i + 1}</td><td style="max-width:360px"><div class="tiny" style="line-height:1.55">${esc(x.title)}</div></td>
        <td class="num">${x.price == null ? '—' : esc(({ CNY: '¥', USD: '$', GBP: '£', EUR: '€', JPY: '¥' }[x.currency] || '') + Number(x.price).toFixed(2))}</td><td class="num">${x.rating == null ? '—' : x.rating}</td><td class="num">${x.reviews == null ? '—' : num(x.reviews)}</td><td>${esc(x.brand || '—')}</td><td>${badge(x.source === 'amazon' ? 'Amazon' : 'ERP', x.source === 'amazon' ? 'b-info' : 'b-neutral')}</td></tr>`);
      return `<div class="tiny faint" style="margin-bottom:6px">样本来源：${esc(s.source)}${d.amazon_error ? '（Amazon 失败原因：' + esc(String(d.amazon_error).slice(0, 100)) + '）' : ''}</div>${tableHTML(['#', '商品标题', '价格', '评分', '评论数', '品牌', '来源'], rows, '暂无样本')}
        ${d.sample.length > 15 ? `<div class="tiny faint" style="margin-top:6px">仅展示前 15 条，共 ${d.sample.length} 条样本</div>` : ''}
`;
    }
    if (s.key === 'trend') {
      if (d.fallback || !(d.series || []).length) return `<div class="tiny muted" style="line-height:1.8">Google Trends 数据不可用：${esc(String(d.error || '未返回数据').slice(0, 140))}<br>业务规则：降级为方向「稳定」+ 置信度 Low，趋势得分按中性 55 分计；<b>不应理解为已证实需求稳定</b>。可稍后点击右上角同步按钮重试。</div>`;
      const chart = Charts.lineChart({ labels: d.series.map((p) => String(p.date).slice(2, 7)), series: [{ name: 'Google Trends 月度相对热度', color: '#0f9f6e', values: d.series.map((p) => p.value), area: true }], height: 200, yFormat: (v) => Math.round(v) });
      return `${chart}<div class="tiny muted" style="margin-top:8px;line-height:1.8">前期均值 ${esc(d.evidence && d.evidence.earlier_avg)} → 近期均值 ${esc(d.evidence && d.evidence.recent_avg)}；时间范围 ${esc(d.timeframe || '12m')}；趋势为相对热度（非搜索量/销售额）。</div>`;
    }
    if (s.key === 'category') {
      const rows = (d.nodes || []).map((n) => `<tr><td style="padding-left:${8 + (n.level - 1) * 16}px"><span class="strong">${n.level > 1 ? '└ ' : ''}${esc(n.name)}</span><div class="cell-sub">${esc(n.path)}</div></td><td class="num">L${n.level}</td><td class="num">${num(n.product_count)}</td><td class="num">${n.avg_price == null ? '—' : yuan(n.avg_price)}</td><td class="num">${n.price_min == null ? '—' : yuan(n.price_min) + ' ~ ' + yuan(n.price_max)}</td></tr>`);
      const plats = d.platforms || {};
      const platOrders = ['1688', 'alibaba'].filter((k) => plats[k]);
      const platRows = platOrders.map((k) => {
        const p = plats[k]; const pr = p.price || {};
        const priceTxt = pr.min_cny == null ? '—' : '¥' + Number(pr.min_cny).toFixed(2) + ' ~ ¥' + Number(pr.max_cny).toFixed(2);
        return `<tr><td><span class="strong">${esc(p.label || k)}</span></td><td>${p.ok ? badge('已获取', 'b-info') : badge(esc(p.status || '未获取'), 'b-neutral')}</td><td>${esc(p.term || '—')}</td><td class="num">${num(p.item_count || 0)}</td><td class="num">${priceTxt}</td><td class="num">${num((p.nodes || []).length)}</td><td class="tiny">${esc(String(p.error || '—').slice(0, 80))}</td></tr>`;
      });
      const platNodes = [];
      platOrders.forEach((k) => {
        const p = plats[k];
        (p.nodes || []).forEach((n) => {
          const ex = (n.examples || []).map((x) => `<div class="tiny"><a href="${esc(x.url || '#')}" target="_blank" rel="noreferrer">${esc(x.title || '—')}</a> <span class="faint">${esc(x.price_text || '')}</span></div>`).join('') || '—';
          platNodes.push(`<tr><td>${esc(p.label || k)}</td><td class="strong">${esc(n.name)}</td><td class="num">${num(n.item_count)}</td><td class="num">${n.price && n.price.min_cny != null ? yuan(n.price.min_cny) + ' ~ ' + yuan(n.price.max_cny) : '—'}</td><td>${ex}</td></tr>`);
        });
      });
      const platBlock = platOrders.length ? `<div style="margin-top:12px"><div class="sample-cat">1688 / Alibaba.com 供应侧类目线索</div>
        ${tableHTML(['平台', '状态', '搜索词', '商品数', '价格区间（折合人民币）', '细分方向数', '说明'], platRows, '暂无平台类目线索')}
        ${platNodes.length ? `<div style="margin-top:8px">${tableHTML(['平台', '细分方向（标题分词启发式）', '商品数', '价格区间', '商品示例'], platNodes)}</div>` : ''}
        <div class="tiny faint" style="margin-top:6px">${esc(d.platform_note || '平台节点由公开搜索页商品标题分词聚合（启发式），非平台官方类目路径，仅作供应侧细分方向参考。')}</div></div>` : '';
      return `${tableHTML(['类目节点（路径）', '层级', '商品数', '均价', '价格区间'], rows, '暂无类目节点')}
        <div class="tiny faint" style="margin-top:8px">聚焦类目：${esc(d.focus_category || '—')}；同类目库存 ${d.inventory_total == null ? '—' : num(d.inventory_total) + ' 件'}；BSR 基准：ERP 未提供（不做估算）。</div>${platBlock}`;
    }
    if (s.key === 'competitor') {
      const rows = (d.competitors || []).map((c) => `<tr><td style="max-width:340px"><div class="tiny" style="line-height:1.55">${esc(c.title)}</div><div class="cell-sub">${esc(c.id || '')}</div></td><td class="num">${c.price == null ? '—' : esc(({ CNY: '¥', USD: '$' }[c.currency] || '') + Number(c.price).toFixed(2))}</td><td class="num">${c.rating == null ? '—' : c.rating}</td><td class="num">${c.reviews == null ? '—' : num(c.reviews)}</td><td>${esc(c.brand || '—')}</td><td class="num">${c.page_completeness == null ? '—' : c.page_completeness + '%'}</td></tr>`);
      const priced = (d.competitors || []).filter((c) => c.price != null && isFinite(Number(c.price))).sort((a, b) => Number(b.price) - Number(a.price)).slice(0, 8);
      const maxP = priced.length ? Math.max(...priced.map((c) => Number(c.price))) : 1;
      const priceChart = priced.length ? `<div class="sample-cat" style="margin-top:10px">竞品价格分布（前 ${priced.length} 个）</div>${priced.map((c) => `<div class="bar-row" style="margin-top:4px"><span class="tiny" style="width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(c.title || '')}">${esc(c.title || c.id || '—')}</span><div class="bar"><i style="width:${Math.max(3, Number(c.price) / maxP * 100)}%"></i></div><span class="val">${esc(({ CNY: '¥', USD: '$' }[c.currency] || '') + Number(c.price).toFixed(2))}</span></div>`).join('')}` : '';
      return `${tableHTML(['商品', '价格', '评分', '评论数', '品牌', '页面完整度'], rows, '暂无竞品样本')}
        ${priceChart}
        <div class="tiny faint" style="margin-top:8px">价格统计覆盖 ${d.price ? d.price.count : 0} 个商品；页面完整度基于搜索结果中可获取的商品信息评估。</div>`;
    }
    if (s.key === 'review') {
      const o = d.rating_overview || {};
      const reviews = d.reviews || [];
      const sentiment = d.sentiment || {};
      const shares = sentiment.percentages || {};
      const themeRows = (d.pain_points || []).map((x) => `<tr><td class="strong">${esc(x.topic)}</td><td class="num">${num(x.count)}</td><td>${esc(((d.improvements || []).find((item) => item.pain_point === x.topic) || {}).suggestion || '结合原始评论复核')}</td></tr>`);
      const selling = (d.selling_points || []).map((x) => `${esc(x.topic)} ${num(x.count)} 条`).join(' · ');
      const reviewRows = reviews.map((r) => `<tr><td>${esc(r.asin)}</td><td>${r.rating == null ? '—' : r.rating + ' / 5'}</td><td>${esc(r.title || '—')}</td><td style="min-width:280px;white-space:normal">${esc(r.body)}</td><td>${esc(r.date || '—')}</td></tr>`);
      return `<div class="tiny muted" style="line-height:1.85">本次评论正文采集 <b>${num(d.reviews_collected || 0)} 条</b>。搜索卡片均分 ${o.avg_rating == null ? '—' : o.avg_rating}（${num(o.rated_count || 0)} 个商品），卡片评论数合计 ${o.reviews_total == null ? '—' : num(o.reviews_total)}，此数不代表正文采集量。</div>
        ${reviews.length ? `<div class="stat-strip fin-profit-summary" style="margin-top:10px">
          <div class="stat"><div class="k">采集评论均分</div><div class="v">${o.collected_rating_average == null ? '—' : num(o.collected_rating_average, 2)}</div></div>
          <div class="stat"><div class="k">星级情感分布</div><div class="v">${shares.positive == null ? '—' : num(shares.positive, 1) + '%'} 正面</div><div class="s">${shares.neutral == null ? '—' : num(shares.neutral, 1) + '%'} 中性 · ${shares.negative == null ? '—' : num(shares.negative, 1) + '%'} 负面</div></div>
        </div>
        ${shares.positive != null ? `<div style="display:flex;align-items:center;gap:14px;margin-top:10px;flex-wrap:wrap"><div style="width:132px;flex-shrink:0">${Charts.donut([{ label: '正面', value: Number(shares.positive || 0), color: '#0f9f6e' }, { label: '中性', value: Number(shares.neutral || 0), color: '#f59e0b' }, { label: '负面', value: Number(shares.negative || 0), color: '#e0403b' }], { size: 132, thickness: 18, centerValue: (shares.positive || 0) + '%', centerLabel: '正面' })}</div><div class="legend-list grow"><div class="legend-row"><i style="background:#0f9f6e"></i><span class="nm">正面</span><b>${num(shares.positive, 1)}%</b></div><div class="legend-row"><i style="background:#f59e0b"></i><span class="nm">中性</span><b>${num(shares.neutral, 1)}%</b></div><div class="legend-row"><i style="background:#e0403b"></i><span class="nm">负面</span><b>${num(shares.negative, 1)}%</b></div></div></div>` : ''}
        ${selling ? `<div class="tiny muted" style="margin-top:10px"><b>好评主题</b> · ${selling}</div>` : ''}
        ${themeRows.length ? `<div style="margin-top:10px"><div class="sample-cat">差评主题与建议</div>${tableHTML(['痛点主题', '命中评论', '可验证的改进方向'], themeRows)}</div>` : ''}
        <div style="margin-top:10px"><div class="sample-cat">采集评论样本</div>${tableHTML(['ASIN', '星级', '标题', '评论正文', '日期'], reviewRows)}</div>`
        : `<div class="notice warn" style="margin-top:10px">${icon('alert', 15)}<div>${esc(s.summary || s.error || 'Amazon 评论页未返回评论正文。')}</div></div>`}
        <div class="tiny faint" style="margin-top:8px">评论按最多 5 个竞品 ASIN、每个最多 10 条采样；主题来自词典匹配，需结合原文复核。${(s.notes || []).length ? ' ' + esc(s.notes[0]) : ''}</div>`;
    }
    if (s.key === 'keyword') {
      const rows = (d.keywords || []).map((k) => `<tr><td class="strong">${esc(k.keyword)}</td><td>${badge(k.type, k.type === '核心词' ? 'b-brand' : 'b-neutral')}</td><td class="num">${k.word_count}</td><td>${badge(k.competition, k.competition === '高' ? 'b-danger' : k.competition === '中' ? 'b-warning' : 'b-success')}</td><td class="num">$${Number(k.cpc_ref_usd).toFixed(2)}</td><td class="num">${k.frequency}</td><td class="tiny muted">${esc(k.source)}</td></tr>`);
      return `${tableHTML(['关键词', '类型', '词数', '竞争度（启发式）', 'CPC 参考', '样本频次', '来源'], rows, '暂无关键词')}
        <div class="tiny faint" style="margin-top:8px">${esc(d.note || '')}${d.suggestions_count ? ` 已获取 Amazon 搜索建议 ${d.suggestions_count} 条。` : ''}</div>`;
    }
    if (s.key === 'profit') {
      const pf = d.profit || {}; const inputs = d.inputs || {};
      const rows = (pf.lines || []).map((l) => `<tr><td>${esc(l.name)}</td><td class="num">${l.amount_usd == null ? '—' : '$' + Number(l.amount_usd).toFixed(2)}</td><td class="num">${l.amount_cny == null ? '—' : yuan(l.amount_cny, 2)}</td><td class="tiny muted">${esc(l.note || '')}</td></tr>`);
      return `${tableHTML(['成本/费用项', '金额（USD）', '金额（CNY）', '说明'], rows, '暂无测算明细')}
        <div class="hl-grid" style="margin-top:10px">
          <div class="hl-box"><div class="k">售价</div><div class="v">$${Number(pf.price_usd || 0).toFixed(2)}</div></div>
          <div class="hl-box"><div class="k">总成本（含费用）</div><div class="v">$${Number(pf.total_cost_usd || 0).toFixed(2)}</div><div class="s">≈ ¥${Number(pf.total_cost_cny || 0).toFixed(2)}</div></div>
          <div class="hl-box"><div class="k">单件净利润</div><div class="v">$${Number(pf.net_profit_usd || 0).toFixed(2)}</div><div class="s">净利率 ${(Number(pf.net_margin || 0) * 100).toFixed(1)}% / 目标 ${Math.round(Number(pf.target_margin || 0.25) * 100)}%</div></div>
          <div class="hl-box"><div class="k">输入条件</div><div class="v" style="font-size:12.4px">售价 $${inputs.price_usd} · 成本 ¥${inputs.cost_cny} · 汇率 ${inputs.fx_rate} · ${inputs.weight_kg}kg</div><div class="s">汇率来源：系统汇率表</div></div>
        </div>
        <div class="tiny faint" style="margin-top:8px">${esc(pf.assumptions_note || '')}</div>`;
    }
    if (s.key === 'supplier') {
      const srcMeta = (c) => c.source === 'alibaba' ? ['Alibaba.com 实时', 'b-accent'] : c.source === '1688' ? ['1688 实时', 'b-warning'] : ['ERP 报价库', 'b-neutral'];
      const rows = (d.candidates || []).map((c) => {
        const sm = srcMeta(c);
        const supName = c.supplier_url ? `<a href="${esc(c.supplier_url)}" target="_blank" rel="noopener noreferrer" style="color:#2f49e0">${esc(c.supplier_name || '—')}</a>` : esc(c.supplier_name || '—');
        const prodName = c.product_url ? `<a href="${esc(c.product_url)}" target="_blank" rel="noopener noreferrer" style="color:#2f49e0;font-weight:600">${esc(c.product_name || '—')}</a>` : esc(c.product_name || '—');
        const sub = c.source === 'erp'
          ? `${esc(c.supplier_code || '')} · 等级 ${esc(c.supplier_level || '—')} · ${esc(c.supplier_status || '—')}`
          : `${esc(c.supplier_status || '—')}${c.location ? ' · ' + esc(c.location) : ''}${c.orders ? ' · 成交 ' + num(c.orders) : ''}${c.rating ? ' · 评分 ' + c.rating : ''}`;
        const lead = c.lead_days == null ? '—' : `${c.lead_days} 天`;
        const ver = c.version == null ? '—' : `v${c.version}`;
        const valid = (c.valid_from || c.valid_to) ? `${esc(c.valid_from || '')} ~ ${esc(c.valid_to || '')}` : '—';
        const statusBadge = c.source === 'erp' ? badge(c.enabled ? '启用' : '停用', c.enabled ? 'b-success' : 'b-neutral') : badge('实时线索', 'b-info');
        const priceTxt = c.price_text ? esc(c.price_text) : `${esc(c.unit_price == null ? '—' : c.unit_price)} ${esc(c.currency || '')}`;
        return `<tr><td><div class="cell-main">${supName}</div><div class="cell-sub">${badge(sm[0], sm[1])} ${sub}</div></td>
          <td class="strong">${prodName}<div class="cell-sub">${esc(c.sku || '')}</div></td><td class="num">${priceTxt}</td><td class="num strong">${c.unit_price_cny == null ? '—' : yuan(c.unit_price_cny)}</td><td class="num">${c.moq == null ? '—' : num(c.moq)}</td><td class="num">${lead}</td><td>${ver}</td><td class="tiny">${valid}</td><td>${statusBadge}</td></tr>`;
      }).join('');
      const ex = d.external || {};
      const exSrc = ex.sources || {};
      const counts = (d.summary || {}).source_counts || (d.candidates || []).reduce((out, c) => {
        const source = c.source || 'erp';
        out[source] = (out[source] || 0) + 1;
        return out;
      }, {});
      const sourceSummary = `<div class="tiny muted" style="margin-bottom:8px">ERP ${counts.erp || 0} 条 · 1688 ${counts['1688'] || 0} 条 · Alibaba.com ${counts.alibaba || 0} 条</div>`;
      const exBits = [];
      if (exSrc.alibaba) exBits.push(`Alibaba.com：${exSrc.alibaba.ok ? `成功 ${exSrc.alibaba.count || 0} 条` : `未获取（${exSrc.alibaba.status || 'error'}）`}${exSrc.alibaba.error ? ' · ' + esc(exSrc.alibaba.error) : ''}`);
      if (exSrc['1688']) exBits.push(`1688：${exSrc['1688'].ok ? `成功 ${exSrc['1688'].count || 0} 条` : `未获取（${exSrc['1688'].status || 'error'}）`}${exSrc['1688'].error ? ' · ' + esc(exSrc['1688'].error) : ''}`);
      const extNote = exBits.length ? `<div class="notice ${ex.degraded ? 'warn' : 'info'}" style="margin-top:10px">${icon('info', 15)}<div><b>外部实时寻源：</b>${exBits.join('；')}。${ex.degraded ? '部分来源降级/未获取，未绕过登录或安全验证；' : ''}外部报价来自 1688 / Alibaba.com 公开搜索页，规格、MOQ、交期与供应商资质未核验，采购前需询价确认。</div></div>` : '';
      const exLinks = [];
      if (exSrc.alibaba && exSrc.alibaba.url) exLinks.push(`<a href="${esc(exSrc.alibaba.url)}" target="_blank" rel="noopener noreferrer" style="color:#2f49e0">Alibaba.com 搜索页</a>`);
      if (exSrc['1688'] && exSrc['1688'].url) exLinks.push(`<a href="${esc(exSrc['1688'].url)}" target="_blank" rel="noopener noreferrer" style="color:#2f49e0">1688 搜索页</a>`);
      const cap = d.capital;
      return `${sourceSummary}${tableHTML(['供应商', '商品/SKU', '报价（原币）', '折合 CNY', 'MOQ', '交期', '版本', '有效期', '状态'], rows, '无匹配报价')}
        ${extNote}
        ${cap ? `<div class="notice ${cap.extra_capital_cny ? 'warn' : 'info'}" style="margin-top:10px">${icon('wallet', 15)}<div><b>资金占用测算：</b>首批货款 ¥${num(cap.first_order_capital_cny, 2)}（MOQ ${cap.moq} 件 × ¥${num(cap.unit_cost_cny, 2)}${d.capital_basis ? '，基于 ' + esc(d.capital_basis) : ''}）${cap.trial_qty ? `；计划试销 ${cap.trial_qty} 件` : ''}${cap.extra_qty ? ` → 需多备 <b>${cap.extra_qty}</b> 件，多占用货款 <b>¥${num(cap.extra_capital_cny, 2)}</b>，建议先谈小批量试单或寻找其他供应商` : ''}。${esc(cap.note || '')}</div></div>` : ''}
        <div class="tiny faint" style="margin-top:8px">范围：${esc(d.scope || s.source)}；ERP 同一供应商取最新启用版本；外币报价按 ERP 汇率折算人民币用于比较。${exLinks.length ? '实时来源：' + exLinks.join('、') + '。' : ''}报价仅为线索，不代表已通过资质/样品/质量/交期审核。</div>`;
    }
    if (s.key === 'score') {
      const rows = (d.dims || []).map((x) => `<tr><td class="strong">${esc(x.name)}</td><td class="num">${Math.round(x.weight * 100)}%</td><td class="num">${x.score == null ? '<span class="faint">未计入</span>' : x.score}</td><td class="num">${x.renormalized_weight ? Math.round(x.renormalized_weight * 1000) / 10 + '%' : '—'}</td><td class="num">${x.weighted || '—'}</td><td>${badge(CONF_LABEL[x.confidence] || x.confidence, CONF_CLS[x.confidence] || 'b-neutral')}</td><td class="tiny muted" style="line-height:1.6">${esc(x.reason)}</td></tr>`);
      return `${tableHTML(['维度', '原始权重', '得分', '实际权重', '加权分', '置信度', '评分依据'], rows)}
        <div class="tiny faint" style="margin-top:8px;line-height:1.8">${esc(d.explanation || '')}<br>等级规则：${esc(d.grade_rule || '')}；建议规则：${esc(d.recommendation_rule || '')}</div>`;
    }
    return '';
  }

  function reportHTML(r, rid) {
    const sc = r.score; const st = State.selection; const exp = st.expanded || {}; const key = rid || r.run_id || 'current';
    const statusBadge = r.status === 'completed' ? badge('流程完成', 'b-success', 'check') : badge('提前终止', 'b-danger', 'stop');
    const dims = (sc.dims || []).map((d) => {
      const val = d.score; const w = Math.round((d.renormalized_weight || 0) * 100);
      return `<div class="dim-row" title="${esc(d.reason)}"><span class="nm">${esc(d.name)}<span class="faint tiny"> ${Math.round(d.weight * 100)}%</span></span>
        <div class="bar ${d.key === 'profit' ? 'ok' : d.key === 'trend' ? 'cyan' : d.key === 'competition' ? 'violet' : d.key === 'supply' ? 'accent' : ''}"><i style="width:${val == null ? 0 : Math.max(3, val)}%"></i></div>
        <span class="vl">${val == null ? '未计入' : val}</span></div>`;
    }).join('');
    const stageCards = (r.stages || []).map((s) => {
      const sm = STATUS_META[s.status] || STATUS_META.missing; const open = !!exp[key + ':' + s.key];
      const hasDetail = ['market', 'trend', 'category', 'competitor', 'review', 'keyword', 'profit', 'supplier', 'score'].includes(s.key) && s.status !== 'skipped';
      return `<div class="stage-card st-${s.status}">
        <div class="stage-head">
          <span class="stage-no">${s.index}</span>
          <div class="grow"><div class="flex flex-wrap" style="gap:6px"><span class="stage-name">${esc(s.name)}</span>${badge(sm.label, sm.cls, sm.ic)}${s.confidence ? badge('置信度 ' + (CONF_LABEL[s.confidence] || s.confidence), CONF_CLS[s.confidence] || 'b-neutral') : ''}${s.source ? `<span class="badge outline" style="max-width:340px;overflow:hidden;text-overflow:ellipsis;display:inline-block;vertical-align:middle" title="${esc(s.source)}">${esc(s.source)}</span>` : ''}</div>
            <div class="stage-q">${esc(s.question)}</div></div>
          ${hasDetail ? `<button type="button" class="stage-toggle tiny faint nowrap" data-stage="${s.key}" data-run="${esc(key)}" aria-expanded="${open}" aria-label="${open ? '收起' : '展开'}${esc(s.name)}数据明细">${open ? '收起明细' : '展开数据明细'} ${icon(open ? 'chevronDown' : 'chevronRight', 14)}</button>` : ''}
        </div>
        <div class="stage-body">
          <div class="stage-summary ${s.status === 'degraded' || s.status === 'failed' || s.status === 'missing' ? 'muted' : ''}">${esc(s.summary || '')}</div>
          ${(s.highlights || []).length ? hlBoxes(s) : ''}
          ${(s.notes || []).length ? `<ul class="stage-notes">${s.notes.map((n) => `<li>${icon('info', 12)}<span>${esc(n)}</span></li>`).join('')}</ul>` : ''}
          ${open ? `<div class="stage-detail">${stageDetailHTML(s)}</div>` : ''}
        </div></div>`;
    }).join('');
    const ab = sc.aborted ? `<div class="notice danger" style="margin-top:10px">${icon('stop', 16)}<div><b>流程提前终止：</b>${esc(sc.abort_reason || '')}${r.aborted_at ? `（终止位置：第 ${esc(r.aborted_at)} 步）` : ''}。后续阶段已跳过，评分仅基于已获得的维度。</div></div>` : '';
    const a = r.assumptions || {};
    const defaultPricing = !a.price_source || a.price_source === '默认示例售价' || a.cost_source === '默认示例成本';
    return `<div class="card mt-16" id="research-report-${esc(key)}">
      <div class="card-body">
        <div class="flex between flex-wrap" style="align-items:flex-start;gap:12px">
          <div style="min-width:0">
            <div class="flex flex-wrap" style="gap:6px">${statusBadge}${badge('数据置信度 ' + esc(r.data_confidence || '—'), r.data_confidence === '高' ? 'b-success' : r.data_confidence === '低' ? 'b-warning' : 'b-info')}<span class="badge outline">${esc(r.run_id)}</span></div>
            <div style="font-size:21px;font-weight:750;color:#0e1a2b;margin-top:8px;letter-spacing:-.01em">${esc(r.keyword)} <span class="faint" style="font-weight:500;font-size:13px">· ${esc(r.marketplace)} 站${r.erp_sku ? ' · ERP SKU ' + esc(r.erp_sku) + (r.product_name ? '（' + esc(r.product_name) + '）' : '') : ''}</span></div>
            <div class="tiny faint" style="margin-top:4px">生成时间 ${esc(r.generated_at)} · 售价 $${esc(a.price_usd)}（${esc(a.price_source || '旧版未记录')}） · 成本 ¥${esc(a.cost_cny)}（${esc(a.cost_source || '')}）· 汇率 ${esc(a.fx_rate_usd_cny || '—')}</div>
          </div>
          <div style="text-align:right;flex-shrink:0"><div class="tiny faint">综合得分</div><div style="font-size:38px;font-weight:750;color:#0e1a2b;letter-spacing:-.03em;line-height:1.1">${sc.total}<span class="tiny faint" style="font-weight:600"> / 100</span></div>
            <div class="flex" style="justify-content:flex-end;margin-top:4px;gap:6px">${badge(sc.grade + ' 级', sc.grade === 'A' ? 'b-success' : sc.grade === 'B' ? 'b-info' : sc.grade === 'C' ? 'b-warning' : 'b-danger')}${badge(sc.recommendation, sc.aborted ? 'b-danger' : sc.total >= 68 ? 'b-success' : sc.total >= 58 ? 'b-warning' : 'b-danger')}</div>
            <button class="btn btn-soft btn-sm mt-8" data-md-download="${esc(key)}" title="下载本次调研的 Markdown 报告">${icon('download', 14)}下载 MD 报告</button></div>
        </div>
        ${ab}
        ${defaultPricing ? `<div class="notice warn" style="margin-top:10px">${icon('alert', 15)}<div><b>售价/成本口径提示：</b>${!a.price_source ? '该历史报告未记录售价/成本来源；' : ''}当前售价/成本使用默认示例口径或旧版假设，利润结果仅作示例。如需真实售价与采购成本，请提供 ERP SKU 或明确售价/成本后重新提问（如「索尼耳机」会自动匹配 Sony-WH-1000 并使用 ERP 商品售价/成本）。</div></div>` : ''}
        <div style="margin-top:14px">${dims}</div>
        <div class="tiny faint" style="margin-bottom:6px">${esc(sc.explanation || '')}${sc.missing_dims && sc.missing_dims.length ? ' 缺失维度：' + esc(sc.missing_dims.join('、')) + '（权重已按可用维度重新归一化）。' : ''}</div>
        <div class="notice info" style="margin-top:10px">${icon('info', 15)}<div>${esc(r.disclaimer || '')}</div></div>
      </div>
    </div>
    <div class="section-head"><h2>九步流程明细</h2><span>点击任意阶段标题查看详细数据与计算说明</span></div>
    <div class="stage-list">${stageCards}</div>
    <div class="card mt-16"><div class="card-body">
      <div class="card-title" style="font-size:14px">${icon('settings', 15)}本次调研的假设与口径</div>
      <div class="tiny muted" style="margin-top:8px;line-height:1.9">目标站点 ${esc(r.marketplace)} · 关键词 ${esc(r.keyword)}${a.erp_sku ? ` · ERP SKU ${esc(a.erp_sku)}${a.product_name ? '（' + esc(a.product_name) + '）' : ''}` : ''} · 时间范围 ${esc(a.timeframe || '12m')} · 售价 $${esc(a.price_usd)}（${esc(a.price_source || '旧版未记录')}） · 采购成本 ¥${esc(a.cost_cny)}（${esc(a.cost_source || '')}）· 重量 ${esc(a.weight_kg)}kg · MOQ ${a.moq == null ? '自动/报价' : a.moq} · 试销 ${a.trial_qty == null ? '—' : a.trial_qty} 件 · 头程运费 ¥${esc(a.extra_freight_cny || 0)} · 汇率 USD→CNY ${esc(a.fx_rate_usd_cny || '—')} · 目标净利率 ${Math.round((a.profit_target_margin || 0.25) * 100)}%</div>
      <div class="tiny faint" style="margin-top:6px;line-height:1.8">评分权重：市场需求 30%、趋势 15%、竞争格局 25%、盈利能力 20%、供应链 10%；Amazon/Google Trends/ERP 的外部可用性会显著影响置信度，请结合「假设与数据置信度」阅读报告，不能只看总分。</div>
    </div></div>`;
  }

  // =====================================================================
  // 5. 财务对账（真实 ERP 应收应付 / 发票 / 汇率）
  // =====================================================================
  const QUICK_CHECKS = [
    { no: 'CS-DEMO-20261119-001', label: '订单·一致' }, { no: 'MY-DEMO-R001-SO', label: '订单·退款差异' },
    { no: 'TEST-SO-20261118-a5c032d1d1-001', label: '订单·有退货' }, { no: 'RPL-20261214-drf_eb477970', label: '采购单·作废' },
  ];
  const SEV_META = { high: { label: '高', cls: 'b-danger' }, medium: { label: '中', cls: 'b-warning' }, low: { label: '低', cls: 'b-neutral' } };

  Pages.finance = async function renderFinance() {
    const view = $('#view'); const tk = token();
    view.innerHTML = loadingHTML('正在核对 ERP 应付/应收/发票/汇率真实数据…', '首次加载需分页读取应付 1,565 笔与应收 CNY 95 笔、USD 抽样 300 笔，约 5-15 秒。');
    try {
      if (!State.finance.data) {
        const res = await callAgent('finance', 'reconcile', {});
        State.finance.data = res.data;
      }
    } catch (e) { if (alive(tk)) view.innerHTML = errorHTML(e.message); return; }
    if (!alive(tk)) return;
    drawFinance();
  };

  function financeAttentionHTML() {
    const state = State.finance;
    const anomalies = state.data.anomalies || [];
    const flt = state.filter;
    const filtered = anomalies.filter((a) => flt === 'all' || a.severity === flt);
    const size = state.attentionPageSize;
    const totalPages = Math.max(1, Math.ceil(filtered.length / size));
    const page = Math.min(Math.max(1, state.attentionPage), totalPages);
    state.attentionPage = page;
    const shown = filtered.slice((page - 1) * size, page * size);
    const sevChips = ['all', 'high', 'medium', 'low'].map((k) => `<button class="fchip ${flt === k ? 'active' : ''}" data-sev="${k}" aria-pressed="${flt === k}">${k === 'all' ? '全部' : SEV_META[k].label}<span class="n">${k === 'all' ? anomalies.length : anomalies.filter((a) => a.severity === k).length}</span></button>`).join('');
    const rows = shown.map((a) => `<tr>
      <td>${badge(SEV_META[a.severity] ? SEV_META[a.severity].label : a.severity, SEV_META[a.severity] ? SEV_META[a.severity].cls : 'b-neutral')}</td>
      <td><div class="cell-main" style="font-size:12.4px">${esc(a.type_label)}</div><div class="cell-sub">${esc(({ AP: '应付', 'AR-CNY': '应收 CNY', 'AR-USD 抽样': '应收 USD 抽样', '发票': '发票' })[a.scope] || a.scope || '')}</div></td>
      <td style="font-family:Consolas,monospace;font-size:11.5px;max-width:190px;word-break:break-all">${esc(a.ref)}</td>
      <td class="num"><span class="${a.amount < 0 ? 'diff-neg' : a.amount > 0 ? 'diff-pos' : 'muted'}">${a.amount > 0 ? '+' : ''}${num(a.amount, 2)}</span></td>
      <td style="max-width:340px"><div class="tiny muted" style="line-height:1.65">${esc(a.detail)}</div></td>
      <td style="max-width:280px"><div class="tiny muted" style="line-height:1.65">${esc(a.suggestion)}</div></td></tr>`);
    return `<div class="filters" style="margin-bottom:10px">${sevChips}</div>
      ${tableHTML(['级别', '类型', '参考单号', '金额/差异', '详情', '处理建议'], rows, '当前筛选下没有关注事项')}
      ${filtered.length ? listPager('fin-attention', filtered.length, page, size) : ''}`;
  }

  function drawFinance() {
    const view = $('#view'); const data = State.finance.data; if (!view || !data) return;
    const skuParams = State.finance.skuQuery.params;
    const s = data.summary, ap = s.ap, ar = s.ar, inv = s.invoices, fx = s.fx;
    const kpis = `<div class="kpi-grid" style="grid-template-columns:repeat(5,minmax(0,1fr))">
      ${kpiCard({ label: '应付核对（全量）', value: num(ap.count), small: '笔', iconName: 'file', tone: '', sub: `与采购单金额差异 ${ap.amount_diff} · 状态差异 ${ap.status_diff} · 勾稽不符 ${ap.balance_bad}` })}
      ${kpiCard({ label: '应收 CNY（全量）', value: num(ar.cny_count), small: '笔', iconName: 'ledger', tone: 't-cyan', sub: `未收余额 ${yuan(ar.cny_balance, 2)} · ${ar.cny_outstanding_count} 笔待收` })}
      ${kpiCard({ label: '应收 USD（抽样）', value: num(ar.usd_sample), small: ` / ${num(ar.usd_total)} 笔`, iconName: 'search', tone: 't-violet', sub: `抽样未收 ${ar.usd_outstanding} 笔 · 勾稽不符 ${ar.usd_balance_bad}` })}
      ${kpiCard({ label: '商业发票（全量）', value: num(inv.count), small: '张', iconName: 'file', tone: 't-accent', sub: `金额校验差异 ${inv.amount_bad} · 作废/草稿 ${inv.draft_or_void} 张 · 合计 ${wan(inv.amount_total, 1)}` })}
      ${kpiCard({ label: '需关注事项', value: num(s.anomaly_count), small: '项', iconName: 'alert', tone: 't-danger', sub: `高 ${s.high_count} · 中 ${s.medium_count} · 低 ${s.low_count}` })}
    </div>`;
    const apStatusRows = (ap.completed_with_balance || []).map((x) => `<tr><td class="strong" style="font-family:Consolas,monospace;font-size:11.5px">${esc(x.order_sn)}</td><td>${esc(x.supplier || '—')}</td><td class="num">${yuan(x.balance, 2)}</td><td class="num tiny muted">${yuan(x.paid, 2)} / ${yuan(x.due, 2)}</td><td>${badge(x.evidence === 'verified' ? '已验证' : '历史未验证', x.evidence === 'verified' ? 'b-success' : 'b-warning')}</td></tr>`).join('');
    const arStatusRows = (ar.cny_status || []).map((x) => `<tr><td>${esc(x.status)}</td><td class="num">${num(x.count)}</td><td class="num">${yuan(x.ordered, 2)}</td><td class="num">${yuan(x.paid, 2)}</td><td class="num strong">${yuan(x.balance, 2)}</td></tr>`).join('');
    const arTopRows = (ar.cny_outstanding_top || []).slice(0, 5).map((x) => `<tr><td class="strong" style="font-family:Consolas,monospace;font-size:11.5px">${esc(x.order_sn)}</td><td>${esc(x.status)}</td><td class="num">${yuan(x.due, 2)}</td><td class="num">${yuan(x.paid, 2)}</td><td class="num strong">${yuan(x.balance, 2)}</td></tr>`).join('');
    const typeCards = (s.anomaly_types || []).map((t) => `<div class="stat"><div class="k">${esc(t.label)}</div><div class="v" style="font-size:17px">${t.count} <small>项</small></div><div class="s">涉及金额 ${yuan(t.amount_abs, 2)}</div></div>`).join('');
    const invStatusLabels = { 'sales/confirmed': '销售·已确认', 'sales/draft': '销售·草稿', 'sales/void': '销售·作废', 'purchase/confirmed': '采购·已确认', 'purchase/draft': '采购·草稿', 'purchase/void': '采购·作废' };
    const invStatusEntries = Object.entries(inv.by_dir_status || {});
    const fxRates = fx.rates || [];
    const fxEvidenceEntries = Object.entries(fx.history_evidence_counts || {});
    const profitRows = (s.profit_metrics || []).map((m) => Array.isArray(m) ? { label: m[0] || '—', value: m[1] == null ? '—' : m[1], note: m[2] || '' } : { label: String(m.label || '—'), value: m.value == null ? '—' : m.value, note: m.note || '' });
    const settle = s.sales_settlement_reconcile || data.sales_settlement_reconcile || {};
    const chk = State.finance.checkResult;
    const checkHtml = State.finance.checkError ? `<div class="notice danger" style="margin-top:12px">${icon('alert', 15)}<div>${esc(State.finance.checkError)}</div></div>` : (chk ? checkResultHTML(chk) : '');
    view.innerHTML = `
      ${pageHead('利润与对账 Agent', '区分订单额、净实收、贡献利润与结算口径，执行应付/应收/发票/汇率核对，定位差异并给出处理建议；仅只读核对，不自动调账。', `<span class="badge b-warning">${icon('info', 12)}只读核对 · 不自动调账</span>`)}
      ${kpis}
      <div class="notice info mt-16">${icon('info', 16)}<div><b>核对范围：</b>${(data.scope_notes || []).map((x) => esc(x)).join('；')}。</div></div>
      <section class="card mt-16" aria-labelledby="fin-sku-heading">
        <div class="card-head"><div id="fin-sku-heading" class="card-title">${icon('search', 17)}SKU 订单与利润</div></div>
        <div class="card-body">
          <form id="fin-sku-form" class="flex flex-wrap" style="gap:10px;align-items:end">
            <label class="tiny muted">SKU<input class="input" style="display:block;margin-top:4px" name="sku" required placeholder="如 SKT-BK-M" value="${esc(skuParams.sku)}"></label>
            <label class="tiny muted">开始日期<input class="input" style="display:block;margin-top:4px" type="date" name="date_from" required value="${esc(skuParams.date_from)}"></label>
            <label class="tiny muted">结束日期<input class="input" style="display:block;margin-top:4px" type="date" name="date_to" required value="${esc(skuParams.date_to)}"></label>
            <button type="submit" class="btn btn-primary" ${State.finance.skuQuery.loading ? 'disabled' : ''}>${icon('search', 14)}查询</button>
          </form>
          <div id="fin-sku-result" aria-live="polite">${financeSkuResultHTML()}</div>
        </div>
      </section>
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('layers', 16)}利润桥与扣费范围</div><div class="card-sub">区分净销售与贡献利润并附扣费范围，缺汇率/成本即停止认定</div></div></div>
        <div class="card-body">
          <div class="flex flex-wrap" style="gap:8px;align-items:center">
            <span class="tiny muted">标价</span><input class="input" id="pb-gross" type="number" value="1000" style="width:96px">
            <span class="tiny muted">折扣</span><input class="input" id="pb-discount" type="number" value="50" style="width:80px">
            <span class="tiny muted">退款</span><input class="input" id="pb-refund" type="number" value="100" style="width:80px">
            <span class="tiny muted">成本</span><input class="input" id="pb-cogs" type="number" value="200" style="width:80px">
            <span class="tiny muted">平台费</span><input class="input" id="pb-platform" type="number" value="120" style="width:80px">
            <span class="tiny muted">履约费</span><input class="input" id="pb-fulfill" type="number" value="80" style="width:80px">
            <span class="tiny muted">广告费</span><input class="input" id="pb-ad" type="number" value="150" style="width:80px">
            <button class="btn btn-primary btn-sm" data-pb-run>${icon('spark', 14)}计算利润桥</button>
            <button class="btn btn-ghost btn-sm" data-pb-sens>敏感性 +50</button>
          </div>
          <div id="pb-result" class="mt-12"></div>
        </div>
      </div>
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('search', 17)}单笔核对</div><div class="card-sub">输入销售订单号或采购单号：核对订单 / 应收(应付) / 退货 / 发票 的真实数据勾稽</div></div></div>
        <div class="card-body" style="padding-top:12px">
          <div class="flex flex-wrap" style="gap:8px">
            <input class="input" id="fin-check-input" style="max-width:340px" placeholder="如 CS-DEMO-20261119-001 或 RPL-20261214-drf_eb477970" value="${esc(State.finance.lastQuery || '')}">
            <button class="btn btn-primary" id="fin-check-btn">${icon('search', 15)}核对</button>
            <span class="tiny faint">快捷示例：</span>${QUICK_CHECKS.map((q) => `<button class="fchip" data-quick="${q.no}">${esc(q.label)}</button>`).join('')}
          </div>
          <div id="fin-check-result">${checkHtml}</div>
        </div>
      </div>
      <div class="grid g2 mt-16">
        <div class="card">
          <div class="card-head"><div><div class="card-title">${icon('ledger', 17)}应付账款 ↔ 采购单</div><div class="card-sub">全量 ${num(ap.count)} 笔与采购单逐笔比对（订单号）</div></div><span class="badge ${ap.amount_diff || ap.status_diff || ap.balance_bad ? 'b-danger' : 'b-success'}">${ap.amount_diff + ap.status_diff + ap.balance_bad === 0 ? '金额/状态/勾稽一致' : '存在差异'}</span></div>
          <div class="card-body">
            <div class="stat-strip" style="grid-template-columns:repeat(4,minmax(0,1fr))">
              <div class="stat"><div class="k">应付订单金额</div><div class="v" style="font-size:15px">${wan(ap.ordered, 1)}</div><div class="s">${num(ap.count)} 笔</div></div>
              <div class="stat"><div class="k">已记录付款</div><div class="v" style="font-size:15px">${wan(ap.paid, 1)}</div><div class="s">冲销/退款 ${wan(ap.reversed, 1)}</div></div>
              <div class="stat"><div class="k">应付余额</div><div class="v" style="font-size:15px;color:#c03430">${wan(ap.balance, 1)}</div><div class="s">应付总额 ${wan(ap.due, 1)}</div></div>
              <div class="stat"><div class="k">凭证完整性</div><div class="v" style="font-size:15px">${num(ap.count - ap.unverified_count)} 已验证</div><div class="s">历史未验证 ${num(ap.unverified_count)} 笔</div></div>
            </div>
            <div class="flex flex-wrap" style="margin-top:10px;gap:6px">${badge('金额一致 ' + (ap.count - ap.amount_diff) + '/' + ap.count, 'b-success', 'check')}${badge('状态一致 ' + (ap.count - ap.status_diff) + '/' + ap.count, 'b-success', 'check')}${badge('余额勾稽不符 ' + ap.balance_bad, ap.balance_bad ? 'b-danger' : 'b-success')}${badge('due≠ordered ' + ap.due_mismatch_count, ap.due_mismatch_count ? 'b-warning' : 'b-neutral')}</div>
            <div class="sample-cat" style="margin-top:12px">${icon('alert', 12)} 已完成采购单仍有应付余额（${ap.completed_with_balance_count} 笔 · 合计 ${yuan(ap.completed_with_balance_amount, 2)}）</div>
            ${apStatusRows ? `<div class="table-wrap"><table class="tbl"><thead><tr><th>采购单号</th><th>供应商</th><th class="num">余额</th><th class="num">已付 / 应付</th><th>凭证</th></tr></thead><tbody>${apStatusRows}</tbody></table></div><div class="tiny faint" style="margin-top:6px">仅展示前 ${(ap.completed_with_balance || []).length} 笔，建议核对付款核销或付款审批进度。</div>` : '<div class="empty" style="padding:14px">无</div>'}
          </div>
        </div>
        <div class="card">
          <div class="card-head"><div><div class="card-title">${icon('wallet', 17)}应收账款（CNY 全量 · USD 抽样）</div><div class="card-sub">CNY ${num(ar.cny_count)} 笔全量；USD 共 ${num(ar.usd_total)} 笔，抽样最新 ${num(ar.usd_sample)} 笔</div></div><span class="badge b-info">抽样口径</span></div>
          <div class="card-body">
            <div class="stat-strip" style="grid-template-columns:repeat(4,minmax(0,1fr))">
              <div class="stat"><div class="k">CNY 应收订单额</div><div class="v" style="font-size:15px">${wan(ar.cny_ordered, 1)}</div><div class="s">${num(ar.cny_count)} 笔</div></div>
              <div class="stat"><div class="k">CNY 已收</div><div class="v" style="font-size:15px">${wan(ar.cny_paid, 1)}</div><div class="s">冲销 ${yuan(ar.cny_reversed, 2)}</div></div>
              <div class="stat"><div class="k">CNY 未收余额</div><div class="v" style="font-size:15px;color:${ar.cny_balance > 0 ? '#b45f06' : '#0a7d57'}">${yuan(ar.cny_balance, 2)}</div><div class="s">${ar.cny_outstanding_count} 笔待收</div></div>
              <div class="stat"><div class="k">USD 抽样未收</div><div class="v" style="font-size:15px">${num(ar.usd_outstanding)} 笔</div><div class="s">抽样合计余额 $${num(ar.usd_sum.balance, 2)}</div></div>
            </div>
            <div class="grid g2" style="margin-top:10px;gap:10px">
              <div><div class="sample-cat" style="margin-top:0">CNY 分状态</div><div class="table-wrap"><table class="tbl"><thead><tr><th>订单状态</th><th class="num">笔数</th><th class="num">订单额</th><th class="num">已收</th><th class="num">余额</th></tr></thead><tbody>${arStatusRows}</tbody></table></div></div>
              <div><div class="sample-cat" style="margin-top:0">CNY 待收余额 Top 5</div><div class="table-wrap"><table class="tbl"><thead><tr><th>订单号</th><th>状态</th><th class="num">应收</th><th class="num">已收</th><th class="num">余额</th></tr></thead><tbody>${arTopRows || '<tr><td colspan="5"><div class="empty">无待收余额</div></td></tr>'}</tbody></table></div></div>
            </div>
            <div class="tiny faint" style="margin-top:8px;line-height:1.7">USD 抽样：状态 ${esc(Object.entries(ar.usd_status || {}).map(([k, v]) => k + ' ' + v).join(' / ') || '—')}；证据 ${esc(Object.entries(ar.usd_evidence || {}).map(([k, v]) => k + ' ' + v).join(' / ') || '—')}；勾稽不符 ${ar.usd_balance_bad} 笔、实收超应收 ${ar.usd_paid_over} 笔。</div>
          </div>
        </div>
      </div>
      <div class="card mt-16" id="fin-report-card">
        <div class="card-head"><div><div class="card-title">${icon('file', 17)}发票 · 汇率 · 利润报表口径</div><div class="card-sub">分别核对商业发票、汇率证据与报表口径，避免指标混在一行</div></div></div>
        <div class="card-body">
          <div class="report-grid">
            <div class="report-panel">
              <div class="report-panel-head"><span class="report-panel-title">${icon('file', 15)} 商业发票</span><span class="badge b-neutral">${num(inv.count)} 张</span></div>
              <div class="report-kv-grid">
                <div class="report-kv"><span>发票总额</span><b>${wan(inv.amount_total, 2)}</b></div>
                <div class="report-kv"><span>金额校验差异</span><b style="${inv.amount_bad ? 'color:#b3322d' : 'color:#0a7d57'}">${num(inv.amount_bad)} 张</b></div>
                <div class="report-kv"><span>作废 / 草稿</span><b style="${inv.draft_or_void ? 'color:#b45f06' : ''}">${num(inv.draft_or_void)} 张</b></div>
                <div class="report-kv"><span>重复来源单</span><b>${num((inv.dup_source || []).length)} 组</b></div>
              </div>
              <div class="report-sub">发票状态分布</div>
              <div class="report-badges">${invStatusEntries.length ? invStatusEntries.map(([k, v]) => badge(`${invStatusLabels[k] || k} ${num(v)}`, k.includes('void') ? 'b-neutral' : k.includes('draft') ? 'b-warning' : 'b-success')).join('') : '<span class="tiny faint">暂无状态数据</span>'}</div>
              <div class="report-note">${inv.amount_bad ? '存在发票金额与明细合计不一致，请查看关注事项明细。' : '发票金额与明细合计一致；作废/草稿发票不纳入已确认口径。'}</div>
            </div>
            <div class="report-panel">
              <div class="report-panel-head"><span class="report-panel-title">${icon('wallet', 15)} 汇率口径</span><span class="badge ${fx.history_missing_share > 0 ? 'b-warning' : 'b-success'}">抽样缺失 ${num(fx.history_missing_share, 1)}%</span></div>
              ${fxRates.length ? `<div class="report-highlight">1 ${esc(fxRates[0].base || '')} = ${esc(fxRates[0].rate)} ${esc(fxRates[0].quote || '')}</div><div class="tiny muted">生效日 ${esc(fxRates[0].effective_date || '—')} · ${esc(fxRates[0].reason || '—')}</div>` : '<div class="empty" style="padding:12px">未配置生效汇率</div>'}
              <div class="report-sub">逐单汇率证据（抽样）</div>
              <div class="report-kv-grid">
                <div class="report-kv"><span>抽样 / 全量</span><b>${num(fx.history_sample)} / ${num(fx.history_total)}</b></div>
                <div class="report-kv"><span>缺失 / 缺失率</span><b style="${fx.history_missing_rate ? 'color:#b45f06' : 'color:#0a7d57'}">${num(fx.history_missing_rate)} / ${num(fx.history_missing_share, 1)}%</b></div>
              </div>
              <div class="report-badges">${fxEvidenceEntries.length ? fxEvidenceEntries.map(([k, v]) => badge(`${k} ${num(v)}`, k === 'missing' ? 'b-warning' : 'b-success')).join('') : ''}</div>
              <div class="report-note">${esc(fx.historical_fx_policy || '历史订单按保存汇率核算；缺失则停止折算')}</div>
            </div>
            <div class="report-panel">
              <div class="report-panel-head"><span class="report-panel-title">${icon('layers', 15)} 利润报表口径</span><span class="badge b-neutral">${profitRows.length} 项指标</span></div>
              ${profitRows.length ? `<table class="tbl report-mini-tbl"><thead><tr><th>指标</th><th class="num">数值</th><th>口径说明</th></tr></thead><tbody>${profitRows.map((r) => `<tr><td class="strong">${esc(r.label)}</td><td class="num">${esc(r.value)}</td><td class="tiny muted">${esc(r.note || '—')}</td></tr>`).join('')}</tbody></table>` : '<div class="empty" style="padding:12px">未获取利润报表指标</div>'}
              <div class="report-sub">销售报表 / 结算报表匹配</div>
              <div class="report-kv-grid">
                <div class="report-kv"><span>匹配键</span><b>${num(settle.matched_keys || 0)}</b></div>
                <div class="report-kv"><span>差异数</span><b style="${settle.diff_count ? 'color:#b45f06' : 'color:#0a7d57'}">${num(settle.diff_count || 0)}</b></div>
                <div class="report-kv"><span>核对状态</span><b>${settle.status === 'ok' ? '已执行' : settle.status === 'unavailable' ? '暂不可用' : esc(settle.status || '—')}</b></div>
              </div>
              <div class="report-note">利润报表缺逐单成本或费用明细时，不把缺数据按 0 当作完整利润，仅作口径提示。</div>
            </div>
          </div>
        </div>
      </div>
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('alert', 17)}关注事项明细</div><div class="card-sub">按严重度与金额排序；高优先级为金额差异/退款未扣减/无对应应付等；仅提示，不自动调账</div></div><span class="badge b-warning">${(data.anomalies || []).length} 项</span></div>
        <div id="fin-attention" class="card-body" style="padding-top:10px;scroll-margin-top:72px">${financeAttentionHTML()}</div>
      </div>
`;
    $('#fin-sku-form').addEventListener('submit', runFinanceSkuQuery);
    $('#fin-sku-result').addEventListener('click', paginateFinanceSku);
    const attention = $('#fin-attention');
    attention.addEventListener('click', (e) => {
      const button = e.target.closest('button[data-sev], button[data-fin-attention-page], button[data-fin-attention-size]');
      if (!button || button.disabled) return;

      const state = State.finance;
      let focusSelector;
      if (button.hasAttribute('data-sev')) {
        state.filter = button.dataset.sev;
        state.attentionPage = 1;
        focusSelector = '[data-sev][aria-pressed="true"]';
      } else if (button.hasAttribute('data-fin-attention-size')) {
        state.attentionPageSize = Number(button.dataset.finAttentionSize);
        state.attentionPage = 1;
        focusSelector = '[data-fin-attention-size].active';
      } else {
        state.attentionPage = Number(button.dataset.finAttentionPage);
        focusSelector = '[data-fin-attention-page][aria-current="page"]';
      }
      attention.innerHTML = financeAttentionHTML();
      $(focusSelector, attention)?.focus({ preventScroll: true });
      if (!button.hasAttribute('data-sev')) attention.scrollIntoView({ block: 'start' });
    });
    view.onclick = (e) => {
      const q = e.target.closest('[data-quick]'); if (q) { runOrderCheck(q.dataset.quick); return; }
      if (e.target.closest('[data-pb-run]')) { runProfitBridge(); return; }
      if (e.target.closest('[data-pb-sens]')) { runSensitivity(); return; }
      if (e.target.closest('#fin-check-btn')) { const el = $('#fin-check-input'); runOrderCheck((el && el.value || '').trim()); }
    };
    const inp = $('#fin-check-input'); if (inp) inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') runOrderCheck(inp.value.trim()); });
  }

  function financeSkuResultHTML() {
    const state = State.finance.skuQuery;
    if (state.loading) return loadingHTML('正在查询 SKU 订单和利润…');
    if (state.error) return errorHTML(state.error);
    const data = state.result;
    if (!data) return '';
    const profit = data.profit;
    const page = Math.min(state.page, Math.max(1, Math.ceil(data.orders.length / state.size)));
    const rows = data.orders.slice((page - 1) * state.size, page * state.size).map((order) => `<tr>
      <td>${order.order_no ? `<button type="button" class="btn btn-ghost btn-sm" data-fin-sku-order="${esc(order.order_no)}">${esc(order.order_no)}</button>` : '—'}</td>
      <td>${esc(order.order_date)}</td><td>${esc(order.store || '—')}</td><td>${esc(order.status || '—')}</td>
      <td class="num">${esc(order.quantity)}</td>
      <td class="num">${order.sku_subtotal == null ? '—' : num(order.sku_subtotal, 2) + ' ' + esc(order.currency)}</td>
    </tr>`);
    return `<div class="mt-12">
      <div class="tiny muted">${esc(data.sku)} · ${esc(data.date_from)} 至 ${esc(data.date_to)}（含首尾）</div>
      <div class="stat-strip fin-profit-summary mt-8">
        <div class="stat"><div class="k">匹配订单（含取消单）</div><div class="v">${num(data.order_count)} 笔</div></div>
        <div class="stat fin-profit-main"><div class="k">ERP 贡献利润（USD）</div>
          <div class="v">${profit.amount == null ? '—' : profitUSD(profit.amount)}</div>
          ${profit.message ? `<div class="s">${esc(profit.message)}</div>` : ''}
        </div>
      </div>
      <div class="tiny muted mt-8">贡献利润按 ERP 净结算减售出成本汇总，未扣广告、头程和管理费。</div>
      <div class="fin-result-table">${tableHTML(['订单号', '下单日期', '店铺', '状态', 'SKU 数量', 'SKU 商品小计（原币）'], rows, '该时段没有匹配订单')}</div>
      ${data.orders.length ? listPager('fin-sku', data.orders.length, page, state.size) : ''}
    </div>`;
  }

  async function runFinanceSkuQuery(event) {
    event.preventDefault();
    const state = State.finance.skuQuery;
    if (state.loading) return;
    const form = event.currentTarget;
    const params = Object.fromEntries(new FormData(form));
    params.sku = params.sku.trim();
    state.params = params;
    state.page = 1;
    state.result = null;
    state.error = '';
    state.loading = true;
    form.querySelector('button[type="submit"]').disabled = true;
    $('#fin-sku-result').innerHTML = financeSkuResultHTML();
    try {
      const result = await callAgent('finance', 'sku_performance', params);
      state.result = result.data;
    } catch (error) {
      state.error = error.message || 'SKU 查询失败';
    } finally {
      state.loading = false;
      const currentForm = $('#fin-sku-form');
      if (currentForm) {
        currentForm.querySelector('button[type="submit"]').disabled = false;
        $('#fin-sku-result').innerHTML = financeSkuResultHTML();
      }
    }
  }

  function paginateFinanceSku(event) {
    const button = event.target.closest('[data-fin-sku-page], [data-fin-sku-size], [data-fin-sku-order]');
    if (!button || button.disabled) return;
    if (button.dataset.finSkuOrder) {
      $('#fin-check-input').value = button.dataset.finSkuOrder;
      $('#fin-check-input').scrollIntoView({ block: 'center' });
      runOrderCheck(button.dataset.finSkuOrder);
      return;
    }
    const state = State.finance.skuQuery;
    if (button.dataset.finSkuSize) {
      state.size = Number(button.dataset.finSkuSize);
      state.page = 1;
    } else {
      state.page = Number(button.dataset.finSkuPage);
    }
    const box = event.currentTarget;
    box.innerHTML = financeSkuResultHTML();
    box.querySelector(button.dataset.finSkuSize ? '[data-fin-sku-size].active' : '[data-fin-sku-page][aria-current="page"]')?.focus({ preventScroll: true });
    box.scrollIntoView({ block: 'center' });
  }

  function pbPayload() {
    const v = (id) => Number(($('#' + id) || {}).value || 0);
    return { gross_sales: v('pb-gross'), discount: v('pb-discount'), refund: v('pb-refund'),
      cogs_usd: v('pb-cogs'), platform_fee: v('pb-platform'), fulfillment_fee: v('pb-fulfill'), ad_fee: v('pb-ad') };
  }

  function profitUSD(amount) {
    if (amount == null) return '—';
    return (amount < 0 ? '−$' : '$') + num(Math.abs(amount), 2);
  }

  function profitSummaryHTML(data, profitLabel = '贡献利润') {
    const tone = data.contribution_profit < 0 ? 'fin-negative' : 'fin-positive';
    const rate = data.contribution_rate == null ? '—' : num(data.contribution_rate, 2) + '%';
    return `<div class="stat-strip fin-profit-summary">
      <div class="stat"><div class="k">净销售</div><div class="v">${profitUSD(data.net_sales)}</div></div>
      <div class="stat fin-profit-main"><div class="k">${profitLabel}</div><div class="v ${tone}">${profitUSD(data.contribution_profit)}</div></div>
      <div class="stat"><div class="k">贡献率</div><div class="v">${rate}</div></div>
    </div>`;
  }

  async function runProfitBridge() {
    const box = $('#pb-result'); if (!box) return;
    box.innerHTML = `<div class="loading-block" style="padding:14px"><div class="spinner sm"></div><span>计算中…</span></div>`;
    try {
      const r = await callAgent('finance', 'profit_bridge', pbPayload());
      const d = r.data || {};
      if (d.status === 'STOPPED') { box.innerHTML = `<div class="notice warn">${icon('alert', 15)}<div>${esc(d.stop_reason)}</div></div>`; return; }
      const rows = (d.bridge || []).map(({ item, amount }) => {
        const isProfit = item === '贡献利润';
        const rowClass = isProfit ? 'fin-profit-total' : item === '净销售' ? 'fin-profit-subtotal' : '';
        const amountClass = amount < 0 ? 'fin-negative' : isProfit ? 'fin-positive' : '';
        const scopeKey = item === '商品成本（USD）' ? '商品成本' : item;
        const scope = (d.deduction_scope || {})[scopeKey];
        return `<tr class="${rowClass}">
          <td>${esc(item)}</td>
          <td>${scope ? badge(scope, scope === '已扣' ? 'b-success' : 'b-neutral') : '<span class="muted">—</span>'}</td>
          <td class="num"><span class="${amountClass}">${profitUSD(amount)}</span></td>
        </tr>`;
      });
      box.innerHTML = profitSummaryHTML(d) + `
        <div class="fin-result-table fin-bridge-table">${tableHTML(['利润明细', '扣费范围', '金额（USD）'], rows)}</div>`;
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }
  async function runSensitivity() {
    const box = $('#pb-result'); if (!box) return;
    box.innerHTML = `<div class="loading-block" style="padding:14px"><div class="spinner sm"></div><span>计算敏感性…</span></div>`;
    try {
      const { data: base = {} } = await callAgent('finance', 'profit_bridge', pbPayload());
      if (base.status === 'STOPPED') { box.innerHTML = notice(esc(base.stop_reason), 'warn', 'alert'); return; }
      const r = await callAgent('finance', 'sensitivity', { base, delta: 50 });
      const factorLabels = { refund: '退款', ads: '广告费', cost: '商品成本' };
      const rows = (r.data.items || []).map((x) => `<tr>
        <td class="strong">${esc(factorLabels[x.factor] || x.factor)}</td>
        <td class="num">${x.delta > 0 ? '+' : ''}${profitUSD(x.delta)}</td>
        <td class="num strong"><span class="${x.resulting_profit < 0 ? 'fin-negative' : ''}">${profitUSD(x.resulting_profit)}</span></td>
        <td class="muted">${esc(x.responsible_action)}</td>
      </tr>`);
      box.innerHTML = profitSummaryHTML(base, '基准贡献利润') + `
        <div class="fin-result-table fin-sensitivity-table">${tableHTML(['单因素变动', '变动金额', '测算后贡献利润', '核查方向'], rows, '暂无测算结果')}</div>`;
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }

  async function runOrderCheck(orderNo) {
    orderNo = (orderNo || '').trim();
    if (!orderNo) { toast('请输入订单编号或采购单号', 'error'); return; }
    State.finance.lastQuery = orderNo; State.finance.checkResult = null; State.finance.checkError = null;
    const box = $('#fin-check-result'); if (box) box.innerHTML = `<div class="loading-block" style="padding:22px"><div class="spinner"></div><div>正在核对 ${esc(orderNo)}…</div></div>`;
    try {
      const res = await callAgent('finance', 'order_check', { order_no: orderNo });
      State.finance.checkResult = res.data; State.finance.checkResult.summary_text = res.summary;
    } catch (e) { State.finance.checkError = e.message || '核对失败'; }
    const b2 = $('#fin-check-result');
    if (b2) b2.innerHTML = State.finance.checkError ? `<div class="notice danger" style="margin-top:12px">${icon('alert', 15)}<div>${esc(State.finance.checkError)}</div></div>` : checkResultHTML(State.finance.checkResult);
  }

  function checksHTML(checks) {
    return `<div class="check-list" style="margin-top:8px">${(checks || []).map((c) => `<div class="check-item ${c.passed ? 'pass' : 'fail'}">${icon(c.passed ? 'check' : 'x', 12)}<span><b>${esc(c.name)}</b>：${esc(c.detail)}</span></div>`).join('')}</div>`;
  }

  function checkResultHTML(c) {
    if (!c) return '';
    const isLocal = c.source === 'local_db';
    const isAnomaly = c.status_key === 'anomaly';
    const cls = isAnomaly ? 'warn' : isLocal ? 'info' : 'success'; const ic = isAnomaly ? 'alert' : isLocal ? 'info' : 'check';
    const statusBadgeCls = isAnomaly ? 'b-warning' : isLocal ? 'b-info' : 'b-success';
    let body = '';
    if (c.kind === 'sales') {
      const o = c.order || {}; const ar = c.ar;
      const items = (o.items || []).map((i) => `${esc(i.sku)} ×${i.quantity}（${yuan(i.unit_price, 2)}）`).join('、');
      body = `<div class="kv-grid" style="margin-top:10px">
          <div class="kv"><div class="k">订单状态</div><div class="v" style="font-size:13.5px">${esc(o.status_text)} <small>履约 ${esc(o.fulfillment_status || '—')} · 支付 ${esc(o.payment_status || '—')}</small></div></div>
          <div class="kv"><div class="k">订单金额</div><div class="v" style="font-size:14px">${esc(o.amount)} ${esc(o.currency)} <small>退款状态 ${esc(o.refund_status || '—')}</small></div></div>
          <div class="kv"><div class="k">商品明细</div><div class="v" style="font-size:12.4px;font-weight:600">${items || '—'}</div></div>
          <div class="kv"><div class="k">承运商 / 运单号</div><div class="v" style="font-size:12.6px">${esc(o.carrier || '—')} · ${esc(o.tracking_no || '—')}</div></div>
        </div>
        ${ar ? `<div class="sample-cat" style="margin-top:12px">${icon('ledger', 12)} 应收记录</div><div class="recon-strip">
          <div class="recon-node"><div class="k">应收订单额</div><div class="v" style="font-size:15px">${yuan(ar.ordered_amount, 2)}</div><div class="s">${esc(ar.currency)} · ${esc(ar.order_status)}</div></div>
          <div class="recon-node"><div class="k">应收金额</div><div class="v" style="font-size:15px">${yuan(ar.due_amount, 2)}</div><div class="s">凭证 ${ar.evidence_status === 'verified' ? '已验证' : '历史未验证'}</div></div>
          <div class="recon-node"><div class="k">已收 / 冲销</div><div class="v" style="font-size:15px">${yuan(ar.recorded_paid, 2)} / ${yuan(ar.reversed_amount, 2)}</div><div class="s">已收 − 应收 = 余额</div></div>
          <div class="recon-node" style="${Number(ar.balance) > 0 ? 'background:#fff8ec;border-color:#f7e0b8' : ''}"><div class="k">应收余额</div><div class="v" style="font-size:15px">${yuan(ar.balance, 2)}</div><div class="s">${Number(ar.balance) > 0 ? '待回款' : '已结清'}</div></div>
        </div>` : `<div class="notice warn" style="margin-top:10px;padding:8px 11px">${icon('alert', 14)}<div>未查询到该订单的应收记录。</div></div>`}
        ${(c.returns || []).length ? `<div class="sample-cat" style="margin-top:12px">${icon('layers', 12)} 退货记录（${c.returns.length} 条）</div>
          <div class="table-wrap"><table class="tbl"><thead><tr><th>退货单号</th><th>状态</th><th class="num">退款金额</th><th>原因</th><th>提交时间</th><th>退款完成</th></tr></thead><tbody>
          ${c.returns.map((r) => `<tr><td class="strong" style="font-family:Consolas,monospace;font-size:11.4px">${esc(r.return_no)}</td><td>${badge(({ refunded: '已退款', received: '已收货', authorized: '审核通过', cancelled: '已取消', created: '已提交' })[r.state] || r.state, r.state === 'refunded' ? 'b-success' : r.state === 'cancelled' ? 'b-neutral' : 'b-warning')}</td><td class="num">${esc(r.refund_amount)} ${esc(r.currency || '')}</td><td class="tiny muted">${esc((r.reason || '').slice(0, 30))}</td><td class="tiny">${esc(String(r.created_at || '').slice(0, 16))}</td><td class="tiny">${esc(String(r.refunded_at || '—').slice(0, 16))}</td></tr>`).join('')}</tbody></table></div>` : ''}
        ${(c.invoices || []).length ? `<div class="tiny muted" style="margin-top:8px">关联商业发票：${c.invoices.map((i) => esc(i.invoice_no) + '（' + esc(i.status) + '，' + esc(i.amount) + '）').join('；')}</div>` : ''}
        <div class="sample-cat" style="margin-top:12px">${icon('shield', 12)} 核对检查点</div>${checksHTML(c.checks)}`;
    } else {
      const p = c.po || {}; const ap = c.ap;
      const items = (p.items || []).map((i) => `${esc(i.sku || i.product_name)} ×${i.quantity}（${yuan(i.price, 2)}）`).join('、');
      body = `<div class="kv-grid" style="margin-top:10px">
          <div class="kv"><div class="k">采购单状态</div><div class="v" style="font-size:13.5px">${esc(p.status_text)} <small>${esc(p.supplier_name || '—')}</small></div></div>
          <div class="kv"><div class="k">采购金额</div><div class="v" style="font-size:14px">${esc(p.amount)} ${esc(p.purchase_currency || '')} <small>${esc(p.warehouse_name || '')}</small></div></div>
          <div class="kv"><div class="k">采购明细</div><div class="v" style="font-size:12.4px;font-weight:600">${items || '—'}</div></div>
          <div class="kv"><div class="k">计划到货 / 已收 / 待收</div><div class="v" style="font-size:13px">${esc(p.planned_arrival || '—')} · ${p.received_qty || 0} / ${p.pending_qty || 0}</div></div>
        </div>
        ${isLocal ? `<div class="notice info" style="margin-top:10px;padding:8px 11px">${icon('database', 14)}<div><b>采购单：</b>审批状态：${esc(p.approval_status || '—')}；回执号：${esc(p.erp_po_no || '—')}。</div></div>` : ap ? `<div class="sample-cat" style="margin-top:12px">${icon('ledger', 12)} 应付记录</div><div class="recon-strip">
          <div class="recon-node"><div class="k">应付订单额</div><div class="v" style="font-size:15px">${yuan(ap.ordered_amount, 2)}</div><div class="s">${esc(ap.currency)} · ${esc(ap.order_status)}</div></div>
          <div class="recon-node"><div class="k">应付金额</div><div class="v" style="font-size:15px">${ap.due_amount == null ? '—' : yuan(ap.due_amount, 2)}</div><div class="s">凭证 ${ap.evidence_status === 'verified' ? '已验证' : '历史未验证'}</div></div>
          <div class="recon-node"><div class="k">已付 / 冲销</div><div class="v" style="font-size:15px">${ap.recorded_paid == null ? '—' : yuan(ap.recorded_paid, 2)} / ${yuan(ap.reversed_amount, 2)}</div><div class="s">${ap.balance == null ? '无余额明细' : '余额 = 应付 − 已付'}</div></div>
          <div class="recon-node"><div class="k">应付余额</div><div class="v" style="font-size:15px">${ap.balance == null ? '—' : yuan(ap.balance, 2)}</div><div class="s">${ap.balance && Number(ap.balance) > 0 ? '仍有应付' : '无余额/未提供'}</div></div>
        </div>` : `<div class="notice warn" style="margin-top:10px;padding:8px 11px">${icon('alert', 14)}<div>未查询到该采购单的应付记录。</div></div>`}
        <div class="sample-cat" style="margin-top:12px">${icon('shield', 12)} 核对检查点</div>${checksHTML(c.checks)}`;
    }
    const issues = (c.anomalies || []).map((a) => `<div class="issue neg">${icon('alert', 14)}<div><b>${esc(a.name)}</b>　${esc(a.detail)}</div></div>`).join('');
    return `<div class="mt-16" style="border-top:1px dashed var(--line);padding-top:14px">
      <div class="flex between flex-wrap" style="margin-bottom:8px"><div class="flex">${badge(c.status_label, statusBadgeCls, ic)}<span class="strong" style="font-family:Consolas,monospace">${esc(c.order_no || '')}</span>${badge(c.kind === 'sales' ? '销售订单' : (isLocal ? '采购单（未写入 ERP）' : '采购单'), 'b-neutral')}</div><span class="tiny faint">${esc(c.summary_text || '')}</span></div>
      ${body}
      ${issues ? `<div class="issue-list" style="margin-top:12px">${issues}</div>` : ''}
      <div class="notice ${cls}" style="margin-top:12px">${icon(isAnomaly ? 'alert' : 'check', 15)}<div><b>核对结论：</b>${esc(c.summary_text || '')}${c.suggestion ? `<br><b>建议：</b>${esc(c.suggestion)}` : ''}</div></div>
    </div>`;
  }
})();
