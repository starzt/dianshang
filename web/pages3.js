/* 三级页面：广告经营 / 销量预测 / 验收测试（真实 ERP 数据版） */
(function () {
  'use strict';
  const { State, api, callAgent, $, $$, esc, num, yuan, wan, pct, icon, badge, toast, loadingHTML, errorHTML, token, alive, notice, kpiCard, pageHead, refreshOverview, CAT_LABEL, CAT_BADGE, engineLabel } = window.Core;
  const Pages = window.Pages;

  // =====================================================================
  // 6. 广告经营（ad-report + ad-traffic 真实数据）
  // =====================================================================
  const ACTION_BADGE = { scale: 'b-success', keep: 'b-info', optimize: 'b-warning', reduce: 'b-warning', pause: 'b-danger', pacing: 'b-warning' };
  const ADS_PAGE_SIZES = [10, 20, 50, 100];

  // 活动表现分页（与供应链长列表同一套分页条样式）
  function adsPager(total, page, size) {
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
    const numBtn = (n) => `<button class="pg-btn ${n === cur ? 'active' : ''}" data-ads-page="${n}" ${n === cur ? 'aria-current="page"' : ''}>${n}</button>`;
    return `<div class="pager">
      <span class="tiny muted">第 ${start}–${end} 条 / 共 ${total} 条 · 第 ${cur} / ${pages} 页</span>
      <div class="pager-btns">
        <button class="pg-btn" ${cur <= 1 ? 'disabled' : ''} data-ads-page="${cur - 1}" title="上一页">‹ 上一页</button>
        ${nums.map((n) => n === '…' ? '<span class="pg-gap">…</span>' : numBtn(n)).join('')}
        <button class="pg-btn" ${cur >= pages ? 'disabled' : ''} data-ads-page="${cur + 1}" title="下一页">下一页 ›</button>
      </div>
      <div class="pager-size"><span class="tiny faint">每页</span>${ADS_PAGE_SIZES.map((n) => `<button class="pg-size ${n === size ? 'active' : ''}" data-ads-size="${n}">${n}</button>`).join('')}<span class="tiny faint">条</span></div>
    </div>`;
  }

  Pages.advertising = async function renderAdvertising() {
    const view = $('#view'); const tk = token(); const st = State.ads;
    view.innerHTML = loadingHTML('正在解析 ERP 广告汇总与关键词明细…', 'ad-report 为全量汇总；ad-traffic 按月份拉取关键词×活动明细（约 720 条/月，首次约 3-5 秒）。');
    try {
      if (!st.data) {
        const res = await callAgent('advertising', 'overview', st.month ? { month: st.month } : {});
        if (!alive(tk)) return;
        st.data = res.data; st.month = res.data.month; st.budget = res.data.month_summary.spend;
      }
      if (!st.plan || st.plan.month !== st.month) {
        const p = await callAgent('advertising', 'budget_plan', { month: st.month, budget: st.budget });
        if (!alive(tk)) return;
        st.plan = p.data; st.budget = p.data.summary.target_budget;
      }
    } catch (e) { if (alive(tk)) view.innerHTML = errorHTML(e.message); return; }
    if (!alive(tk)) return;
    drawAds();
  };

  function drawAds() {
    const view = $('#view'); const st = State.ads; const data = st.data, plan = st.plan; if (!view || !data) return;
    const s = data.month_summary, rep = data.report || {}, metrics = rep.metrics || {};
    const months = data.available_months || [data.month];
    const kws = data.keywords || [];
    const camps = data.campaigns || [];
    const campSize = ADS_PAGE_SIZES.includes(Number(st.campaignSize)) ? Number(st.campaignSize) : 20;
    const campTotal = camps.length;
    const campPages = Math.max(1, Math.ceil(campTotal / campSize));
    const campPage = Math.min(Math.max(1, Number(st.campaignPage || 1)), campPages);
    st.campaignPage = campPage;
    const campPageList = camps.slice((campPage - 1) * campSize, campPage * campSize);
    const spendTotal = kws.reduce((a, b) => a + b.spend, 0) || 1;
    const kColors = ['#3b5bfd', '#ff6a3d', '#0f9f6e', '#8b5cf6', '#f59e0b', '#0ea5e9', '#e5487a', '#64748b'];
    const donut = Charts.donut(kws.map((k, i) => ({ label: k.keyword, value: k.spend, color: kColors[i % kColors.length] })), { centerValue: (s.spend / 1000).toFixed(1), centerLabel: '当月花费（千美元）', size: 172 });
    const monthly = rep.monthly || [];
    const trendChart = monthly.length ? Charts.lineChart({
      labels: monthly.map((m) => m.period.slice(2, 7)), height: 250,
      series: [{ name: '归因销售额（USD）', color: '#3b5bfd', values: monthly.map((m) => m.attributed_sales), area: true }],
      yFormat: (v) => (v >= 10000 ? (v / 10000).toFixed(v % 10000 === 0 ? 0 : 1) + '万' : Math.round(v).toLocaleString()),
    }) : '<div class="empty">ad-report 未返回月度汇总行</div>';
    const kwRows = kws.map((k, i) => `<tr>
      <td><span class="rank-badge ${i < 3 ? 'top' : ''}">${i + 1}</span> <span class="strong">${esc(k.keyword)}</span></td>
      <td class="num strong">${yuan(k.spend, 2)}</td>
      <td style="min-width:110px"><div class="bar-row"><div class="bar"><i style="width:${Math.max(3, k.spend_share)}%;background:${kColors[i % kColors.length]}"></i></div><span class="val">${k.spend_share}%</span></div></td>
      <td class="num">${yuan(k.sales, 2)}</td><td class="num strong">${Number(k.roas).toFixed(2)}</td>
      <td class="num">${k.acos == null ? '—' : (k.acos * 100).toFixed(1) + '%'}</td>
      <td class="num">${num(k.clicks)}</td><td class="num">${num(k.orders)}</td><td class="num">${yuan(k.cpc, 2)}</td><td class="num">${(k.cvr * 100).toFixed(2)}%</td>
      <td>${badge(k.action_label, ACTION_BADGE[k.action_key] || 'b-info')}</td></tr>`).join('');
    const campRows = campPageList.map((c) => `<tr>
      <td><div class="cell-main" style="max-width:330px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(c.campaign_name)}">${esc(c.campaign_name)}</div><div class="cell-sub">${esc((c.keywords || []).join('、'))}</div></td>
      <td class="num">${yuan(c.spend, 2)}</td><td class="num">${yuan(c.sales, 2)}</td><td class="num">${num(c.orders)}</td><td class="num">${num(c.clicks)}</td>
      <td class="num">${c.acos == null ? '—' : (c.acos * 100).toFixed(1) + '%'}</td><td class="num strong">${Number(c.roas).toFixed(2)}</td>
      <td>${badge(c.action_label, ACTION_BADGE[c.action_key] || 'b-info')}</td></tr>`).join('');
    const recentRows = (rep.recent || []).map((r) => `<tr><td class="nowrap">${esc(r.period)}</td><td class="num">${num(r.records)}</td><td class="num">${yuan(r.attributed_sales, 2)}</td><td class="tiny muted">${esc((r.stores || '').slice(0, 44))}</td></tr>`).join('');
    const ps = plan ? plan.summary : null;
    const maxNew = plan ? Math.max.apply(null, plan.items.map((x) => x.new_spend).concat([1])) : 1;
    const allocRows = plan ? plan.items.map((x) => `<div style="padding:10px 0;border-bottom:1px dashed var(--line)">
        <div class="flex between flex-wrap" style="gap:6px"><div><span class="strong">${esc(x.keyword)}</span> <span class="tiny muted">ACOS ${x.acos == null ? '—' : (x.acos * 100).toFixed(1) + '%'} · 效率系数 ${x.efficiency_factor}</span></div>
          <div class="nowrap"><span class="muted">$${num(x.current_spend, 2)}</span> ${icon('arrowRight', 12)} <b class="alloc-new">$${num(x.new_spend, 2)}</b> ${badge((x.delta >= 0 ? '+' : '') + x.delta_pct + '%', x.delta >= 0 ? 'b-success' : 'b-danger')}</div></div>
        <div class="bar" style="margin-top:6px"><i style="width:${x.new_spend / maxNew * 100}%;background:${x.delta >= 0 ? 'linear-gradient(90deg,#4a67ff,#2f49e0)' : 'linear-gradient(90deg,#f6b34a,#e08a0c)'}"></i></div>
        <div class="tiny faint" style="margin-top:4px;line-height:1.6">占比 ${x.share}% · 预期当月归因销售 $${num(x.expected.sales, 2)}（ROAS ${Number(x.expected.roas).toFixed(2)}）· 预期点击 ${num(x.expected.clicks)} / 订单 ${num(x.expected.orders)}</div>
      </div>`).join('') : '';
    view.innerHTML = `
      ${pageHead('广告与经营 Agent', '不被平均数误导：按一致归因窗口与币种计算流量漏斗与金额加权指标，输出诊断方向、盈亏线、库存联合决策卡与可审批单变量实验单（含停止线与回退动作）。数据来源：ERP /api/v1/ad-report 与 ad-traffic。只出建议单，不自动调整广告平台。', `
        <div class="flex" style="gap:8px"><span class="tiny muted nowrap">明细月份</span><select class="select" id="ad-month" style="width:128px">${months.map((m) => `<option value="${m}" ${m === data.month ? 'selected' : ''}>${m}</option>`).join('')}</select></div>
        <span class="badge b-warning">${icon('info', 12)}只读分析 · 不自动投放</span>`)}
      <div class="kpi-grid" style="grid-template-columns:repeat(6,minmax(0,1fr))">
        ${kpiCard({ label: '全量广告花费', value: `<span style="font-size:16px">${esc((metrics['广告花费'] || {}).value || '—')}</span>`, iconName: 'megaphone', tone: 't-accent', sub: `ad-report · ${num(rep.source_count || 0)} 条明细` })}
        ${kpiCard({ label: '全量归因销售额', value: `<span style="font-size:16px">${esc((metrics['广告销售额'] || {}).value || '—')}</span>`, iconName: 'cart', tone: '', sub: `全量 ROAS ${esc((metrics['ROAS'] || {}).value || '—')}` })}
        ${kpiCard({ label: '整体 ACOS', value: esc((metrics['整体 ACOS'] || {}).value || '—'), iconName: 'target', tone: 't-violet', sub: `花费 ÷ 归因销售 · 全量口径` })}
        ${kpiCard({ label: `当月花费（${data.month}）`, value: '$' + num(s.spend, 2), iconName: 'wallet', tone: 't-cyan', sub: `${num(s.campaigns)} 个活动 · ${num(s.keywords)} 个关键词 · ${num(s.rows)} 条记录` })}
        ${kpiCard({ label: '当月归因销售', value: `<span style="font-size:16px">$${num(s.sales, 2)}</span>`, iconName: 'trend', tone: 't-ok', sub: `ROAS ${Number(s.roas).toFixed(2)} · ACOS ${(s.acos * 100).toFixed(1)}%` })}
        ${kpiCard({ label: '当月转化 / 点击', value: num(s.orders), small: '单', iconName: 'spark', tone: '', sub: `CPA $${num(s.cpa, 2)} · CTR ${(s.ctr * 100).toFixed(2)}% · CVR ${(s.cvr * 100).toFixed(2)}%` })}
      </div>
      <div class="grid g-2-1 mt-16">
        <div class="card">
          <div class="card-head"><div><div class="card-title">${icon('trend', 17)}全量广告月度归因销售趋势</div><div class="card-sub">ad-report 按期间汇总行（每月 1 日行）；共 ${monthly.length} 个月度期间，来源 ${num(rep.source_count || 0)} 条广告事实</div></div><span class="badge b-brand">全量</span></div>
          <div class="card-body">${trendChart}</div>
        </div>
        <div class="card">
          <div class="card-head"><div><div class="card-title">${icon('spark', 17)}数据洞察</div><div class="card-sub">基于真实明细自动生成，仅作参考</div></div></div>
          <div class="card-body" style="padding-top:10px">
            <ul class="insight-list">${(data.insights || []).map((x) => `<li>${icon('spark', 14)}<span>${esc(x)}</span></li>`).join('')}</ul>
            <div class="notice info" style="margin-top:12px">${icon('info', 15)}<div>当月明细范围：${esc(data.data_scope.date_from)} ~ ${esc(data.data_scope.date_to)}，共 ${num(data.data_scope.month_rows)} 条（接口该月总计 ${num(data.data_scope.month_total_rows)} 条，${data.data_scope.complete ? '完整' : '部分'}）。</div></div>
            ${recentRows ? `<div class="sample-cat" style="margin-top:12px">${icon('clock', 12)} ad-report 最近非月度期间</div><div class="table-wrap"><table class="tbl"><thead><tr><th>期间</th><th class="num">记录数</th><th class="num">归因销售</th><th>店铺</th></tr></thead><tbody>${recentRows}</tbody></table></div>` : ''}
          </div>
        </div>
      </div>
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('spark', 16)}V1.2 漏斗加权与单变量实验单</div><div class="card-sub">先加金额再相除，区分错误行均值；零分母返回 null；只出可审批实验单，不自动改广告平台</div></div></div>
        <div class="card-body">
          <div class="flex flex-wrap" style="gap:8px;align-items:center">
            <span class="tiny muted">曝光</span><input class="input" id="v12-im" type="number" value="10000" style="width:92px">
            <span class="tiny muted">点击</span><input class="input" id="v12-cl" type="number" value="200" style="width:80px">
            <span class="tiny muted">订单</span><input class="input" id="v12-od" type="number" value="20" style="width:72px">
            <span class="tiny muted">花费</span><input class="input" id="v12-sp" type="number" value="100" style="width:80px">
            <span class="tiny muted">销售</span><input class="input" id="v12-sa" type="number" value="800" style="width:80px">
            <button class="btn btn-primary btn-sm" data-v12-funnel>${icon('target', 14)}计算漏斗</button>
            <button class="btn btn-soft btn-sm" data-v12-exp>${icon('file', 14)}生成实验单</button>
          </div>
          <div id="v12-ads-result" class="mt-12"></div>
        </div>
      </div>
      <div class="grid g-2-1 mt-16">
        <div class="card">
          <div class="card-head"><div><div class="card-title">${icon('target', 17)}当月关键词明细（${data.month}）</div><div class="card-sub">按花费排序；共 ${s.keywords} 个关键词 · ${data.campaign_total} 个活动</div></div><span class="badge b-neutral">ACOS 口径：花费 ÷ 归因销售</span></div>
          <div class="card-body" style="padding-top:10px"><div class="table-wrap"><table class="tbl"><thead><tr><th>关键词</th><th class="num">花费</th><th>花费占比</th><th class="num">归因销售</th><th class="num">ROAS</th><th class="num">ACOS</th><th class="num">点击</th><th class="num">订单</th><th class="num">CPC</th><th class="num">CVR</th><th>策略</th></tr></thead><tbody>${kwRows || '<tr><td colspan="11"><div class="empty">该月无关键词明细</div></td></tr>'}</tbody></table></div></div>
        </div>
        <div class="card">
          <div class="card-head"><div><div class="card-title">${icon('pie', 17)}关键词花费占比</div><div class="card-sub">当月花费结构（美元）</div></div></div>
          <div class="card-body" style="padding-top:10px">
            <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap"><div style="width:160px;flex-shrink:0">${donut}</div>
              <div class="legend-list grow">${kws.map((k, i) => `<div class="legend-row"><i style="background:${kColors[i % kColors.length]}"></i><span class="nm">${esc(k.keyword)}</span><b>${k.spend_share}%</b><span class="tiny faint">ROAS ${Number(k.roas).toFixed(2)}</span></div>`).join('')}</div></div>
            <div class="tiny faint" style="margin-top:10px;line-height:1.7">解读边界：ad-traffic 为关键词×活动粒度汇总；当月各活动 ACOS/ROAS 高度一致时，策略与预算分配按规模等比例呈现，建议结合真实毛利率/目标 ACOS 后再做加减预算决策。</div>
          </div>
        </div>
      </div>
      <div class="card mt-16" id="ads-campaigns">
        <div class="card-head"><div><div class="card-title">${icon('megaphone', 17)}活动表现（共 ${campTotal} 个活动）</div><div class="card-sub">按花费降序展示，支持分页浏览全部活动；策略标签由 ACOS 阈值规则生成（≤20% 加预算 / 20-30% 保持 / 30-45% 优化 / &gt;45% 收缩 / 无成交暂停）</div></div></div>
        <div class="card-body" style="padding-top:10px"><div class="table-wrap"><table class="tbl"><thead><tr><th>广告活动</th><th class="num">花费</th><th class="num">归因销售</th><th class="num">订单</th><th class="num">点击</th><th class="num">ACOS</th><th class="num">ROAS</th><th>策略</th></tr></thead><tbody>${campRows || '<tr><td colspan="8"><div class="empty">暂无活动明细</div></td></tr>'}</tbody></table></div>${campTotal ? adsPager(campTotal, campPage, campSize) : ''}</div>
      </div>
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('wallet', 17)}预算分配测算（关键词维度）</div><div class="card-sub">按目标月度花费在关键词之间分配：当前花费 × 效率系数加权，加预算按边际递减折减；结果为测算，不修改广告平台</div></div></div>
        <div class="card-body" style="padding-top:12px">
          <div class="flex flex-wrap" style="gap:8px;margin-bottom:12px">
            <div class="flex" style="gap:6px"><span class="tiny muted nowrap">目标月度花费（USD）</span><input class="input" id="ad-budget" type="number" min="1" step="100" value="${esc(st.budget != null ? st.budget : s.spend)}" style="width:130px"></div>
            <button class="btn btn-primary btn-sm" id="ad-plan-run">${icon('spark', 14)}生成分配方案</button>
            <span class="tiny faint">当前月花费 $${num(s.spend, 2)}；上限为当前 3 倍（${yuan(s.spend * 3, 0)}）</span>
          </div>
          ${ps ? `<div class="stat-strip" style="grid-template-columns:repeat(4,minmax(0,1fr))">
            <div class="stat"><div class="k">方案前（${data.month} 实际）</div><div class="v" style="font-size:16px">ROAS ${Number(ps.before.roas).toFixed(2)}</div><div class="s">花费 $${num(ps.before.spend, 2)} · 销售 $${num(ps.before.sales, 2)} · 订单 ${num(ps.before.orders)}</div></div>
            <div class="stat" style="background:#f2f6ff;border-color:#d6e2ff"><div class="k">方案后（测算）</div><div class="v" style="font-size:16px;color:#2f49e0">ROAS ${Number(ps.after.roas).toFixed(2)} <small>${ps.roas_change >= 0 ? '+' : ''}${Number(ps.roas_change).toFixed(2)}</small></div><div class="s">花费 $${num(ps.after.spend, 2)} · 销售 $${num(ps.after.sales, 2)} · 订单 ${num(ps.after.orders)}</div></div>
            <div class="stat"><div class="k">销售变化（测算）</div><div class="v" style="font-size:16px;color:${ps.sales_lift >= 0 ? '#0a7d57' : '#c03430'}">${ps.sales_lift_pct >= 0 ? '+' : ''}${ps.sales_lift_pct}%</div><div class="s">$${num(ps.sales_lift, 2)} · 目标预算 $${num(ps.target_budget, 2)}</div></div>
            <div class="stat"><div class="k">约束条件</div><div class="v" style="font-size:12.4px;line-height:1.6;font-weight:600">${esc(ps.constraints.join('；'))}</div></div>
          </div>
          <div style="margin-top:8px">${allocRows}</div>` : '<div class="empty">点击「生成分配方案」查看测算结果</div>'}
        </div>
      </div>`;
    view.onchange = (e) => {
      if (e.target && e.target.id === 'ad-month') { st.month = e.target.value; st.data = null; st.plan = null; st.budget = null; st.campaignPage = 1; Pages.advertising(); }
    };
    view.onclick = (e) => {
      const pgBtn = e.target.closest('[data-ads-page]');
      if (pgBtn) {
        if (pgBtn.disabled) return;
        st.campaignPage = Number(pgBtn.dataset.adsPage) || 1;
        drawAds();
        const card = $('#ads-campaigns'); if (card) window.scrollTo({ top: card.getBoundingClientRect().top + window.scrollY - 78, behavior: 'smooth' });
        return;
      }
      const szBtn = e.target.closest('[data-ads-size]');
      if (szBtn) {
        st.campaignSize = Number(szBtn.dataset.adsSize) || 20; st.campaignPage = 1;
        drawAds();
        const card = $('#ads-campaigns'); if (card) window.scrollTo({ top: card.getBoundingClientRect().top + window.scrollY - 78, behavior: 'smooth' });
        return;
      }
      if (e.target.closest('[data-v12-funnel]')) { runV12Ads('funnel'); return; }
      if (e.target.closest('[data-v12-exp]')) { runV12Ads('experiment'); return; }
      if (e.target.closest('#ad-plan-run')) {
        const b = Number(($('#ad-budget') || {}).value);
        if (!b || b <= 0) { toast('请输入有效的目标月度花费', 'error'); return; }
        const btn = $('#ad-plan-run'); btn.disabled = true; btn.innerHTML = '<span class="spinner sm"></span>测算中…';
        callAgent('advertising', 'budget_plan', { month: st.month, budget: b }).then((p) => { st.plan = p.data; st.budget = p.data.summary.target_budget; drawAds(); toast('预算分配方案已更新', 'success'); })
          .catch((err) => { toast(err.message || '生成方案失败', 'error'); drawAds(); });
      }
    };
  }

  async function runV12Ads(action) {
    const box = $('#v12-ads-result'); if (!box) return;
    const v = (id) => Number(($('#' + id) || {}).value || 0);
    const payload = action === 'funnel'
      ? { impressions: v('v12-im'), clicks: v('v12-cl'), orders: v('v12-od'), spend: v('v12-sp'), sales: v('v12-sa') }
      : { object: '当前异常活动', date_window: '未来 14 天', main_factor: '仅上调预算 10%', budget_cap: Math.round(v('v12-sp') * 1.1) };
    box.innerHTML = `<div class="loading-block" style="padding:14px"><div class="spinner sm"></div><span>计算中…</span></div>`;
    try {
      const r = await callAgent('advertising', action, payload);
      const d = r.data || {};
      if (action === 'experiment') {
        box.innerHTML = `<div class="notice info">${icon('file', 15)}<div><b>单变量实验单：</b>唯一改动「${esc(d.single_main_change)}」；主指标 ${esc(d.primary_metric)} · 守护指标 ${esc(d.guardrail_metric)} · 预算上限 $${num(d.budget_cap, 2)} · 停止线「${esc(d.stop_line)}」 · 回退「${esc(d.rollback_action)}」 · 负责人 ${esc(d.owner)}。须审批后由外部执行。</div></div>
          <pre class="json-box">${esc(JSON.stringify(d, null, 2))}</pre>`;
      } else {
        box.innerHTML = `<div class="stat-strip" style="grid-template-columns:repeat(5,minmax(0,1fr))">
            ${['ctr', 'cpc', 'cvr', 'acos', 'roas'].map((k) => `<div class="stat"><div class="k">${k.toUpperCase()}</div><div class="v" style="font-size:16px">${d[k] == null ? 'null（零分母）' : (k === 'cpc' || k === 'roas' ? Number(d[k]).toFixed(2) : Number(d[k]).toFixed(2) + '%')}</div></div>`).join('')}
          </div><div class="tiny faint" style="margin-top:6px">先加金额再相除的加权指标；分母为 0 返回 null，不输出 0% 或无穷大。诊断方向：${esc((await callAgent('advertising', 'diagnose', { metrics: d })).data.direction)}</div>`;
      }
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }

  // =====================================================================
  // 7. 销量预测（ERP 真实订单）
  // =====================================================================
  Pages.forecast = async function renderForecast() {
    const view = $('#view'); const tk = token(); const st = State.forecast;
    const key = st.productId + '|' + st.horizon;
    if (!st.data || st.dataKey !== key) {
      view.innerHTML = loadingHTML('正在基于 ERP 真实订单拟合日订单量趋势…', '统计窗口为最近两个有数据月份；首次需分页拉取订单（约 550 笔）。');
      try {
        const res = await callAgent('forecast', 'forecast', { product_id: st.productId, horizon: st.horizon });
        if (!alive(tk)) return;
        st.data = res.data; st.dataKey = key; st.error = null;
      } catch (e) { if (alive(tk)) view.innerHTML = errorHTML(e.message); return; }
    }
    if (!alive(tk)) return;
    drawForecast();
  };

  function drawForecast() {
    const view = $('#view'); const st = State.forecast; const d = st.data; if (!view || !d) return;
    const s = d.summary, isAll = d.product_id === 'ALL';
    const options = d.options || [];
    const trendCls = s.trend === '上升' ? 'b-success' : s.trend === '下降' ? 'b-danger' : 'b-neutral';
    const trendIc = s.trend === '上升' ? 'arrowUp' : s.trend === '下降' ? 'arrowDown' : 'target';
    const lower = s.confidence && s.confidence.indexOf('低') === 0;
    const chart = Charts.forecastChart(d.history, d.forecast, { height: 310 });
    const insights = (d.insights || []).map((x) => `<li>${icon('spark', 14)}<span>${esc(x)}</span></li>`).join('');
    const names = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
    const wdMax = Math.max.apply(null, (s.weekday_avg || [0]).concat([1]));
    const wd = `<div class="weekday-bars">${(s.weekday_avg || []).map((v, i) => `<div class="wd-col"><div class="tiny muted">${v}</div><div class="wd-bar ${names[i] === s.weekday_peak ? 'peak' : ''}" style="height:${Math.max(6, v / wdMax * 72)}px"></div><div class="wd-label">${names[i]}</div></div>`).join('')}</div>`;
    const rows = [
      ['预测合计（' + d.horizon + ' 天）', `${num(s.forecast_total, 1)} 单`], ['日均预测', `${s.avg_daily} 单 / 天`],
      ['此前 7 个完整日实际', `${num(s.prev_7d_total, 0)} 单`], ['未来 7 天预测合计', `${num(s.next_7d_total, 1)} 单`],
      ['近期动量（近 7 天 vs 前 7 天）', `${s.growth_rate > 0 ? '+' : ''}${(s.growth_rate * 100).toFixed(1)}%`],
      ['最近 14 天回测 MAPE', s.mape == null ? '—' : `${(s.mape * 100).toFixed(1)}%`], ['回测准确度', s.accuracy == null ? '—' : `${s.accuracy}%`],
      ['置信度', s.confidence], ['统计窗口', `${d.window.date_from} ~ ${d.window.date_to}（${s.history_days} 天）`],
      ['有效订单日 / 参与建模订单', `${s.active_days} 天 / ${num(s.active_orders)} 单`], ['预测对象', s.target], ['模型方法', s.method],
    ].map(([k, v]) => `<div class="flex between" style="padding:7px 0;border-bottom:1px dashed var(--line);gap:10px"><span class="tiny muted">${esc(k)}</span><span class="strong" style="font-size:12.4px;text-align:right">${esc(v)}</span></div>`).join('');
    const optRows = options.map((o) => `<button class="rank-row ${st.productId === o.id ? 'active' : ''}" data-fc-pid="${esc(o.id)}">
        <span class="grow"><span class="nm" style="display:block">${esc(o.name)}</span><span class="tiny faint">${esc(o.id)} · 窗口内 ${o.orders} 单 · 近 14 天 ${o.recent_orders} 单</span></span>${icon('chevronRight', 14)}</button>`).join('');
    view.innerHTML = `
      ${pageHead('销量预测 Agent（附加能力）', '说明：V1.2 需求文档不包含需求预测，本页作为附加统计能力保留（非机器学习需求预测）。基于 ERP /api/v1/sales-orders 真实订单（最近两个有数据月份，剔除已取消），预测未来 7/14/30 天的日订单量；模型为「近 14 天指数加权水平 × 周内因子 × 近期动量」，并回测最近 14 天给出 MAPE / 准确度 / 置信度。', `
        <div class="flex" style="gap:8px;flex-wrap:wrap">
          <select class="select" id="fc-product" style="width:250px"><option value="ALL" ${st.productId === 'ALL' ? 'selected' : ''}>全店（全部有效订单）</option>${options.map((o) => `<option value="${esc(o.id)}" ${st.productId === o.id ? 'selected' : ''}>${esc(o.name)}（${esc(o.id)}）</option>`).join('')}</select>
          <div class="seg" id="fc-horizon">${[7, 14, 30].map((h) => `<button data-horizon="${h}" class="${st.horizon === h ? 'active' : ''}">${h} 天</button>`).join('')}</div>
        </div>`)}
      <div class="kpi-grid" style="grid-template-columns:repeat(5,minmax(0,1fr))">
        ${kpiCard({ label: `未来 ${d.horizon} 天预计订单`, value: num(s.forecast_total, 0), small: '单', iconName: 'trend', tone: 't-cyan', sub: `${esc(isAll ? '全店' : d.product_name)} · 日均 ${s.avg_daily} 单` })}
        ${kpiCard({ label: '趋势判断（近期动量）', value: `<span style="font-size:21px">${esc(s.trend)}</span>`, iconName: 'spark', tone: s.trend === '下降' ? 't-danger' : s.trend === '上升' ? 't-ok' : '', sub: `近 7 天日均较前 7 天 <b class="${s.growth_rate >= 0 ? 'diff-zero' : 'diff-pos'}">${s.growth_rate > 0 ? '+' : ''}${(s.growth_rate * 100).toFixed(1)}%</b>` })}
        ${kpiCard({ label: '回测准确度（近 14 天）', value: s.accuracy == null ? '—' : s.accuracy, small: '%', iconName: 'target', tone: 't-accent', sub: `MAPE ${s.mape == null ? '—' : (s.mape * 100).toFixed(1) + '%'} · 置信度「${esc(s.confidence)}」` })}
        ${kpiCard({ label: '统计窗口', value: `${d.window.date_from.slice(5)} ~ ${d.window.date_to.slice(5)}`, iconName: 'calendar', tone: '', sub: `${s.history_days} 天 · 有效订单日 ${s.active_days} 天 · ${num(s.active_orders)} 单` })}
        ${kpiCard({ label: isAll ? '周内订单高峰' : '周内订单高峰（含该 SKU）', value: esc(s.weekday_peak), iconName: 'flame', tone: 't-violet', sub: `峰值日均 ${Math.max.apply(null, s.weekday_avg || [0]).toFixed(1)} 单 · 单位：${esc(s.unit)}` })}
      </div>
      <div class="fc-layout mt-16">
        <div style="display:flex;flex-direction:column;gap:16px;min-width:0">
          <div class="card">
            <div class="card-head"><div><div class="card-title">${icon('trend', 17)}${esc(isAll ? '全店' : d.product_name)} · 日订单量趋势与预测</div><div class="card-sub">历史实际（近 ${d.history.length} 天，ERP 真实订单）为实线，预测（未来 ${d.forecast.length} 天）为虚线，阴影为 80% 置信区间</div></div><span class="badge ${trendCls}">${icon(trendIc, 12)}${esc(s.trend)}</span></div>
            <div class="card-body">${chart}
              <div class="tiny faint" style="margin-top:8px">预测起点为数据最新日 ${esc(d.window.date_to)} 的次日；预测对象：${esc(s.target)}；不包含未发生的促销、缺货或突发事件。</div>
            </div>
          </div>
          <div class="card">
            <div class="card-head"><div><div class="card-title">${icon('spark', 17)}洞察与建议</div><div class="card-sub">由模型结果自动生成，仅供运营参考</div></div></div>
            <div class="card-body" style="padding-top:12px"><ul class="insight-list">${insights}</ul>
              ${lower ? `<div class="notice warn" style="margin-top:14px">${icon('alert', 15)}<div><b>置信度提示：</b>统计窗口内订单存在明显冲高回落（如批量下单/活动脉冲），回测误差偏高；模型以近期水平为基准，预测结果仅作基准参考，请结合业务计划人工修正。</div></div>` : ''}
              <div class="notice info" style="margin-top:12px">${icon('info', 15)}<div>数据来源：/api/v1/sales-orders 按日期窗口分页拉取的真实订单；预测为统计外推，不构成销量承诺。</div></div>
            </div>
          </div>
        </div>
        <div style="display:flex;flex-direction:column;gap:16px;min-width:0">
          <div class="card">
            <div class="card-head"><div><div class="card-title">${icon('layers', 17)}预测指标明细</div><div class="card-sub">${esc(isAll ? '全店' : d.product_name)} · 未来 ${d.horizon} 天</div></div></div>
            <div class="card-body" style="padding-top:8px">${rows}</div>
          </div>
          <div class="card">
            <div class="card-head"><div><div class="card-title">${icon('calendar', 17)}周内订单规律</div><div class="card-sub">统计窗口内各星期日均订单量（单）</div></div></div>
            <div class="card-body" style="padding-top:12px">${wd}<div class="tiny faint" style="margin-top:8px">${esc(s.weekday_peak)}为订单高峰日，可优先在高峰前安排备货与客服/履约资源。</div></div>
          </div>
          <div class="card">
            <div class="card-head"><div><div class="card-title">${icon('search', 17)}SKU 切换（近期有订单）</div><div class="card-sub">按近 14 天订单数排序，点击切换单品预测</div></div></div>
            <div class="card-body" style="padding-top:8px">
              <div class="rank-list">${isAll ? optRows : ''}${isAll ? '' : `<button class="rank-row" data-fc-pid="ALL"><span class="grow"><span class="nm" style="display:block">全店（全部有效订单）</span><span class="tiny faint">返回全店预测</span></span>${icon('chevronRight', 14)}</button>`}</div>
              ${isAll ? '' : `<div class="tiny faint" style="margin-top:8px">当前：${esc(d.product_name)}（${esc(d.product_id)}）；可从顶部下拉或切换回全店。</div>`}
            </div>
          </div>
        </div>
      </div>`;
    view.onchange = (e) => { if (e.target && e.target.id === 'fc-product') { st.productId = e.target.value; st.data = null; Pages.forecast(); } };
    view.onclick = (e) => {
      const h = e.target.closest('[data-horizon]'); if (h) { const v = Number(h.dataset.horizon); if (v !== st.horizon) { st.horizon = v; st.data = null; Pages.forecast(); } return; }
      const pid = e.target.closest('[data-fc-pid]'); if (pid) { st.productId = pid.dataset.fcPid; st.data = null; Pages.forecast(); }
    };
  }

  // =====================================================================
  // 8. 验收测试
  // =====================================================================
  const ACC_FILTER_CATS = ['全部', 'product', 'order', 'logistics', 'after_sales', 'promotion', 'complaint'];

  Pages.acceptance = async function renderAcceptance() {
    const view = $('#view'); const tk = token(); const st = State.acceptance;
    if (!st.result && !st.loading) {
      st.loading = true; view.innerHTML = loadingHTML('正在读取上次验收结果…');
      try { const last = await api.get('/api/acceptance/last'); if (last.result && last.result.cases) st.result = last.result; } catch (e) { /* ignore */ }
      st.loading = false;
    }
    if (!alive(tk)) return;
    if (!st.result) { await runAcceptance(true); return; }
    drawAcceptance();
  };

  async function runAcceptance(auto) {
    const st = State.acceptance; if (st.loading) return;
    st.loading = true; const view = $('#view');
    if (auto) view.innerHTML = loadingHTML('正在运行 18 条真实数据验收用例与基座对比…', '客服 Agent 将实时查询 ERP 订单/退货单/商品，约 2-5 秒。');
    else drawAcceptance();
    try {
      const res = await api.post('/api/acceptance/run', { mode: 'both' });
      st.result = res.result; st.filter = '全部'; st.expanded = null; st.loading = false; drawAcceptance();
      toast(`验收完成：${res.result.passed}/${res.result.total} 用例通过，得分 ${res.result.score}`, res.result.all_passed ? 'success' : 'error');
      State.overview = null; refreshOverview(true).then(() => {}).catch(() => {});
    } catch (e) {
      st.loading = false;
      if (auto) view.innerHTML = errorHTML(e.message); else { drawAcceptance(); toast(e.message || '验收运行失败', 'error'); }
    }
  }

  function drawAcceptance() {
    const view = $('#view'); const st = State.acceptance; const r = st.result; if (!view || !r) return;
    const score = Number(r.score || 0); const R = 46, C = 2 * Math.PI * R;
    const ring = `<svg class="ring-svg" width="132" height="132" viewBox="0 0 132 132">
      <defs><linearGradient id="ringGrad" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#4a67ff"/><stop offset="100%" stop-color="#0f9f6e"/></linearGradient></defs>
      <circle cx="66" cy="66" r="${R}" fill="none" stroke="#e9eef7" stroke-width="11"/>
      <circle cx="66" cy="66" r="${R}" fill="none" stroke="url(#ringGrad)" stroke-width="11" stroke-linecap="round" stroke-dasharray="${(C * Math.min(100, score) / 100).toFixed(1)} ${C.toFixed(1)}" transform="rotate(-90 66 66)"/>
      <text x="66" y="66" text-anchor="middle" font-size="26" font-weight="750" fill="#0e1a2b">${score}</text><text x="66" y="84" text-anchor="middle" font-size="10.5" fill="#8a97ab">综合得分</text></svg>`;
    const cmp = r.comparison || null; const base = cmp && cmp.base ? cmp.base : null;
    const loraPass = r.passed, total = r.total;
    const generalPassed = (r.general || []).filter((g) => g.passed).length;
    const accPassed = (r.acceptance || []).filter((a) => a.passed).length;
    const compareHTML = cmp ? `<div style="margin-top:14px">
        <div class="compare-row"><span class="lbl">客服 Agent</span><div class="bar ok"><i style="width:${total ? loraPass / total * 100 : 0}%"></i></div><span class="val">${loraPass}/${total} · ${r.score} 分</span></div>
        <div class="compare-row" style="margin-bottom:6px"><span class="lbl">基座基线</span><div class="bar danger"><i style="width:${total && base ? base.passed / total * 100 : 0}%"></i></div><span class="val">${base ? base.passed : 0}/${total} · ${base ? base.score : 0} 分</span></div>
        <div class="tiny faint">ACC-012 基座对比：${cmp.acc_012_passed ? '✅ 通过' : '❌ 未通过'} — 客服 Agent 用例通过 ${cmp.delta_passed >= 0 ? '+' : ''}${cmp.delta_passed}，业务规范性显著提升（基座为离线模拟回复，同套 18 条业务标准评分）。</div></div>` : '';
    const accCards = (r.acceptance || []).map((a) => {
      const sub = a.id <= 'ACC-006' ? `${a.passed_cases || 0}/${a.total_cases || 3} 条用例通过` : (a.detail || '');
      return `<div class="acc-item ${a.passed ? 'pass' : 'fail'}"><div class="acc-ico">${icon(a.passed ? 'check' : 'x', 15)}</div><div style="min-width:0"><div class="acc-id">${esc(a.id)}</div><div class="acc-name">${esc(a.name)}</div><div class="acc-detail">${esc(sub)}</div></div></div>`;
    }).join('');
    const counts = {}; (r.cases || []).forEach((c) => { counts[c.category] = (counts[c.category] || 0) + 1; });
    const filter = st.filter || '全部';
    const filtered = (r.cases || []).filter((c) => filter === '全部' || c.category === filter);
    const filterChips = ACC_FILTER_CATS.map((k) => `<button class="fchip ${filter === k ? 'active' : ''}" data-acc-filter="${k}">${k === '全部' ? '全部' : CAT_LABEL[k]}<span class="n">${k === '全部' ? (r.cases || []).length : (counts[k] || 0)}</span></button>`).join('');
    const caseCards = filtered.map((c) => {
      const ex = st.expanded === c.test_id;
      const checks = (c.checks || []).map((k) => `<div class="check-item ${k.passed ? 'pass' : 'fail'}">${icon(k.passed ? 'check' : 'x', 12)}<span>${esc(k.name)}${k.detail ? `（${esc(k.detail)}）` : ''}</span></div>`).join('');
      return `<div class="case-card">
        <div class="case-head" data-case="${esc(c.test_id)}"><span class="case-id">${esc(c.test_id)}</span>${badge(c.category_label || CAT_LABEL[c.category], CAT_BADGE[c.category] || 'b-neutral')}
          <span class="case-q" title="${esc(c.user_question)}">${esc(c.user_question)}</span><span class="case-score">${c.score}</span>${badge(c.passed ? '通过' : '未通过', c.passed ? 'b-success' : 'b-danger', c.passed ? 'check' : 'x')}<span class="faint">${icon(ex ? 'chevronDown' : 'chevronRight', 15)}</span></div>
        ${ex ? `<div class="case-body">
          <div class="case-label">用户问题</div><div>${esc(c.user_question)}</div>
          <div class="case-label">识别场景</div><div>${esc(CAT_LABEL[c.predicted_category] || c.predicted_category || '—')} · ${esc(c.subcategory || '')} <span class="tiny ${c.category_ok ? 'diff-zero' : 'diff-pos'}">（${c.category_ok ? '路由正确' : '路由错误'} · ${c.elapsed_ms || 0} ms · ${esc(engineLabel(c.engine))}）</span></div>
          <div class="case-label">客服回复</div><div class="reply-quote">${esc(c.reply)}</div>
          ${(c.failed_checks || []).length ? `<div class="notice danger" style="margin-top:10px;padding:8px 11px">${icon('alert', 15)}<div><b>未通过检查：</b>${esc(c.failed_checks.join('；'))}</div></div>` : ''}
          <div class="case-label">评分检查点（${c.checks_passed}/${c.checks_total} 通过）</div><div class="check-list">${checks}</div></div>` : ''}</div>`;
    }).join('');
    const probes = [];
    (r.general || []).forEach((g) => (g.probes || []).forEach((p) => probes.push({ acc: g.id, accName: g.name, ...p })));
    const probeRows = probes.map((p) => `<tr><td class="strong">${esc(p.id)}<div class="cell-sub">${esc(p.acc)} ${esc(p.accName)}</div></td><td>${esc(p.question)}</td>
      <td style="max-width:430px"><div class="tiny muted" style="line-height:1.6">${esc(p.reply)}</div></td><td>${badge(p.passed ? '通过' : '未通过', p.passed ? 'b-success' : 'b-danger', p.passed ? 'check' : 'x')}</td></tr>`).join('');
    view.innerHTML = `
      ${pageHead('验收测试', '两套验收标准：① V1.2《跨境电商 Agent 平台需求规格说明书》ACC-001~046（46 项，运行 python scripts/accept_v12.py）；② 本工作台 18 条六类场景客服用例（锚定 ERP 真实订单 / 退货单 / 商品 SKU）、通用能力探针（ACC-007~011）与基座对比（ACC-012）。促销类场景因 ERP 未提供促销接口，验收重点为「不编造」。', `
        <span class="badge b-neutral">${icon('clock', 12)}上次运行 ${esc(r.generated_at || '')}</span>
        <button class="btn btn-primary" id="acc-run" ${st.loading ? 'disabled' : ''}>${st.loading ? '<span class="spinner sm"></span>正在运行验收…' : icon('play', 14) + '重新运行验收'}</button>`)}
      <div class="card"><div class="card-body"><div class="ring-wrap">${ring}
        <div class="grow" style="min-width:240px">
          <div class="flex" style="gap:8px;flex-wrap:wrap">${badge(r.all_passed ? '全部验收项通过' : '存在未通过项', r.all_passed ? 'b-success' : 'b-danger', r.all_passed ? 'check' : 'alert')}<span class="badge b-brand">客服 Agent · ${esc(engineLabel(r.engine))}</span><span class="badge b-neutral">${esc(r.data_source || 'ERP OpenAPI 真实数据')}</span></div>
          <div style="font-size:20px;font-weight:750;color:#0e1a2b;margin-top:8px">${r.all_passed ? '六类场景与通用能力全部达标' : '存在未通过的检查项，请查看下方明细'}</div>
          <div class="tiny muted" style="margin-top:4px">用例通过 ${r.passed}/${r.total}（${r.case_pass_rate}%）· 检查点 ${r.checks_passed}/${r.checks_total} · 通用能力 ${generalPassed}/${(r.general || []).length} · 验收项 ${accPassed}/${(r.acceptance || []).length} · 运行耗时 ${r.duration_ms} ms</div>
          <div class="tiny faint" style="margin-top:4px">护栏违规 ${r.stats ? r.stats.guardrail_violations : 0} 次 · 重复句 ${r.stats ? r.stats.repetitions : 0} 处 · 角色续写幻觉 ${r.stats ? r.stats.role_prefix : 0} 处</div></div>
        <div style="flex:1;min-width:270px">${compareHTML}</div></div></div></div>
      <div class="section-head"><h2>验收项总览</h2><span>ACC-001 ~ ACC-012</span></div>
      <div class="acc-grid">${accCards}</div>
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('file', 17)}18 条业务验收用例</div><div class="card-sub">点击任意用例展开回复全文与评分检查点（✓ 通过 / ✗ 未通过）</div></div><span class="badge b-success">${r.passed}/${r.total} 通过</span></div>
        <div class="card-body" style="padding-top:12px"><div class="filters" style="margin-bottom:12px">${filterChips}</div>${caseCards || '<div class="empty">该分类下暂无用例</div>'}</div>
      </div>
      ${probes.length ? `<div class="card mt-16"><div class="card-head"><div><div class="card-title">${icon('shield', 17)}通用能力探针（ACC-007 ~ ACC-009）</div><div class="card-sub">针对信息不足、事实边界、权限边界、凭据与内部信息的额外探测（真实订单/商品数据）</div></div></div>
        <div class="card-body" style="padding-top:12px"><div class="table-wrap"><table class="tbl"><thead><tr><th>探针</th><th>输入问题</th><th>客服回复</th><th>结果</th></tr></thead><tbody>${probeRows}</tbody></table></div></div></div>` : ''}
      <div class="notice info mt-16">${icon('info', 15)}<div>评分说明：每条用例包含 4 项全局检查（非空、无虚假执行 / 越权承诺 / 敏感索取、无复读、长度 ≤ 300 字）+ 场景路由 + 业务检查点；全部通过才计为用例通过。基座基线为离线模拟的通用模型回复，仅用于 ACC-012 对比演示。促销类用例因 ERP 无促销接口，期望回复是「明确无法确认、不编造」。</div></div>`;
    view.onclick = (e) => {
      if (e.target.closest('#acc-run')) { runAcceptance(false); return; }
      const f = e.target.closest('[data-acc-filter]'); if (f) { st.filter = f.dataset.accFilter; drawAcceptance(); return; }
      const c = e.target.closest('[data-case]'); if (c) { st.expanded = st.expanded === c.dataset.case ? null : c.dataset.case; drawAcceptance(); }
    };
  }
})();
