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
    const body = Array.isArray(rows) ? rows.join('') : String(rows == null ? '' : rows);
    if (!body) return `<div class="empty" style="padding:16px">${esc(emptyText || '暂无数据')}</div>`;
    return `<div class="table-wrap"><table class="tbl"><thead><tr>${headers.map((h) => `<th>${h}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>`;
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
      });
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
  // 5. 利润与对账（V1.2 FR-042~056：利润桥 · 汇率 · 多 SKU · 对账差异 · 证据解释 · 退款/回刷）
  // =====================================================================
  const DEFAULT_BRIDGE = { gross_sales: 1000, discount: 50, refund: 100, cogs_usd: 200, platform_fee: 120, fulfillment_fee: 80, ad_fee: 150 };
  const DEFAULT_ORDERS = [{ order_no: 'O-1', transaction_type: 'sale', currency: 'USD', period: '2026-09', expected_amount: 1000, record_id: 'ORD-1', sign_semantics: '收' }];
  const DEFAULT_SETTLEMENTS = [{ order_no: 'O-1', transaction_type: 'sale', currency: 'USD', period: '2026-09', actual_amount: 950, record_id: 'STL-1', sign_semantics: '收' }];

  Pages.finance = async function renderFinance() {
    const view = $('#view'); const tk = token();
    view.innerHTML = loadingHTML('正在准备利润与对账工具…');
    try {
      if (!State.finance.lastBridge) {
        const res = await callAgent('finance', 'profit_bridge', DEFAULT_BRIDGE);
        State.finance.lastBridge = res.data;
      }
      if (!State.finance.calibers) {
        const res = await callAgent('finance', 'calibers', {});
        State.finance.calibers = res.data;
      }
    } catch (e) { if (alive(tk)) view.innerHTML = errorHTML(e.message); return; }
    if (!alive(tk)) return;
    drawFinance();
  };

  function finTabs(tab) {
    return [['caliber', '① 口径核对', 'file'], ['sku', '② 利润桥', 'layers'], ['settle', '③ 对账匹配', 'ledger'],
            ['diff', '④ 差异表', 'alert'], ['explain', '⑤ 证据化解释', 'shield']].map(([k, label, ic]) =>
      `<button class="tab ${tab === k ? 'active' : ''}" data-fin-tab="${k}">${icon(ic, 15)}${label}</button>`).join('');
  }

  function finFlowHTML(tab) {
    const steps = [['caliber', '口径核对'], ['sku', '利润桥'], ['settle', '对账匹配'], ['diff', '差异表'], ['explain', '证据化解释']];
    return `<div class="card" style="padding:10px 16px">
      <div class="flex flex-wrap" style="gap:6px;align-items:center">
        <span class="badge b-info">${icon('database', 12)}输入：订单 / 结算 / 汇率</span>
        ${icon('chevronRight', 13)}
        ${steps.map(([k, label], i) => `<button class="btn ${tab === k ? 'btn-primary' : 'btn-ghost'} btn-sm" data-fin-tab="${k}">${i + 1}. ${label}</button>${i < steps.length - 1 ? icon('chevronRight', 13) : ''}`).join('')}
        <span class="tiny faint" style="margin-left:auto">差异表可回溯+排序 · 证据化解释经财务确认后成结论</span>
      </div>
    </div>`;
  }

  function finKv(k, v) { return `<div class="kv"><div class="k">${esc(k)}</div><div class="v">${v == null || v === '' ? '—' : v}</div></div>`; }
  function finInputField(label, id, opts = {}) {
    const type = opts.type || 'number';
    const val = opts.value == null ? '' : ` value="${esc(opts.value)}"`;
    const ph = opts.placeholder ? ` placeholder="${esc(opts.placeholder)}"` : '';
    return `<div class="field" style="margin-bottom:0"><label>${esc(label)}</label><input class="input" id="${id}" type="${type}"${val}${ph}></div>`;
  }
  function finSelectField(label, id, options, selected) {
    const opts = options.map((x) => `<option ${x === selected ? 'selected' : ''}>${esc(x)}</option>`).join('');
    return `<div class="field" style="margin-bottom:0"><label>${esc(label)}</label><select class="select" id="${id}">${opts}</select></div>`;
  }

  function drawFinance() {
    const view = $('#view'); if (!view) return;
    const tab = State.finance.tab || 'caliber';
    const content = tab === 'caliber' ? finCaliberHTML()
      : tab === 'sku' ? (finSkuBridgeHTML() + finBridgeHTML())
      : tab === 'settle' ? (finSettleHTML() + finManualReconHTML())
      : tab === 'diff' ? finDiffHTML() : finExplainHTML();
    view.innerHTML = `
      ${pageHead('利润与对账 Agent', '业务流程：输入订单 / 结算 / 汇率 → 口径核对 → 利润桥 → 对账匹配 → 差异表（可回溯 + 排序） → 证据化解释（财务确认后成结论）。', `<span class="badge b-warning">${icon('info', 12)}差异定位 · 处理建议</span>`)}
      ${finFlowHTML(tab)}
      <div id="fin-tab-content">${content}</div>`;
    if (tab === 'sku') finRenderBridge(State.finance.lastBridge);
    view.onclick = (e) => {
      const tb = e.target.closest('[data-fin-tab]');
      if (tb) { State.finance.tab = tb.dataset.finTab; drawFinance(); return; }
      if (e.target.closest('[data-fin-sku-run]')) { finRunSkuBridge(); return; }
      if (e.target.closest('[data-fin-settle-run]')) { finRunSettlement(); return; }
      if (e.target.closest('[data-fin-bridge]')) { finRunBridge(); return; }
      if (e.target.closest('[data-fin-multi]')) { finRunMulti(); return; }
      if (e.target.closest('[data-fin-recon]')) { finRunRecon(); return; }
      if (e.target.closest('[data-fin-recon-reset]')) { finResetReconInputs(); return; }
      if (e.target.closest('[data-fin-add-order]')) { finAddReconRow('order'); return; }
      if (e.target.closest('[data-fin-add-settle]')) { finAddReconRow('settlement'); return; }
      const delReconRow = e.target.closest('[data-fin-del-row]');
      if (delReconRow) { const tr = delReconRow.closest('tr'); if (tr) tr.remove(); return; }
      if (e.target.closest('[data-fin-dispute]')) { finRunDispute(); return; }
      if (e.target.closest('[data-fin-explain]')) { finRunExplain(); return; }
      if (e.target.closest('[data-fin-review]')) { finRunReview(); return; }
      if (e.target.closest('[data-fin-fx]')) { finRunFx(); return; }
      if (e.target.closest('[data-fin-refund]')) { finRunRefund(); return; }
    };
  }

  function finCaliberHTML() {
    return `
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('file', 16)}四类口径与扣费范围表</div><div class="card-sub">先核口径：订单额 / 净实收 / 贡献利润 / 结算定义与证据来源；同一「利润」必须附扣费范围表，未知项不按 0 处理</div></div></div>
        <div class="card-body">${calibersTableHTML(State.finance.calibers)}</div>
      </div>
      ${finToolsHTML()}`;
  }

  function finScopeBadge(v) {
    if (!v) return '—';
    const cls = v === '已扣' || v === '已扣（合并）' ? 'b-success' : v.includes('未知') ? 'b-warning' : 'b-neutral';
    return badge(v, cls);
  }

  function finDiffCardHTML(x, i) {
    const diff = Number(x.difference || 0);
    const diffCls = diff > 0 ? 'fin-negative' : diff < 0 ? 'fin-positive' : '';
    const ar = x.ar || null;
    const feeVer = x.fee_rate_version || '缺失';
    return `<div class="card" style="box-shadow:none;border-color:var(--line)">
      <div class="card-body" style="padding:12px 14px">
        <div class="flex between flex-wrap" style="gap:8px;align-items:flex-start">
          <div class="flex flex-wrap" style="gap:6px">
            <span class="badge b-neutral">#${i + 1}</span>
            <span class="strong" style="font-family:Consolas,monospace;font-size:12px">${esc(x.source_order_no || '—')}</span>
            ${badge(`${x.transaction_type || '—'} · ${x.currency || '—'} · ${x.period || '—'}`, 'b-info')}
            ${badge(x.category === 'confirmed' ? '已证实' : (x.category === 'hypothesis' ? '假设（待核实）' : esc(x.category || '—')), x.category === 'confirmed' ? 'b-success' : 'b-warning')}
            ${badge('费率版本 ' + feeVer, feeVer !== '缺失' ? 'b-success' : 'b-warning')}
            ${x.row_expansion_flag ? badge('行膨胀明细', 'b-warning') : ''}
          </div>
          <div class="strong ${diffCls}" style="font-size:17px">${diff > 0 ? '+' : ''}${num(diff, 2)} <small class="tiny muted">${esc(x.unit || '')}</small></div>
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px;margin-top:10px">
          ${finKv('预期', num(x.expected, 2))}
          ${finKv('实际', num(x.actual, 2))}
          ${finKv('原记录 ID', esc(x.source_record_id || '—'))}
          ${finKv('影响规模', num(x.impact_scale, 2))}
          ${finKv('解决期限', esc(x.resolution_deadline || '—'))}
        </div>
        <div class="tiny" style="margin-top:10px;display:grid;gap:4px;line-height:1.7">
          <div><b>已证实原因：</b>${esc(x.confirmed_cause || '—')}</div>
          <div><b>待验证假设：</b>${esc(x.hypothesis || '—')}</div>
          <div><b>下一步取证：</b>${esc((x.next_evidence || []).join('；') || '—')}</div>
          ${ar ? `<div><b>应收字段：</b>recorded_paid=${ar.recorded_paid == null ? '待核实' : num(ar.recorded_paid, 2)} · reversed_amount=${ar.reversed_amount == null ? '待核实' : num(ar.reversed_amount, 2)} · balance=${ar.balance == null ? '待核实' : num(ar.balance, 2)} · evidence_status=${esc(ar.evidence_status || '—')}</div>` : ''}
          <div class="faint">证据来源：${esc(x.evidence_source || '—')}${x.sign_semantics ? '　·　符号语义：' + esc(x.sign_semantics) : ''}</div>
        </div>
      </div>
    </div>`;
  }

  function finDiffHTML() {
    const lr = State.finance.lastRecon;
    if (!lr || !lr.data) {
      return `<div class="card mt-16"><div class="card-body">
        <div class="empty" style="padding:30px">尚未生成差异表。请先在「③ 对账匹配」执行结算对账或手工明细对账，差异将在此按金额影响排序展示（可回溯至原单号与原记录 ID）。</div>
        <div class="flex" style="justify-content:center"><button class="btn btn-primary btn-sm" data-fin-tab="settle">${icon('ledger', 14)}前往对账匹配</button></div>
      </div></div>`;
    }
    const d = lr.data || {};
    const diffs = (d.diffs || []).slice().sort((a, b) => Math.abs(Number(b.impact_scale != null ? b.impact_scale : b.difference || 0)) - Math.abs(Number(a.impact_scale != null ? a.impact_scale : a.difference || 0)));
    State.finance.lastDiffs = diffs;
    const cards = diffs.map((x, i) => finDiffCardHTML(x, i)).join('');
    const pending = (d.pending_review || []).length;
    const unmatched = ((d.unmatched_expected || []).length) + ((d.unmatched_actual || []).length) + ((d.unmatched || []).length);
    const refunds = (d.refund_orders || []).length;
    const missing = (d.missing_economics || []).length;
    return `<div class="card mt-16">
      <div class="card-head"><div><div class="card-title">${icon('alert', 16)}差异表（可回溯 + 排序）</div>
        <div class="card-sub">${lr.type === 'settlement' ? '来源：结算对账（订单毛额 vs ERP 应收）' : '来源：手工明细对账（订单 vs 结算）'}· 按金额影响（影响规模）降序、再按可行动性排序 · 每条含原单号 / 原记录 ID / 预期 / 实际 / 差额 / 单位 / 费率版本 / 证据来源 / 待验证假设 / 下一步取证</div></div>
        <button class="btn btn-ghost btn-sm" data-fin-tab="settle">${icon('refresh', 13)}重新对账</button>
      </div>
      <div class="card-body">
        <div class="flex flex-wrap" style="gap:6px">
          ${badge('差异 ' + diffs.length + ' 条', diffs.length ? 'b-warning' : 'b-success')}
          ${d.confirmed_count != null ? badge('已对平 ' + num(d.confirmed_count || 0), 'b-success') : ''}
          ${badge('待核实 ' + pending, pending ? 'b-warning' : 'b-neutral')}
          ${badge('未匹配 ' + unmatched, unmatched ? 'b-warning' : 'b-neutral')}
          ${refunds ? badge('退款单分流 ' + refunds, 'b-neutral') : ''}
          ${missing ? badge('缺 economics ' + missing, 'b-warning') : ''}
        </div>
        <div class="tiny faint" style="margin-top:6px">${esc(d.sign_convention || '差异 = 预期 − 实际（正 = 应收少记，负 = 应收多记）')}；按金额影响排序，缺费率版本只标差异不认定平台收费错误。</div>
        <div class="sample-cat" style="margin-top:14px">差异明细</div>
        ${diffs.length ? `<div style="display:grid;gap:10px">${cards}</div>` : '<div class="empty" style="padding:16px">本次对账没有金额差异（待核实/未匹配项请回对账匹配查看）</div>'}
        ${diffs.length ? `<div class="flex" style="margin-top:12px;gap:8px"><button class="btn btn-primary btn-sm" data-fin-dispute>${icon('file', 14)}生成争议证据清单</button><button class="btn btn-soft btn-sm" data-fin-tab="explain">${icon('spark', 14)}下一步：证据化解释</button></div>` : ''}
        <div id="fin-dispute-result" class="mt-12"></div>
      </div>
    </div>`;
  }

  function finSkuBridgeHTML() {
    return `
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('layers', 16)}SKU 利润桥（ERP economics）</div><div class="card-sub">按 SKU + 时间区间读取 sales-orders.economics：标价（已含折扣）− 退款 = 净销售；净销售 − 费（平台费+履约费合并）− 成本（CNY ÷ 该单历史汇率）− 广告费 = 贡献利润；缺失/未知不按 0 处理</div></div></div>
        <div class="card-body">
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px">
            ${finInputField('SKU', 'skb-sku', { type: 'text', value: 'TEE-RD-XL' })}
            ${finInputField('开始日期', 'skb-from', { type: 'date', value: '2026-09-01' })}
            ${finInputField('结束日期', 'skb-to', { type: 'date', value: '2026-09-30' })}
            ${finInputField('店铺（可选）', 'skb-store', { type: 'text', placeholder: '如 MIMI Apparel US' })}
            ${finInputField('广告费（可选，店铺级）', 'skb-adfee', { type: 'number', placeholder: '留空=自动尝试店铺级/未知' })}
          </div>
          <div class="flex flex-wrap" style="gap:8px;margin-top:12px;align-items:center">
            <button class="btn btn-primary btn-sm" data-fin-sku-run>${icon('spark', 14)}计算 SKU 利润桥</button>
            <span class="tiny faint">缺失 economics / 汇率的订单会单独列出且不按 0 计入；广告费为店铺/活动级，未分摊时标记未知</span>
          </div>
          <div id="fin-sku-result" class="mt-12"></div>
        </div>
      </div>`;
  }

  async function finRunSkuBridge() {
    const box = $('#fin-sku-result'); if (!box) return;
    const v = (id) => { const el = $('#' + id); return el ? el.value.trim() : ''; };
    const sku = v('skb-sku');
    if (!sku) { toast('请输入 SKU', 'error'); return; }
    const payload = { sku };
    const from = v('skb-from'); const to = v('skb-to');
    if (!from || !to) { toast('请选择开始日期和结束日期', 'error'); return; }
    if (from > to) { toast('开始日期不能晚于结束日期', 'error'); return; }
    payload.date_from = from; payload.date_to = to;
    if (v('skb-store')) payload.store_name = v('skb-store');
    if (v('skb-adfee')) payload.ad_fee = Number(v('skb-adfee'));
    box.innerHTML = `<div class="loading-block" style="padding:14px"><div class="spinner sm"></div><span>正在读取 economics 并汇总利润桥…</span></div>`;
    try {
      const r = await callAgent('finance', 'sku_profit_bridge', payload);
      box.innerHTML = finSkuResultHTML(r.data || {});
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }

  function finSkuResultHTML(d) {
    if (!d) return '';
    if (d.status === 'STOPPED') {
      return `<div class="notice warn">${icon('alert', 15)}<div><b>已停止：</b>${esc(d.stop_reason || '无法计算')}
        ${(d.missing_orders || []).length ? `<br><span class="tiny">缺失示例：${esc((d.missing_orders || []).slice(0, 3).map((x) => x.order_sn + '（' + x.reason + '）').join('；'))}</span>` : ''}</div></div>`;
    }
    const scope = d.deduction_scope || {};
    const rows = (d.bridge || []).map((x) => {
      const item = String(x.item || '');
      const key = item.includes('退款') ? '退款' : item.includes('费（') ? '平台费' : item.includes('商品成本') ? '商品成本' : item.includes('广告费') ? '广告费' : null;
      const sc = key ? scope[key] : null;
      const amt = Number(x.amount || 0);
      return `<tr><td>${esc(item)}</td><td>${sc ? finScopeBadge(sc) : '<span class="muted">—</span>'}</td><td class="num"><span class="${amt < 0 ? 'fin-negative' : item.includes('贡献利润') ? 'fin-positive' : ''}">${profitUSD(amt)}</span></td><td class="tiny muted">${esc(x.note || '—')}</td></tr>`;
    });
    const missing = d.missing_orders || [];
    const missingBox = missing.length ? `<div class="notice warn" style="margin-top:10px">${icon('alert', 15)}<div><b>缺失 economics / 汇率订单 ${d.missing_count} 笔（未按 0 计入）：</b>${missing.slice(0, 8).map((x) => `<div>${esc(x.order_sn)} — ${esc((x.missing_fields || []).join('、') || x.reason)}</div>`).join('')}${missing.length > 8 ? '<div>…</div>' : ''}</div></div>` : '';
    const viol = d.settlement_identity_violations || [];
    const violBox = viol.length ? `<div class="notice warn" style="margin-top:10px">${icon('alert', 15)}<div><b>settlement 恒等式不符 ${viol.length} 笔（settlement ≠ gross − fee − refund）：</b>${viol.slice(0, 5).map((x) => `<div>${esc(x.order_sn)}：settlement=${esc(x.settlement_cents)}，应为 ${esc(x.expected)}（差 ${esc(x.diff)}）</div>`).join('')}</div></div>` : '';
    const detailRows = (d.order_details || []).slice(0, 100).map((x) => `<tr>
      <td class="tiny" style="font-family:Consolas,monospace">${esc(x.order_sn)}</td>
      <td class="tiny">${esc(String(x.order_time || '').slice(0, 16))}</td>
      <td class="num">${num(x.gross_sales, 2)}</td><td class="num">${num(x.fee, 2)}</td><td class="num">${num(x.refund, 2)}</td>
      <td class="num">${num(x.cogs_usd, 2)}</td><td class="num">${num(x.net_sales, 2)}</td><td class="num">${num(x.pre_ad_profit, 2)}</td>
      <td class="num tiny">${esc(x.fx_rate)}</td><td class="num">${num(x.settlement_cents, 2)}</td>
      <td>${badge(x.settlement_identity_ok ? '✓' : '✗', x.settlement_identity_ok ? 'b-success' : 'b-warning')}</td>
    </tr>`);
    return `<div class="flex flex-wrap" style="gap:6px">
        ${badge(`订单 ${d.checked_orders} 笔`, 'b-info')}
        ${badge(d.incomplete ? `缺失 economics ${d.missing_count} 笔` : 'economics 完整', d.incomplete ? 'b-warning' : 'b-success')}
        ${badge('广告费：' + (d.ad_fee_status || '—'), d.ad_fee_status && d.ad_fee_status.includes('已扣') ? 'b-success' : 'b-warning')}
        ${badge(d.profit_complete ? '完整利润口径' : '非完整利润（含未知/未分摊）', d.profit_complete ? 'b-success' : 'b-warning')}
        ${badge(`时间区间 ${esc(d.date_from || '—')} ~ ${esc(d.date_to || '—')}`, 'b-neutral')}
      </div>
      <div class="stat-strip fin-profit-summary mt-12">
        <div class="stat"><div class="k">净销售</div><div class="v">${profitUSD(d.net_sales)}</div></div>
        <div class="stat fin-profit-main"><div class="k">贡献利润${d.profit_complete ? '' : '（未扣未分摊广告费）'}</div><div class="v ${Number(d.contribution_profit) < 0 ? 'fin-negative' : 'fin-positive'}">${profitUSD(d.contribution_profit)}</div></div>
        <div class="stat"><div class="k">贡献率</div><div class="v">${d.contribution_rate == null ? '—' : num(d.contribution_rate, 2) + '%'}</div></div>
        <div class="stat"><div class="k">标价 / 退款 / 合并费</div><div class="v" style="font-size:12.5px">${profitUSD(d.gross_sales)} − ${profitUSD(d.refund)} − ${profitUSD(d.fee)}</div></div>
      </div>
      <div class="fin-result-table">${tableHTML(['利润明细', '扣费范围', '金额（USD/原币）', '说明'], rows)}</div>
      <div class="tiny faint" style="margin-top:6px">${esc(d.evidence_note || '')}${d.ad_fee_basis ? ' · 广告费口径：' + esc(d.ad_fee_basis) : ''} · 汇率：${esc((d.fx_rates || []).join(' / ') || '—')} · 币种：${esc((d.currencies || []).join(' / ') || '—')}</div>
      ${missingBox}${violBox}
      ${detailRows ? `<div class="sample-cat" style="margin-top:14px">逐单明细（最多展示前 100 笔，共 ${d.checked_orders} 笔）</div><div class="table-wrap"><table class="tbl"><thead><tr><th>订单号</th><th>时间</th><th class="num">标价</th><th class="num">费</th><th class="num">退款</th><th class="num">成本</th><th class="num">净销售</th><th class="num">广告前贡献</th><th class="num">汇率</th><th class="num">结算额</th><th>恒等式</th></tr></thead><tbody>${detailRows.join('')}</tbody></table></div>` : ''}`;
  }

  function finSettleHTML() {
    return `
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('ledger', 16)}结算对账（订单毛额 vs ERP 应收）</div><div class="card-sub">匹配键：订单号 + 交易类型 + 币种 + 周期；预期 = sales-orders.economics.gross_cents（毛额），实际 = 应收 due_amount（毛应收）；差异 = 预期 − 实际（正 = 应收少记，负 = 应收多记）；退款单分流；缺失/待核实不按 0 处理</div></div></div>
        <div class="card-body">
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px">
            ${finInputField('开始日期', 'stl-from', { type: 'date', value: '2026-09-01' })}
            ${finInputField('结束日期', 'stl-to', { type: 'date', value: '2026-09-30' })}
            ${finInputField('SKU（可选）', 'stl-sku', { type: 'text', value: 'TEE-RD-XL' })}
            ${finInputField('店铺（可选）', 'stl-store', { type: 'text', placeholder: '如 MIMI Apparel US' })}
            ${finInputField('最多核对订单数', 'stl-max', { type: 'number', value: 20 })}
          </div>
          <details style="margin-top:10px"><summary class="tiny muted" style="cursor:pointer">可选：提供应收/结算记录 JSON 数组（用于识别「有结算无预期」，不填则逐单查询 ERP 应收）</summary>
            <textarea class="input" id="fin-settle-ar" rows="3" style="width:100%;margin-top:6px;font-family:Consolas,monospace;font-size:11.5px" placeholder='例如 [{"order_sn":"O-3","currency":"USD","due_amount":50}]'></textarea>
          </details>
          <div class="flex flex-wrap" style="gap:8px;margin-top:12px;align-items:center">
            <button class="btn btn-primary btn-sm" data-fin-settle-run>${icon('search', 14)}执行结算对账</button>
            <span class="tiny faint">单笔订单按订单号逐单核对应收；差异与未匹配分开列示；对账相符不代表已收款或平台已结算</span>
          </div>
          <div id="fin-settle-result" class="mt-12"></div>
        </div>
      </div>`;
  }

  async function finRunSettlement() {
    const box = $('#fin-settle-result'); if (!box) return;
    const v = (id) => { const el = $('#' + id); return el ? el.value.trim() : ''; };
    const from = v('stl-from'); const to = v('stl-to');
    if (!from || !to) { box.innerHTML = `<div class="notice warn">${icon('alert', 15)}<div>请选择开始日期和结束日期</div></div>`; return; }
    if (from > to) { box.innerHTML = `<div class="notice warn">${icon('alert', 15)}<div>开始日期不能晚于结束日期</div></div>`; return; }
    const payload = { date_from: from, date_to: to };
    if (v('stl-sku')) payload.sku = v('stl-sku');
    if (v('stl-store')) payload.store_name = v('stl-store');
    if (v('stl-max')) payload.max_orders = Number(v('stl-max'));
    const arText = (($('#fin-settle-ar') || {}).value || '').trim();
    if (arText) {
      try {
        const arr = JSON.parse(arText);
        if (!Array.isArray(arr)) throw new Error('必须是 JSON 数组');
        payload.ar_records = arr;
      } catch (e) { box.innerHTML = `<div class="notice warn">${icon('alert', 15)}<div>应收记录不是合法 JSON 数组：${esc(e.message)}</div></div>`; return; }
    }
    box.innerHTML = `<div class="loading-block" style="padding:14px"><div class="spinner sm"></div><span>正在读取订单 economics 并逐单核对 ERP 应收…</span></div>`;
    try {
      const r = await callAgent('finance', 'settlement_reconcile', payload);
      const data = r.data || {};
      State.finance.lastDiffs = data.diffs || [];
      State.finance.lastRecon = { type: 'settlement', data, diffs: data.diffs || [] };
      box.innerHTML = finSettleResultHTML(data);
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }

  function finSettleResultHTML(d) {
    if (!d) return '';
    const diffs = d.diffs || [];
    const diffCards = diffs.map((x, i) => {
      const diffCls = Number(x.difference) > 0 ? 'fin-negative' : 'fin-positive';
      const ar = x.ar || {};
      return `<div class="card" style="box-shadow:none;border-color:var(--line)">
        <div class="card-body" style="padding:12px 14px">
          <div class="flex between flex-wrap" style="gap:8px;align-items:flex-start">
            <div class="flex flex-wrap" style="gap:6px">
              <span class="badge b-neutral">#${i + 1}</span>
              <span class="strong" style="font-family:Consolas,monospace;font-size:12px">${esc(x.source_order_no || '—')}</span>
              ${badge(`${x.transaction_type || '—'} · ${x.currency || '—'} · ${x.period || '—'}`, 'b-info')}
              ${badge(x.category === 'confirmed' ? '已证实' : '假设（待核实）', x.category === 'confirmed' ? 'b-success' : 'b-warning')}
            </div>
            <div class="strong ${diffCls}" style="font-size:17px">${Number(x.difference) > 0 ? '+' : ''}${num(x.difference, 2)} <small class="tiny muted">${esc(x.unit || '')}</small></div>
          </div>
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px;margin-top:10px">
            ${finKv('预期（gross）', num(x.expected, 2))}
            ${finKv('实际（due）', num(x.actual, 2))}
            ${finKv('应收记录 ID', esc(x.source_record_id || '—'))}
            ${finKv('影响规模', num(x.impact_scale, 2))}
            ${finKv('解决期限', esc(x.resolution_deadline || '—'))}
          </div>
          <div class="tiny" style="margin-top:10px;display:grid;gap:4px;line-height:1.7">
            <div><b>待验证假设：</b>${esc(x.hypothesis || '—')}</div>
            <div><b>下一步取证：</b>${esc((x.next_evidence || []).join('；') || '—')}</div>
            <div><b>应收字段：</b>recorded_paid=${ar.recorded_paid == null ? '待核实' : num(ar.recorded_paid, 2)} · reversed_amount=${ar.reversed_amount == null ? '待核实' : num(ar.reversed_amount, 2)} · balance=${ar.balance == null ? '待核实' : num(ar.balance, 2)} · evidence_status=${esc(ar.evidence_status || '—')}</div>
            <div class="faint">证据来源：${esc(x.evidence_source || '—')}</div>
          </div>
        </div>
      </div>`;
    }).join('');
    const pendingRows = (d.pending_review || []).map((x) => `<tr>
      <td class="tiny" style="font-family:Consolas,monospace">${esc(x.order_sn || '—')}</td>
      <td class="num">${x.expected == null ? '—' : num(x.expected, 2)}</td>
      <td class="num">${x.actual == null ? '—' : num(x.actual, 2)}</td>
      <td class="tiny">${esc((x.ar || {}).evidence_status || '—')}</td>
      <td class="tiny muted" style="line-height:1.6">${esc(x.reason || '')}</td>
    </tr>`);
    const pending = pendingRows.length ? `<details class="card" style="margin-top:14px;box-shadow:none;border-color:var(--line)" open><div class="card-body" style="padding:12px 14px">
        <summary class="strong" style="cursor:pointer;font-size:13px">待核实项（${pendingRows.length} 笔，不按 0 处理）</summary>
        <div class="table-wrap" style="margin-top:8px;max-height:340px;overflow:auto"><table class="tbl"><thead><tr><th>订单号</th><th class="num">预期（gross）</th><th class="num">实际（due）</th><th>凭证状态</th><th>待核实原因</th></tr></thead><tbody>${pendingRows.join('')}</tbody></table></div>
      </div></details>` : '';
    const unmatchedExp = (d.unmatched_expected || []).map((x) => `<div>${esc(x.order_sn)}（${esc(x.currency)} ${num(x.expected_amount, 2)}，${esc(x.period)}）— ${esc(x.reason)}</div>`).join('');
    const unmatchedAct = (d.unmatched_actual || []).map((x) => `<div>${esc(x.order_sn)}（${esc(x.currency)} ${x.actual_amount == null ? '金额待核实' : num(x.actual_amount, 2)}）— ${esc(x.reason)}</div>`).join('');
    const refunds = (d.refund_orders || []).map((x) => `<tr>
      <td class="tiny" style="font-family:Consolas,monospace">${esc(x.order_sn)}</td><td class="tiny">${esc(x.period)}</td>
      <td class="num">${num(x.gross_sales, 2)}</td><td class="num">${num(x.refund_expected, 2)}</td>
      <td class="num">${x.reversed_amount_actual == null ? '待核实' : num(x.reversed_amount_actual, 2)}</td>
      <td class="tiny">${esc((x.ar || {}).evidence_status || '—')}</td><td>${badge(x.status || '—', x.status === '已分流核对' ? 'b-info' : 'b-warning')}</td></tr>`).join('');
    const missingList = d.missing_economics || [];
    const allMissing = missingList.length && missingList.length === (d.checked_orders || 0) && !(d.diffs || []).length && !(d.pending_review || []).length;
    const missingRows = missingList.slice(0, 100).map((x) => `<tr>
      <td class="tiny" style="font-family:Consolas,monospace">${esc(x.order_sn || '—')}</td>
      <td class="tiny">${esc(x.period || '—')}</td><td class="tiny">${esc(x.currency || '—')}</td>
      <td class="tiny muted">${esc(x.reason || '')}</td></tr>`);
    const missingEcon = missingList.length ? `<div class="notice warn" style="margin-top:10px">${icon('alert', 15)}<div>
        <b>${allMissing ? `本次抽取的 ${missingList.length} 笔订单均缺少 economics` : `缺 economics（阻断预期计算、不按 0）：${missingList.length} 笔`}</b>
        ${allMissing ? '<br><span class="tiny">该时间区间/筛选条件下暂无可用于对账的 economics 订单；可切换时间区间（如 2026-09）或填写有 economics 的 SKU 后重试，缺失订单未按 0 计算预期。</span>' : ''}
        <details style="margin-top:6px"><summary class="tiny" style="cursor:pointer">查看缺失订单明细（最多展示前 100 笔）</summary>
          <div class="table-wrap" style="margin-top:6px;max-height:280px;overflow:auto"><table class="tbl"><thead><tr><th>订单号</th><th>周期</th><th>币种</th><th>原因</th></tr></thead><tbody>${missingRows.join('')}</tbody></table></div>
        </details></div></div>` : '';
    const viol = (d.settlement_identity_violations || []).map((x) => `<div>${esc(x.order_sn)}：settlement=${esc(x.settlement)}，应为 ${esc(x.expected_settlement)}</div>`).join('');
    return `<div class="flex flex-wrap" style="gap:6px">
        ${badge(`时间区间 ${esc(d.date_from || '—')} ~ ${esc(d.date_to || '—')}`, 'b-neutral')}
        ${badge('核对订单 ' + num(d.checked_orders || 0), 'b-info')}
        ${badge('对平 ' + num(d.matched_count || 0), 'b-success')}
        ${badge('差异 ' + diffs.length, diffs.length ? 'b-warning' : 'b-success')}
        ${badge('有预期无结算 ' + ((d.unmatched_expected || []).length), (d.unmatched_expected || []).length ? 'b-warning' : 'b-neutral')}
        ${badge('有结算无预期 ' + ((d.unmatched_actual || []).length), (d.unmatched_actual || []).length ? 'b-warning' : 'b-neutral')}
        ${badge('退款单分流 ' + ((d.refund_orders || []).length), 'b-neutral')}
        ${badge('行膨胀 ' + ((d.row_expansion || []).length), (d.row_expansion || []).length ? 'b-warning' : 'b-neutral')}
        ${badge('待核实 ' + ((d.pending_review || []).length), (d.pending_review || []).length ? 'b-warning' : 'b-neutral')}
        ${badge('本次缺 economics ' + ((d.missing_economics || []).length), (d.missing_economics || []).length ? 'b-warning' : 'b-neutral')}
        ${d.scanned_missing_economics ? badge('扫描范围内缺 economics ' + d.scanned_missing_economics + ' 笔', 'b-neutral') : ''}
        ${d.truncated ? badge('已截断（最多 ' + d.max_orders + ' 单）', 'b-warning') : ''}
      </div>
      <div class="tiny faint" style="margin-top:6px">${esc(d.note || '')}</div>
      ${unmatchedExp ? `<div class="notice warn" style="margin-top:10px">${icon('alert', 15)}<div><b>有预期无结算（unmatched_expected）：</b>${unmatchedExp}</div></div>` : ''}
      ${unmatchedAct ? `<div class="notice warn" style="margin-top:10px">${icon('alert', 15)}<div><b>有结算无预期（unmatched_actual）：</b>${unmatchedAct}</div></div>` : ''}
      ${missingEcon}
      ${viol ? `<div class="notice warn" style="margin-top:10px">${icon('alert', 15)}<div><b>settlement 恒等式不符：</b>${viol}</div></div>` : ''}
      ${(d.row_expansion || []).length ? `<div class="notice warn" style="margin-top:10px">${icon('alert', 15)}<div><b>行膨胀（一单多条应收记录，需按明细核对）：</b>${d.row_expansion.map((x) => `<div>${esc(x.order_sn)}：应收 ${x.ar_rows} 条 — ${esc(x.note || '')}</div>`).join('')}</div></div>` : ''}
      <div class="sample-cat" style="margin-top:14px">差异明细（按金额影响从大到小）</div>
      ${diffs.length ? `<div style="display:grid;gap:10px">${diffCards}</div>` : '<div class="empty" style="padding:16px">本次核对没有金额差异</div>'}
      ${refunds ? `<div class="sample-cat" style="margin-top:14px">退款单（已从主对账分流）</div><div class="table-wrap"><table class="tbl"><thead><tr><th>订单号</th><th>周期</th><th class="num">标价</th><th class="num">预期退款</th><th class="num">应收冲减</th><th>凭证状态</th><th>状态</th></tr></thead><tbody>${refunds}</tbody></table></div>` : ''}
      ${pending}
      ${(d.missing_examples || []).length ? `<details style="margin-top:10px"><summary class="tiny muted" style="cursor:pointer">扫描范围内缺少 economics 的订单示例（${d.scanned_missing_economics} 笔，未按 0 计算预期）</summary><div class="tiny muted" style="margin-top:6px;line-height:1.8">${d.missing_examples.map((x) => `<div>${esc(x.order_sn)} — ${esc(x.reason)}</div>`).join('')}</div></details>` : ''}
      ${d.unmatched_actual_note ? `<div class="tiny faint" style="margin-top:8px">${esc(d.unmatched_actual_note)}</div>` : ''}
      <div class="flex" style="margin-top:10px;gap:8px"><button class="btn btn-soft btn-sm" data-fin-tab="diff">${icon('alert', 14)}下一步：查看差异表 →</button></div>`;
  }

  function calibersTableHTML(c) {
    const items = (c && c.items) || [];
    if (!items.length) return '<div class="empty" style="padding:14px">暂无口径定义</div>';
    const keys = ['折扣', '退款', '商品成本', '平台费', '履约费', '广告费'];
    const scopeCell = (v) => {
      if (!v) return '<td class="tiny muted">—</td>';
      const cls = v === '已扣' ? 'b-success' : (v.includes('未知') || v.includes('可能') || v.includes('视')) ? 'b-warning' : 'b-neutral';
      return `<td class="tiny">${badge(v, cls)}</td>`;
    };
    const rows = items.map((it) => `<tr>
      <td class="strong">${esc(it.caliber)}</td>
      <td class="tiny muted" style="min-width:180px;line-height:1.65">${esc(it.definition)}</td>
      ${keys.map((k) => scopeCell((it.deduction_scope || {})[k])).join('')}
      <td class="tiny muted" style="min-width:160px">${esc(it.evidence_source || '—')}</td></tr>`);
    return tableHTML(['口径', '定义', ...keys, '证据来源'], rows);
  }

  function finBridgeHTML() {
    return `
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('layers', 16)}利润桥与扣费范围</div><div class="card-sub">净销售 = 标价 − 折扣 − 退款；贡献利润 = 净销售 − 成本 − 平台费 − 履约费 − 广告费；关键成本缺失或缺汇率即停止认定</div></div></div>
        <div class="card-body">
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(108px,1fr));gap:10px">
            ${finInputField('标价（USD）', 'pb-gross', { value: 1000 })}
            ${finInputField('折扣', 'pb-discount', { value: 50 })}
            ${finInputField('退款', 'pb-refund', { value: 100 })}
            ${finInputField('成本 USD', 'pb-cogs', { value: 200 })}
            ${finInputField('平台费', 'pb-platform', { value: 120 })}
            ${finInputField('履约费', 'pb-fulfill', { value: 80 })}
            ${finInputField('广告费', 'pb-ad', { value: 150 })}
          </div>
          <div class="flex flex-wrap" style="gap:8px;margin-top:12px">
            <button class="btn btn-primary btn-sm" data-fin-bridge>${icon('spark', 14)}计算利润桥</button>
          </div>
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-top:12px">
            ${finInputField('成本 CNY（可选）', 'pb-cost-cny', { placeholder: '留空用上方 USD 成本' })}
            ${finInputField('汇率（1 USD = ? CNY）', 'pb-fx-rate', { value: 7 })}
            ${finInputField('汇率日期', 'pb-fx-date', { type: 'date', value: '2026-09-18' })}
            ${finInputField('汇率来源', 'pb-fx-source', { type: 'text', value: 'ERP' })}
          </div>
          <div id="fin-bridge-result" class="mt-12"></div>
        </div>
      </div>
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('layers', 16)}多 SKU 利润率合计</div><div class="card-sub">先汇总金额再算比率：合计贡献率 = Σ贡献利润 ÷ Σ净销售，不对各 SKU 利润率取算术平均</div></div></div>
        <div class="card-body">
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px">
            ${finInputField('SKU A 净销售', 'ms-a-net', { value: 100 })}
            ${finInputField('SKU A 贡献利润', 'ms-a-profit', { value: 10 })}
            ${finInputField('SKU B 净销售', 'ms-b-net', { value: 1000 })}
            ${finInputField('SKU B 贡献利润', 'ms-b-profit', { value: 900 })}
          </div>
          <div class="flex flex-wrap" style="gap:8px;margin-top:12px">
            <button class="btn btn-primary btn-sm" data-fin-multi>${icon('spark', 14)}计算合计</button>
          </div>
          <div id="fin-multi-result" class="mt-12"></div>
        </div>
      </div>
    `;
  }

  function finReconRowHTML(kind, row = {}) {
    const amountField = kind === 'order' ? 'expected_amount' : 'actual_amount';
    const amount = row[amountField];
    const inp = (field, val, ph = '') => `<input class="input" data-f="${field}" value="${esc(val == null ? '' : val)}" placeholder="${esc(ph)}" style="padding:6px 8px;font-size:12px;min-width:70px">`;
    return `<tr data-recon-row="${kind}">
      <td>${inp('order_no', row.order_no, '如 O-1')}</td>
      <td>${inp('transaction_type', row.transaction_type, 'sale / refund')}</td>
      <td>${inp('currency', row.currency, 'USD')}</td>
      <td>${inp('period', row.period, '2026-09')}</td>
      <td><input class="input" data-f="${amountField}" type="number" step="0.01" value="${amount == null ? '' : esc(amount)}" placeholder="0.00" style="padding:6px 8px;font-size:12px;min-width:88px;text-align:right"></td>
      <td>${inp('record_id', row.record_id, '如 ORD-1')}</td>
      <td>${inp('detail_key', row.detail_key, '行膨胀时必填，如 L1')}</td>
      <td><select class="select" data-f="sign_semantics" style="padding:6px 8px;font-size:12px"><option value="" ${!row.sign_semantics ? 'selected' : ''}>—</option><option value="收" ${row.sign_semantics === '收' ? 'selected' : ''}>收</option><option value="扣" ${row.sign_semantics === '扣' ? 'selected' : ''}>扣</option></select></td>
      <td class="nowrap"><button type="button" class="btn btn-ghost btn-sm" data-fin-del-row title="删除该行">${icon('x', 12)}</button></td>
    </tr>`;
  }

  function finAddReconRow(kind) {
    const tbody = $(kind === 'order' ? '#fin-orders-rows' : '#fin-settlements-rows'); if (!tbody) return;
    tbody.insertAdjacentHTML('beforeend', finReconRowHTML(kind, {}));
  }

  function finManualReconHTML() {
    const orderHead = ['订单号', '交易类型', '币种', '周期', '预期金额', '记录 ID', '明细键', '符号语义', '']
      .map((h, i) => i === 4 ? `<th class="num">${h}</th>` : `<th>${h}</th>`).join('');
    const settleHead = ['订单号', '交易类型', '币种', '周期', '实际金额', '记录 ID', '明细键', '符号语义', '']
      .map((h, i) => i === 4 ? `<th class="num">${h}</th>` : `<th>${h}</th>`).join('');
    return `
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('ledger', 16)}手工明细对账（订单 vs 结算）</div><div class="card-sub">匹配键：订单号 + 交易类型 + 币种 + 周期；先确认金额符号语义（收/扣）、检查行膨胀并按明细键匹配，再比较预期与实际（差异 = 预期 − 实际），按金额影响排序</div></div></div>
        <div class="card-body">
          <div class="sample-cat" style="margin-top:0">${icon('file', 12)}订单明细</div>
          <div class="table-wrap"><table class="tbl"><thead><tr>${orderHead}</tr></thead><tbody id="fin-orders-rows">${DEFAULT_ORDERS.map((r) => finReconRowHTML('order', r)).join('')}</tbody></table></div>
          <div class="flex" style="margin-top:8px"><button type="button" class="btn btn-ghost btn-sm" data-fin-add-order>${icon('plus', 12)}添加订单行</button></div>
          <div class="sample-cat" style="margin-top:14px">${icon('ledger', 12)}结算明细</div>
          <div class="table-wrap"><table class="tbl"><thead><tr>${settleHead}</tr></thead><tbody id="fin-settlements-rows">${DEFAULT_SETTLEMENTS.map((r) => finReconRowHTML('settlement', r)).join('')}</tbody></table></div>
          <div class="flex" style="margin-top:8px"><button type="button" class="btn btn-ghost btn-sm" data-fin-add-settle>${icon('plus', 12)}添加结算行</button></div>
          <div style="display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:10px;align-items:end;margin-top:14px">
            ${finInputField('适用费率版本', 'fin-fee-version', { type: 'text', placeholder: '留空 = 缺费率版本（只标差异，不认定平台收费错误）' })}
            <button class="btn btn-primary btn-sm" data-fin-recon>${icon('search', 14)}执行对账匹配</button>
            <button class="btn btn-ghost btn-sm" data-fin-recon-reset>重置示例</button>
          </div>
          <div id="fin-recon-result" class="mt-12"></div>
        </div>
      </div>`;
  }
  function finExplainHTML() {
    return `
      <div class="grid g2 mt-16">
        <div class="card">
          <div class="card-head"><div><div class="card-title">${icon('spark', 16)}证据化财务解释</div><div class="card-sub">圈出无证据因果词并替换为差异事实与待验证假设；财务确认后才形成结论</div></div></div>
          <div class="card-body">
            <textarea class="input" id="fin-explain-text" rows="3" style="width:100%">由于平台错误，本月少结算 500 USD</textarea>
            <button class="btn btn-primary btn-sm mt-12" data-fin-explain>${icon('spark', 14)}生成证据化解释</button>
            <div id="fin-explain-result" class="mt-12"></div>
          </div>
        </div>
        <div class="card">
          <div class="card-head"><div><div class="card-title">${icon('shield', 16)}财务复核确认</div><div class="card-sub">财务确认后形成业务结论；需差异引用、原因与至少一条证据（仅财务 / 管理员角色）</div></div></div>
          <div class="card-body">
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;align-items:end">
              ${finInputField('差异引用 diff_ref', 'fin-review-ref', { type: 'text', placeholder: '如 STL-1 / O-1' })}
              ${finInputField('认定原因', 'fin-review-cause', { type: 'text', placeholder: '如 适用费率档不一致' })}
              ${finInputField('证据引用（逗号分隔）', 'fin-review-evidence', { type: 'text', placeholder: '如 STL-1, 费率表 v2' })}
              <div class="field" style="margin-bottom:0"><button class="btn btn-primary btn-sm" data-fin-review>${icon('check', 14)}复核确认</button></div>
            </div>
            <div id="fin-review-result" class="mt-12"></div>
          </div>
        </div>
      </div>`;
  }

  function finToolsHTML() {
    return `
      <div class="grid g2 mt-16">
        <div class="card">
          <div class="card-head"><div><div class="card-title">${icon('wallet', 16)}汇率折算</div><div class="card-sub">方向固定 1 USD = rate CNY；CNY ÷ rate = USD；缺来源 / 日期 / 汇率即停止</div></div></div>
          <div class="card-body">
            <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px">
              ${finInputField('成本（CNY）', 'fx-amount', { value: 1400 })}
              ${finInputField('汇率（1 USD = ? CNY）', 'fx-rate', { value: 7 })}
              ${finInputField('汇率日期', 'fx-date', { type: 'date', value: '2026-09-18' })}
              ${finInputField('汇率来源', 'fx-source', { type: 'text', value: 'ERP' })}
            </div>
            <div class="flex flex-wrap" style="gap:8px;margin-top:12px">
              <button class="btn btn-primary btn-sm" data-fin-fx>${icon('spark', 14)}折算</button>
            </div>
            <div id="fin-fx-result" class="mt-12"></div>
          </div>
        </div>
        <div class="card">
          <div class="card-head"><div><div class="card-title">${icon('layers', 16)}退款成本回转</div><div class="card-sub">区分退回可售 / 残次 / 仅退款不退货；成本回转与存货处置须有检验或处置依据</div></div></div>
          <div class="card-body">
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:10px">
              ${finSelectField('退款类型', 'rf-type', ['退回可售', '残次', '仅退款不退货'], '退回可售')}
              ${finInputField('单位成本', 'rf-cost', { value: 10 })}
              ${finInputField('数量', 'rf-qty', { value: 1 })}
              ${finInputField('可售数量', 'rf-restock', { value: 1 })}
            </div>
            <div style="display:grid;grid-template-columns:minmax(0,1fr) auto;gap:10px;align-items:end;margin-top:10px">
              ${finInputField('检验 / 处置记录（留空 = 待补证据）', 'rf-inspection', { type: 'text', value: '检验合格可售' })}
              <button class="btn btn-primary btn-sm" data-fin-refund>${icon('spark', 14)}核算</button>
            </div>
            <div id="fin-refund-result" class="mt-12"></div>
          </div>
        </div>
      </div>
    `;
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

  function finBridgePayload() {
    const numVal = (id, d = 0) => { const el = $('#' + id); return el && el.value !== '' ? Number(el.value) : d; };
    const p = { gross_sales: numVal('pb-gross'), discount: numVal('pb-discount'), refund: numVal('pb-refund'),
      cogs_usd: numVal('pb-cogs'), platform_fee: numVal('pb-platform'), fulfillment_fee: numVal('pb-fulfill'), ad_fee: numVal('pb-ad') };
    const cnyEl = $('#pb-cost-cny');
    if (cnyEl && cnyEl.value !== '') {
      p.cost_cny = Number(cnyEl.value);
      p.fx = { rate: numVal('pb-fx-rate'), fx_date: (($('#pb-fx-date') || {}).value || ''), fx_source: (($('#pb-fx-source') || {}).value || '').trim(),
               direction: '1 USD = rate CNY', base_currency: 'USD', quote_currency: 'CNY' };
    }
    return p;
  }

  function finRenderBridge(d) {
    const box = $('#fin-bridge-result'); if (!box) return;
    if (!d) { box.innerHTML = ''; return; }
    if (d.status === 'STOPPED') { box.innerHTML = `<div class="notice warn">${icon('alert', 15)}<div>${esc(d.stop_reason || '利润桥计算已停止')}</div></div>`; return; }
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
    const fx = d.fx || {};
    const fxTxt = fx.rate ? `<div class="tiny faint" style="margin-top:8px">汇率：1 USD = ${esc(fx.rate)} CNY · 日期 ${esc(fx.fx_date || '—')} · 来源 ${esc(fx.fx_source || '—')}</div>` : '';
    box.innerHTML = profitSummaryHTML(d) + `
      <div class="fin-result-table fin-bridge-table">${tableHTML(['利润明细', '扣费范围', '金额（USD）'], rows)}</div>${fxTxt}
      ${d.evidence_note ? `<div class="tiny faint" style="margin-top:6px">${esc(d.evidence_note)}</div>` : ''}`;
  }

  async function finRunBridge() {
    const box = $('#fin-bridge-result'); if (!box) return;
    box.innerHTML = `<div class="loading-block" style="padding:14px"><div class="spinner sm"></div><span>计算中…</span></div>`;
    try {
      const r = await callAgent('finance', 'profit_bridge', finBridgePayload());
      const d = r.data || {};
      if (d.status === 'ok') State.finance.lastBridge = d;
      finRenderBridge(d);
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }

  async function finRunMulti() {
    const box = $('#fin-multi-result'); if (!box) return;
    const v = (id) => { const el = $('#' + id); return el && el.value !== '' ? Number(el.value) : 0; };
    box.innerHTML = `<div class="loading-block" style="padding:12px"><div class="spinner sm"></div><span>计算中…</span></div>`;
    try {
      const r = await callAgent('finance', 'multi_sku_margin', { items: [
        { sku: 'A', net_sales: v('ms-a-net'), contribution_profit: v('ms-a-profit') },
        { sku: 'B', net_sales: v('ms-b-net'), contribution_profit: v('ms-b-profit') },
      ] });
      const d = r.data || {};
      if (d.status !== 'ok') { box.innerHTML = `<div class="notice warn">${icon('alert', 15)}<div>${esc(d.stop_reason || '无法合计')}</div></div>`; return; }
      box.innerHTML = `<div class="kv-grid">
        ${finKv('合计净销售', profitUSD(d.total_net_sales))}
        ${finKv('合计贡献利润', profitUSD(d.total_contribution_profit))}
        ${finKv('合计贡献率', num(d.contribution_rate, 2) + '%')}
        ${finKv('口径', esc(d.formula || '先汇总金额再算比率'))}
      </div>`;
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }

  function finReadReconRows(kind, amountField, label) {
    const trs = Array.from(document.querySelectorAll(`tr[data-recon-row="${kind}"]`));
    const rows = trs.map((tr) => {
      const get = (f) => { const el = tr.querySelector(`[data-f="${f}"]`); return el ? el.value.trim() : ''; };
      const obj = { order_no: get('order_no'), transaction_type: get('transaction_type'), currency: get('currency'),
        period: get('period'), record_id: get('record_id'), detail_key: get('detail_key') || undefined,
        sign_semantics: get('sign_semantics') };
      const amt = get(amountField);
      obj[amountField] = amt === '' ? 0 : Number(amt);
      if (Number.isNaN(obj[amountField])) throw new Error(`${label}的金额不是有效数字`);
      return obj;
    }).filter((r) => r.order_no || r.record_id || r[amountField]);
    if (!rows.length) throw new Error(`请至少填写一条${label}`);
    return rows;
  }

  function finResetReconInputs() {
    const o = $('#fin-orders-rows'); if (o) o.innerHTML = DEFAULT_ORDERS.map((r) => finReconRowHTML('order', r)).join('');
    const st = $('#fin-settlements-rows'); if (st) st.innerHTML = DEFAULT_SETTLEMENTS.map((r) => finReconRowHTML('settlement', r)).join('');
  }

  function finReconResultHTML(d) {
    const diffs = d.diffs || [];
    const diffCards = diffs.map((x, i) => {
      const diffCls = x.difference > 0 ? 'fin-negative' : x.difference < 0 ? 'fin-positive' : '';
      const diffSign = x.difference > 0 ? '+' : '';
      const nextEv = x.next_evidence || [];
      const feeVer = x.fee_rate_version || '缺失';
      return `<div class="card" style="box-shadow:none;border-color:var(--line)">
        <div class="card-body" style="padding:12px 14px">
          <div class="flex between flex-wrap" style="gap:8px;align-items:flex-start">
            <div class="flex flex-wrap" style="gap:6px">
              <span class="badge b-neutral">#${i + 1}</span>
              <span class="strong" style="font-family:Consolas,monospace;font-size:12px">${esc(x.source_order_no || '—')}</span>
              ${badge(`${x.transaction_type || '—'} · ${x.currency || '—'} · ${x.period || '—'}`, 'b-info')}
              ${badge(x.category === 'confirmed' ? '已证实' : '假设（待核实）', x.category === 'confirmed' ? 'b-success' : 'b-warning')}
              ${badge('费率版本 ' + feeVer, feeVer !== '缺失' ? 'b-success' : 'b-warning')}
              ${x.row_expansion_flag ? badge('行膨胀明细', 'b-warning') : ''}
            </div>
            <div class="strong ${diffCls}" style="font-size:17px">${diffSign}${num(x.difference, 2)} <small class="tiny muted">${esc(x.unit || '')}</small></div>
          </div>
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px;margin-top:10px">
            ${finKv('预期', num(x.expected, 2))}
            ${finKv('实际', num(x.actual, 2))}
            ${finKv('原记录 ID', esc(x.source_record_id || '—'))}
            ${finKv('影响规模', num(x.impact_scale, 2))}
            ${finKv('解决期限', esc(x.resolution_deadline || '—'))}
          </div>
          <div class="tiny" style="margin-top:10px;display:grid;gap:4px;line-height:1.7">
            <div><b>已证实原因：</b>${esc(x.confirmed_cause || '—')}</div>
            <div><b>待验证假设：</b>${esc(x.hypothesis || '—')}</div>
            <div><b>下一步取证：</b>${esc(nextEv.join('；') || '—')}</div>
            <div class="faint">证据来源：${esc(x.evidence_source || '—')}　·　符号语义：${esc(x.sign_semantics || '—')}（已核对）</div>
          </div>
        </div>
      </div>`;
    }).join('');
    const expandItems = (d.row_expansion || []).map((x) => `<div>${esc(x.match_key)}：订单 ${x.order_rows} 行 / 结算 ${x.settlement_rows} 行 — ${esc(x.note)}</div>`).join('');
    const pendingRows = (d.pending_review || []).map((x) => `<tr>
      <td class="tiny" style="font-family:Consolas,monospace">${esc(x.source_order_no || x.order_no || '—')}</td>
      <td class="tiny">${esc(x.match_key || '—')}</td>
      <td class="tiny muted">${esc(x.reason || '')}</td></tr>`);
    const pendingBox = pendingRows.length ? `<div class="notice warn" style="margin-top:10px">${icon('alert', 15)}<div><b>待核实项（${pendingRows.length} 项，不进入金额比较）：</b>
      <div class="table-wrap" style="margin-top:6px;max-height:240px;overflow:auto"><table class="tbl"><thead><tr><th>订单</th><th>匹配键</th><th>原因</th></tr></thead><tbody>${pendingRows.join('')}</tbody></table></div></div></div>` : '';
    const unmatchedExp = (d.unmatched_expected || []).map((x) => `<div>${esc(x.order_no || x.record_id || '—')}（${esc(x.currency || '')} ${x.expected_amount == null ? '—' : num(x.expected_amount, 2)}，${esc(x.period || '')}）record=${esc(x.record_id || '—')}</div>`).join('');
    const unmatchedAct = (d.unmatched_actual || []).map((x) => `<div>${esc(x.order_no || x.record_id || '—')}（${esc(x.currency || '')} ${x.actual_amount == null ? '—' : num(x.actual_amount, 2)}，${esc(x.period || '')}）record=${esc(x.record_id || '—')}</div>`).join('');
    const unmatchedBox = ((d.unmatched_expected || []).length || (d.unmatched_actual || []).length) ? `<div class="grid g2" style="margin-top:10px;gap:10px">
      ${(d.unmatched_expected || []).length ? `<div class="notice warn" style="margin:0">${icon('alert', 15)}<div><b>有预期无结算（unmatched_expected）：${d.unmatched_expected.length}</b>${unmatchedExp}</div></div>` : ''}
      ${(d.unmatched_actual || []).length ? `<div class="notice warn" style="margin:0">${icon('alert', 15)}<div><b>有结算无预期（unmatched_actual）：${d.unmatched_actual.length}</b>${unmatchedAct}</div></div>` : ''}
    </div>` : '';
    return `<div class="flex flex-wrap" style="gap:6px">
        ${badge('匹配键 ' + num(d.matched_keys || 0), 'b-info')}
        ${badge('已对平 ' + num(d.confirmed_count || 0), 'b-success')}
        ${badge('差异 ' + diffs.length + ' 条', diffs.length ? 'b-warning' : 'b-success')}
        ${badge('待核实 ' + ((d.pending_review || []).length), (d.pending_review || []).length ? 'b-warning' : 'b-neutral')}
        ${badge('行膨胀 ' + ((d.row_expansion || []).length) + ' 组', (d.row_expansion || []).length ? 'b-warning' : 'b-neutral')}
        ${badge('有预期无结算 ' + ((d.unmatched_expected || []).length), (d.unmatched_expected || []).length ? 'b-warning' : 'b-neutral')}
        ${badge('有结算无预期 ' + ((d.unmatched_actual || []).length), (d.unmatched_actual || []).length ? 'b-warning' : 'b-neutral')}
      </div>
      <div class="tiny faint" style="margin-top:6px">${esc(d.sign_convention || '差异 = 预期 − 实际（正 = 应收少记，负 = 应收多记）')}</div>
      ${expandItems ? `<div class="notice warn" style="margin-top:10px">${icon('alert', 15)}<div><b>行膨胀检查：</b>${expandItems}</div></div>` : ''}
      ${pendingBox}
      ${unmatchedBox}
      <div class="sample-cat" style="margin-top:14px">差异明细（按金额影响从大到小）</div>
      ${diffs.length ? `<div style="display:grid;gap:10px">${diffCards}</div>` : '<div class="empty" style="padding:16px">没有金额差异（或存在待核实项未进入比较）</div>'}
      <div class="tiny faint" style="margin-top:8px">差异按金额影响（影响规模）降序、再按可行动性排序；缺适用费率版本时只标记差异，不认定平台收费错误。</div>
      <div class="flex" style="margin-top:10px;gap:8px"><button class="btn btn-soft btn-sm" data-fin-tab="diff">${icon('alert', 14)}下一步：查看差异表 →</button></div>
      <div id="fin-dispute-result" class="mt-12"></div>`;
  }

  async function finRunRecon() {
    const box = $('#fin-recon-result'); if (!box) return;
    try {
      const orders = finReadReconRows('order', 'expected_amount', '订单明细');
      const settlements = finReadReconRows('settlement', 'actual_amount', '结算明细');
      const fee = (($('#fin-fee-version') || {}).value || '').trim();
      const payload = { orders, settlements };
      if (fee) payload.fee_rate_version = fee;
      box.innerHTML = `<div class="loading-block" style="padding:14px"><div class="spinner sm"></div><span>正在匹配明细…</span></div>`;
      const r = await callAgent('finance', 'match_reconcile', payload);
      const d = r.data || {};
      State.finance.lastDiffs = d.diffs || [];
      State.finance.lastRecon = { type: 'manual', data: d, diffs: d.diffs || [] };
      box.innerHTML = finReconResultHTML(d);
    } catch (e) { box.innerHTML = `<div class="notice warn">${icon('alert', 15)}<div>${esc(e.message || String(e))}</div></div>`; }
  }

  async function finRunDispute() {
    const box = $('#fin-dispute-result'); if (!box) return;
    const diffs = State.finance.lastDiffs || [];
    if (!diffs.length) { box.innerHTML = `<div class="notice warn">${icon('alert', 15)}<div>请先执行对账匹配并产生差异</div></div>`; return; }
    box.innerHTML = `<div class="loading-block" style="padding:12px"><div class="spinner sm"></div><span>生成中…</span></div>`;
    try {
      const r = await callAgent('finance', 'dispute_evidence', { diffs });
      const items = r.data.evidence_list || [];
      const cards = items.map((x, i) => `<div class="card" style="box-shadow:none;border-color:var(--line)">
        <div class="card-body" style="padding:11px 13px">
          <div class="flex between flex-wrap" style="gap:6px">
            <div class="flex flex-wrap" style="gap:6px">
              <span class="badge b-neutral">#${i + 1}</span>
              <span class="strong" style="font-family:Consolas,monospace;font-size:12px">${esc(x.source_record_id || '—')}</span>
              ${badge(x.fee_type || '—', 'b-info')}
            </div>
            ${badge(x.status || '—', x.status === '可提交' ? 'b-success' : 'b-warning')}
          </div>
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px;margin-top:10px">
            ${finKv('日期', esc(x.fee_date || '—'))}
            ${finKv('差额', num(x.difference_amount, 2))}
            ${finKv('适用地区', esc(x.region || '—'))}
            ${finKv('商品规格', esc(x.product_spec || '—'))}
            ${finKv('费率版本', esc(x.fee_rate_version || '—'))}
            ${finKv('附件', esc(x.attachment || '—'))}
            ${finKv('责任人', esc(x.owner || '—'))}
          </div>
          ${x.claim_note ? `<div class="tiny faint" style="margin-top:8px">${esc(x.claim_note)}</div>` : ''}
        </div>
      </div>`).join('');
      box.innerHTML = `<div class="tiny muted" style="margin-bottom:8px">${esc(r.data.note || '')}</div>${items.length ? `<div style="display:grid;gap:10px">${cards}</div>` : '<div class="empty">暂无争议证据</div>'}`;
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }

  async function finRunExplain() {
    const box = $('#fin-explain-result'); if (!box) return;
    const text = (($('#fin-explain-text') || {}).value || '').trim();
    if (!text) { toast('请输入待校验的解释文本', 'error'); return; }
    box.innerHTML = `<div class="loading-block" style="padding:12px"><div class="spinner sm"></div><span>校验中…</span></div>`;
    try {
      const r = await callAgent('finance', 'evidence_explain', { text, diffs: State.finance.lastDiffs || [] });
      const d = r.data || {};
      const hits = (d.unverified_causal_claims || []).map((x) => badge(x, 'b-warning')).join(' ');
      box.innerHTML = `<div class="notice ${d.status === 'revised' ? 'warn' : 'info'}">${icon('shield', 15)}<div>${hits ? `已识别无证据因果词：${hits}<br>` : ''}<b>${d.status === 'revised' ? '改写结果' : '校验结果'}：</b>${esc(d.revised_text || '')}<br><span class="tiny faint">${esc(d.note || '')}</span></div></div>`;
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }

  async function finRunReview() {
    const box = $('#fin-review-result'); if (!box) return;
    const diffRef = (($('#fin-review-ref') || {}).value || '').trim();
    const cause = (($('#fin-review-cause') || {}).value || '').trim();
    const refs = (($('#fin-review-evidence') || {}).value || '').split(/[,，、\n]/).map((x) => x.trim()).filter(Boolean);
    if (!diffRef || !cause || !refs.length) { toast('请填写差异引用、认定原因和至少一条证据引用', 'error'); return; }
    box.innerHTML = `<div class="loading-block" style="padding:12px"><div class="spinner sm"></div><span>提交中…</span></div>`;
    try {
      const r = await callAgent('finance', 'review_confirm', { diff_ref: diffRef, confirmed_cause: cause, evidence_refs: refs });
      const d = r.data || {};
      box.innerHTML = `<div class="notice info">${icon('check', 15)}<div><b>已确认：</b>${esc(d.review_id || '')} · 差异 ${esc(d.diff_ref || '')} · 原因：${esc(d.confirmed_cause || '')}<br><span class="tiny faint">${esc(d.note || '')}</span></div></div>`;
    } catch (e) { box.innerHTML = `<div class="notice warn">${icon('alert', 15)}<div>${esc(e.message || String(e))}</div></div>`; }
  }

  async function finRunFx() {
    const box = $('#fin-fx-result'); if (!box) return;
    const val = (id) => { const el = $('#' + id); return el ? el.value.trim() : ''; };
    const payload = { amount_cny: Number(val('fx-amount')),
      fx: { rate: Number(val('fx-rate')), fx_date: val('fx-date'), fx_source: val('fx-source'),
            direction: '1 USD = rate CNY', base_currency: 'USD', quote_currency: 'CNY' } };
    box.innerHTML = `<div class="loading-block" style="padding:12px"><div class="spinner sm"></div><span>折算中…</span></div>`;
    try {
      const r = await callAgent('finance', 'fx_convert', payload);
      const d = r.data || {};
      if (d.status === 'STOPPED') { box.innerHTML = `<div class="notice warn">${icon('alert', 15)}<div>${esc(d.stop_reason || '汇率折算已停止')}</div></div>`; return; }
      box.innerHTML = `<div class="notice info">${icon('check', 15)}<div>¥${num(payload.amount_cny, 2)} ÷ ${esc(d.fx.rate)} = <b>$${num(d.amount_usd, 2)} USD</b><br><span class="tiny faint">方向 ${esc(d.fx.direction)} · 日期 ${esc(d.fx.fx_date)} · 来源 ${esc(d.fx.fx_source)}</span></div></div>`;
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }

  async function finRunRefund() {
    const box = $('#fin-refund-result'); if (!box) return;
    const val = (id) => { const el = $('#' + id); return el ? el.value.trim() : ''; };
    const payload = { refund_type: val('rf-type'), unit_cost: Number(val('rf-cost')), quantity: Number(val('rf-qty')),
      restockable_qty: val('rf-restock') === '' ? undefined : Number(val('rf-restock')),
      inspection_record: val('rf-inspection') || undefined };
    box.innerHTML = `<div class="loading-block" style="padding:12px"><div class="spinner sm"></div><span>核算中…</span></div>`;
    try {
      const r = await callAgent('finance', 'refund_cost_reversal', payload);
      const d = r.data || {};
      box.innerHTML = `<div class="kv-grid">
        ${finKv('处理状态', badge(d.status || '—', d.status === 'ok' ? 'b-success' : 'b-warning'))}
        ${finKv('成本回转', '¥' + num(d.cost_reversal, 2))}
        ${finKv('库存回补数量', num(d.restock_qty || 0))}
        ${finKv('处置说明', esc(d.disposal || d.reason || '—'))}
      </div><div class="tiny faint" style="margin-top:6px">${esc(d.rule_note || '')}</div>`;
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }

})();
