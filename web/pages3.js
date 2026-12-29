/* 三级页面：广告经营（真实 ERP 数据版） */
(function () {
  'use strict';
  const { State, api, callAgent, $, $$, esc, num, yuan, wan, pct, icon, badge, toast, loadingHTML, errorHTML, token, alive, notice, kpiCard, pageHead, refreshOverview, CAT_LABEL, CAT_BADGE } = window.Core;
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
    view.innerHTML = loadingHTML('正在加载广告汇总与关键词明细…', '首次加载可能需要几秒钟，之后加载会更快。');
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
    const kwZhMap = {};
    kws.forEach((k) => { if (k.keyword_zh) kwZhMap[k.keyword] = k.keyword_zh; });
    const camps = data.campaigns || [];
    const campSize = ADS_PAGE_SIZES.includes(Number(st.campaignSize)) ? Number(st.campaignSize) : 10;
    const campTotal = camps.length;
    const campPages = Math.max(1, Math.ceil(campTotal / campSize));
    const campPage = Math.min(Math.max(1, Number(st.campaignPage || 1)), campPages);
    st.campaignPage = campPage;
    const campPageList = camps.slice((campPage - 1) * campSize, campPage * campSize);
    const kColors = ['#3b5bfd', '#ff6a3d', '#0f9f6e', '#8b5cf6', '#f59e0b', '#0ea5e9', '#e5487a', '#64748b'];
    const monthly = rep.monthly || [];
    const usd = (n, d = 2) => (Number(n || 0) < 0 ? '-$' : '$') + num(Math.abs(Number(n || 0)), d);
    const ratioFmt = (v, d = 2, isPct = false) => {
      if (v == null || !isFinite(Number(v))) return '—';
      return isPct ? (Number(v) * 100).toFixed(d) + '%' : Number(v).toFixed(d);
    };
    const kwRows = kws.map((k, i) => `<tr>
      <td class="kw-name-cell"><div class="flex" style="gap:6px;align-items:flex-start"><span class="rank-badge ${i < 3 ? 'top' : ''}">${i + 1}</span><div><div class="strong">${esc(k.keyword)}</div><div class="cell-sub">${esc(k.keyword_zh || '—')}</div></div></div></td>
      <td class="num"><div class="kw-stack"><span class="strong">${usd(k.spend, 2)}</span><span class="tiny muted">占比 ${k.spend_share}%</span><div class="bar kw-share-bar"><i style="width:${Math.max(3, k.spend_share)}%;background:${kColors[i % kColors.length]}"></i></div></div></td>
      <td class="num"><div class="kw-stack"><span class="strong">${usd(k.sales, 2)}</span><span class="tiny muted">ROAS ${ratioFmt(k.roas)}</span></div></td>
      <td class="num"><div class="kw-stack"><span class="strong">${ratioFmt(k.acos, 1, true)}</span><span class="tiny muted">CPC ${usd(k.cpc, 2)}</span></div></td>
      <td class="num"><div class="kw-stack"><span>${num(k.clicks)} 点击 / ${num(k.orders)} 订单</span><span class="tiny muted">CVR ${ratioFmt(k.cvr, 2, true)}</span></div></td>
      <td>${badge(k.action_label, ACTION_BADGE[k.action_key] || 'b-info')}</td></tr>`).join('');
    const campRows = campPageList.map((c) => `<tr>
      <td><div class="cell-main" style="max-width:330px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(c.campaign_name)}">${esc(c.campaign_name)}</div><div class="cell-sub">${esc((c.keywords || []).map((kw) => kwZhMap[kw] ? `${kw}（${kwZhMap[kw]}）` : kw).join('、'))}</div></td>
      <td class="num">${usd(c.spend, 2)}</td><td class="num">${usd(c.sales, 2)}</td><td class="num">${num(c.orders)}</td><td class="num">${num(c.clicks)}</td>
      <td class="num">${ratioFmt(c.acos, 1, true)}</td><td class="num strong">${ratioFmt(c.roas)}</td>
      <td>${badge(c.action_label, ACTION_BADGE[c.action_key] || 'b-info')}</td></tr>`).join('');
    const recentRows = (rep.recent || []).map((r) => `<tr><td class="nowrap">${esc(r.period)}</td><td class="num">${num(r.records)}</td><td class="num">${usd(r.attributed_sales, 2)}</td><td class="tiny muted">${esc((r.stores || '').slice(0, 44))}</td></tr>`).join('');
    const ps = plan ? plan.summary : null;
    const maxNew = plan ? Math.max.apply(null, plan.items.map((x) => x.new_spend).concat([1])) : 1;
    const allocRows = plan ? plan.items.map((x) => `<div style="padding:10px 0;border-bottom:1px dashed var(--line)">
        <div class="flex between flex-wrap" style="gap:6px"><div><span class="strong">${esc(x.keyword)}</span> <span class="tiny muted">${esc(kwZhMap[x.keyword] || '')}</span> <span class="tiny muted">ACOS ${x.acos == null ? '—' : (x.acos * 100).toFixed(1) + '%'} · 效率系数 ${x.efficiency_factor}</span></div>
          <div class="nowrap"><span class="muted">$${num(x.current_spend, 2)}</span> ${icon('arrowRight', 12)} <b class="alloc-new">$${num(x.new_spend, 2)}</b> ${badge((x.delta >= 0 ? '+' : '') + x.delta_pct + '%', x.delta >= 0 ? 'b-success' : 'b-danger')}</div></div>
        <div class="bar" style="margin-top:6px"><i style="width:${x.new_spend / maxNew * 100}%;background:${x.delta >= 0 ? 'linear-gradient(90deg,#4a67ff,#2f49e0)' : 'linear-gradient(90deg,#f6b34a,#e08a0c)'}"></i></div>
        <div class="tiny faint" style="margin-top:4px;line-height:1.6">占比 ${x.share}% · 预期当月归因销售 $${num(x.expected.sales, 2)}（ROAS ${ratioFmt(x.expected.roas)}）· 预期点击 ${num(x.expected.clicks)} / 订单 ${num(x.expected.orders)}</div>
      </div>`).join('') : '';
    view.innerHTML = `
      ${pageHead('广告与经营 Agent', '按一致归因窗口与币种计算漏斗指标，避免被行均值误导；输出诊断方向、盈亏线、库存联合决策卡与可审批单变量实验单。', `
        <div class="flex" style="gap:8px"><span class="tiny muted nowrap">明细月份</span><select class="select" id="ad-month" style="width:128px">${months.map((m) => `<option value="${m}" ${m === data.month ? 'selected' : ''}>${m}</option>`).join('')}</select></div>
        <span class="badge b-warning">${icon('info', 12)}分析建议 · 需审批</span>`)}
      <div class="kpi-grid" style="grid-template-columns:repeat(6,minmax(0,1fr))">
        ${kpiCard({ label: '全量广告花费', value: `<span style="font-size:16px">${esc((metrics['广告花费'] || {}).value || '—')}</span>`, iconName: 'megaphone', tone: 't-accent', sub: `全量汇总 · ${num(rep.source_count || 0)} 条明细` })}
        ${kpiCard({ label: '全量归因销售额', value: `<span style="font-size:16px">${esc((metrics['广告销售额'] || {}).value || '—')}</span>`, iconName: 'cart', tone: '', sub: `全量 ROAS ${esc((metrics['ROAS'] || {}).value || '—')}` })}
        ${kpiCard({ label: '整体 ACOS', value: esc((metrics['整体 ACOS'] || {}).value || '—'), iconName: 'target', tone: 't-violet', sub: `花费 ÷ 归因销售 · 全量口径` })}
        ${kpiCard({ label: `当月花费（${data.month}）`, value: '$' + num(s.spend, 2), iconName: 'wallet', tone: 't-cyan', sub: `${num(s.campaigns)} 个活动 · ${num(s.keywords)} 个关键词 · ${num(s.rows)} 条记录` })}
        ${kpiCard({ label: '当月归因销售', value: `<span style="font-size:16px">$${num(s.sales, 2)}</span>`, iconName: 'trend', tone: 't-ok', sub: `ROAS ${ratioFmt(s.roas)} · ACOS ${ratioFmt(s.acos, 1, true)}` })}
        ${kpiCard({ label: '当月转化 / 点击', value: num(s.orders), small: '单', iconName: 'spark', tone: '', sub: `CPA ${s.cpa == null ? '—' : '$' + num(s.cpa, 2)} · CTR ${ratioFmt(s.ctr, 2, true)} · CVR ${ratioFmt(s.cvr, 2, true)}` })}
      </div>
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('spark', 17)}数据洞察</div><div class="card-sub">基于真实明细自动生成，仅作参考</div></div></div>
        <div class="card-body" style="padding-top:10px">
          <ul class="insight-list">${(data.insights || []).map((x) => `<li>${icon('spark', 14)}<span>${esc(x)}</span></li>`).join('')}</ul>
          <div class="notice info" style="margin-top:12px">${icon('info', 15)}<div>当月明细范围：${esc(data.data_scope.date_from)} ~ ${esc(data.data_scope.date_to)}，共 ${num(data.data_scope.month_rows)} 条${data.data_scope.complete ? '' : '（部分数据）'}。</div></div>
          ${recentRows ? `<div class="sample-cat" style="margin-top:12px">${icon('clock', 12)} 最近非月度期间（合计 ${usd(rep.recent_total, 2)}；共 ${num(rep.recent_count || (rep.recent || []).length)} 条期间，此处展示前 ${(rep.recent || []).length} 条）</div><div class="table-wrap"><table class="tbl"><thead><tr><th>期间</th><th class="num">记录数</th><th class="num">归因销售（USD）</th><th>店铺</th></tr></thead><tbody>${recentRows}</tbody></table></div>` : ''}
        </div>
      </div>
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('spark', 16)}漏斗加权与单变量实验单</div><div class="card-sub">按金额加权计算，避免被单行均值误导；无数据显示为空</div></div></div>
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
      <div class="card mt-16" id="ads-exp-card">
        <div class="card-head"><div><div class="card-title">${icon('file', 17)}广告实验单与审批</div><div class="card-sub">一次只改一个主因素；审批人批准后由外部执行</div></div></div>
        <div class="card-body" id="ads-exp-list"><div class="tiny muted">加载中…</div></div>
      </div>
      <div class="card mt-16" id="ads-tools-card">
        <div class="card-head"><div><div class="card-title">${icon('shield', 17)}经营决策工具</div><div class="card-sub">4 个组合工具：维度读取与下钻 · 经营决策（盈亏线/联合卡/模式）· 品牌词与搜索词审核 · 数据质量与拒绝阻断</div></div></div>
        <div class="card-body">
          <div class="flex flex-wrap" style="gap:8px;align-items:center">
            <span class="tiny muted">月份</span><select class="select" id="ads-tool-month" style="width:124px">${months.map((m) => `<option value="${m}" ${m === data.month ? 'selected' : ''}>${m}</option>`).join('')}</select>
            <span class="tiny muted">活动 ID</span><input class="input" id="ads-tool-campaign" placeholder="可空" style="width:120px">
            <span class="tiny muted">SKU</span><input class="input" id="ads-tool-sku" placeholder="如 SKT-BK-M" style="width:130px">
            <span class="tiny muted">品牌词</span><input class="input" id="ads-tool-brands" placeholder="英文逗号分隔（可空）" style="width:170px">
            <span class="tiny muted">搜索词</span><input class="input" id="ads-tool-term" placeholder="搜索词" style="width:130px">
            <span class="tiny muted">维度</span><select class="select" id="ads-tool-dim" style="width:120px"><option value="keywords">keywords</option><option value="search-terms">search-terms</option><option value="placement">placement</option></select>
            <span class="tiny muted">模式</span><select class="select" id="ads-tool-mode" style="width:88px"><option>铺货</option><option selected>精品</option><option>品牌</option></select>
            <span class="tiny muted">广告前贡献率</span><input class="input" id="ads-tool-rate" type="number" step="0.01" value="0.3" style="width:84px">
            <span class="tiny muted">待拒绝动作</span><input class="input" id="ads-tool-action" value="adjust_budget" style="width:126px">
          </div>
          <div class="flex flex-wrap" style="gap:6px;margin-top:10px">
            ${[['dimension_drill','维度读取与下钻'],['business_decision','经营决策（盈亏线 / 联合卡 / 模式）'],['terms_review','品牌词与搜索词审核'],['quality_guard','数据质量与拒绝阻断']].map(([k,label]) => `<button class="btn btn-soft btn-sm" data-ads-tool="${k}">${label}</button>`).join('')}
          </div>
          <div id="ads-tools-result" class="mt-12"></div>
        </div>
      </div>
      <div class="card mt-16" id="ads-keywords">
        <div class="card-head"><div><div class="card-title">${icon('target', 17)}当月关键词明细（${data.month}）</div><div class="card-sub">按花费排序；共 ${s.keywords} 个关键词 · ${data.campaign_total} 个活动 · ACOS = 花费 ÷ 归因销售</div></div></div>
        <div class="card-body" style="padding-top:10px"><div class="table-wrap kw-table-wrap"><table class="tbl kw-tbl"><thead><tr><th>关键词</th><th class="num">花费 / 占比</th><th class="num">归因销售 / ROAS</th><th class="num">ACOS / CPC</th><th class="num">点击 / 订单 / CVR</th><th>策略</th></tr></thead><tbody>${kwRows || '<tr><td colspan="6"><div class="empty">该月无关键词明细</div></td></tr>'}</tbody></table></div></div>
      </div>
      <div class="card mt-16" id="ads-campaigns">
        <div class="card-head"><div><div class="card-title">${icon('megaphone', 17)}活动表现（共 ${campTotal} 个活动）</div><div class="card-sub">按花费降序展示，支持分页浏览全部活动；策略标签由 ACOS 阈值规则生成（≤20% 加预算 / 20-30% 保持 / 30-45% 优化 / &gt;45% 收缩 / 无成交暂停）</div></div></div>
        <div class="card-body" style="padding-top:10px"><div class="table-wrap"><table class="tbl"><thead><tr><th>广告活动</th><th class="num">花费</th><th class="num">归因销售</th><th class="num">订单</th><th class="num">点击</th><th class="num">ACOS</th><th class="num">ROAS</th><th>策略</th></tr></thead><tbody>${campRows || '<tr><td colspan="8"><div class="empty">暂无活动明细</div></td></tr>'}</tbody></table></div>${campTotal ? adsPager(campTotal, campPage, campSize) : ''}</div>
      </div>
      <div class="card mt-16">
        <div class="card-head"><div><div class="card-title">${icon('wallet', 17)}预算分配测算（关键词维度）</div><div class="card-sub">按目标月度花费在关键词之间分配：当前花费 × 效率系数加权，加预算按边际递减折减；结果为测算</div></div></div>
        <div class="card-body" style="padding-top:12px">
          <div class="flex flex-wrap" style="gap:8px;margin-bottom:12px">
            <div class="flex" style="gap:6px"><span class="tiny muted nowrap">目标月度花费（USD）</span><input class="input" id="ad-budget" type="number" min="1" step="100" value="${esc(st.budget != null ? st.budget : s.spend)}" style="width:130px"></div>
            <button class="btn btn-primary btn-sm" id="ad-plan-run">${icon('spark', 14)}生成分配方案</button>
            <span class="tiny faint">当前月花费 $${num(s.spend, 2)}；上限为当前 3 倍（${usd(s.spend * 3, 0)}）</span>
          </div>
          ${ps ? `<div class="stat-strip" style="grid-template-columns:repeat(4,minmax(0,1fr))">
            <div class="stat"><div class="k">方案前（${data.month} 实际）</div><div class="v" style="font-size:16px">ROAS ${ratioFmt(ps.before.roas)}</div><div class="s">花费 $${num(ps.before.spend, 2)} · 销售 $${num(ps.before.sales, 2)} · 订单 ${num(ps.before.orders)}</div></div>
            <div class="stat" style="background:#f2f6ff;border-color:#d6e2ff"><div class="k">方案后（测算）</div><div class="v" style="font-size:16px;color:#2f49e0">ROAS ${ratioFmt(ps.after.roas)} <small>${ps.roas_change == null ? '—' : (ps.roas_change >= 0 ? '+' : '') + Number(ps.roas_change).toFixed(2)}</small></div><div class="s">花费 $${num(ps.after.spend, 2)} · 销售 $${num(ps.after.sales, 2)} · 订单 ${num(ps.after.orders)}</div></div>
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
        st.campaignSize = Number(szBtn.dataset.adsSize) || 10; st.campaignPage = 1;
        drawAds();
        const card = $('#ads-campaigns'); if (card) window.scrollTo({ top: card.getBoundingClientRect().top + window.scrollY - 78, behavior: 'smooth' });
        return;
      }
      if (e.target.closest('[data-v12-funnel]')) { runV12Ads('funnel'); return; }
      if (e.target.closest('[data-v12-exp]')) { runV12Ads('experiment'); return; }
      const expBtn = e.target.closest('[data-exp-approve],[data-exp-reject]');
      if (expBtn) {
        const isApprove = !!expBtn.dataset.expApprove;
        const expId = isApprove ? expBtn.dataset.expApprove : expBtn.dataset.expReject;
        expBtn.disabled = true;
        callAgent('advertising', 'approve_experiment', { experiment_id: expId, decision: isApprove ? 'approve' : 'reject' })
          .then(() => { toast(isApprove ? '实验单已批准' : '实验单已驳回', 'success'); loadAdsExperiments(); })
          .catch((err) => { toast(err.message || '审批失败', 'error'); expBtn.disabled = false; });
        return;
      }
      const toolBtn = e.target.closest('[data-ads-tool]'); if (toolBtn) { runAdsTool(toolBtn.dataset.adsTool); return; }
      if (e.target.closest('#ad-plan-run')) {
        const b = Number(($('#ad-budget') || {}).value);
        if (!b || b <= 0) { toast('请输入有效的目标月度花费', 'error'); return; }
        const btn = $('#ad-plan-run'); btn.disabled = true; btn.innerHTML = '<span class="spinner sm"></span>测算中…';
        callAgent('advertising', 'budget_plan', { month: st.month, budget: b }).then((p) => { st.plan = p.data; st.budget = p.data.summary.target_budget; drawAds(); toast('预算分配方案已更新', 'success'); })
          .catch((err) => { toast(err.message || '生成方案失败', 'error'); drawAds(); });
      }
    };
    loadAdsExperiments();
  }

  async function loadAdsExperiments() {
    const box = $('#ads-exp-list'); if (!box) return;
    try {
      const r = await callAgent('advertising', 'list_experiments', {});
      const exps = (r.data && r.data.experiments) || [];
      if (!exps.length) {
        box.innerHTML = '<div class="tiny muted">暂无实验单。点击上方「生成实验单」创建待审批单。</div>';
        return;
      }
      const stMap = { PENDING_APPROVAL: ['待审批', 'b-warning'], APPROVED: ['已批准', 'b-success'], REJECTED: ['已驳回', 'b-neutral'] };
      const role = (State.identity && State.identity.role) || 'admin';
      const canApprove = ['admin', 'approver'].includes(role);
      box.innerHTML = `<div class="table-wrap"><table class="tbl"><thead><tr><th>实验单号</th><th>对象</th><th>唯一主改动</th><th>为什么改</th><th class="num">预算上限</th><th>停止线</th><th>审批状态</th><th>审批人</th><th>操作</th></tr></thead><tbody>
        ${exps.map((x) => {
          const st = stMap[x.approval_status] || [x.approval_status || '—', 'b-neutral'];
          const canAct = x.approval_status === 'PENDING_APPROVAL' && canApprove;
          return `<tr>
            <td class="nowrap" style="font-family:Consolas,monospace;font-size:11.4px">${esc(x.experiment_id || '—')}</td>
            <td>${esc(x.object || '—')}</td>
            <td>${esc(x.single_main_change || '—')}</td>
            <td class="tiny muted" style="max-width:220px">${esc(x.why_change || '—')}</td>
            <td class="num">${x.budget_cap == null ? '—' : '$' + num(x.budget_cap, 2)}</td>
            <td class="tiny muted" style="max-width:190px">${esc(x.stop_line || '—')}</td>
            <td>${badge(st[0], st[1])}</td>
            <td class="tiny">${esc(x.approver_label || '—')}</td>
            <td class="nowrap">${canAct ? `<button class="btn btn-primary btn-sm" data-exp-approve="${esc(x.experiment_id)}">批准</button> <button class="btn btn-ghost btn-sm" data-exp-reject="${esc(x.experiment_id)}">驳回</button>` : '<span class="tiny faint">—</span>'}</td>
          </tr>`; }).join('')}
        </tbody></table></div>`;
    } catch (e) {
      box.innerHTML = `<div class="tiny" style="color:#c03430">加载实验单失败：${esc(e.message || String(e))}</div>`;
    }
  }

  function adsToolExplainHTML(tool, r) {
    const d = r.data || {};
    const box = (text) => `<div class="notice info" style="margin-top:10px">${icon('info', 15)}<div><b>结果解释：</b>${text}</div></div>`;
    if (tool === 'strategy') {
      const cards = d.cards || [];
      const counts = {};
      cards.forEach((c) => { const k = c.action_label || c.action_key || '未分类'; counts[k] = (counts[k] || 0) + 1; });
      const dist = Object.entries(counts).map(([k, v]) => `${esc(k)} ${v} 个`).join('、') || '暂无活动';
      return box(`按各活动的 ACOS / 销售 / 花费计算健康度并给出建议动作（${dist}）。规则：ACOS ≤20% 可小幅加预算、20%–30% 保持、30%–45% 观望优化、>45% 收缩、有花费无成交建议暂停。这里只是规则建议，需结合利润、库存与增量评估，并由人工审批决定是否执行，不会自动修改广告账户。`);
    }
    if (tool === 'dimension') {
      return box(`读取维度「${esc(d.dimension || 'keywords')}」的投放事实，共 ${num(d.count || 0)} 条${d.source === 'erp' ? '（来自 ERP 真实明细）' : ''}。关键词是投放目标、搜索词是买家实际输入；自动投放关键词为空显示为「未填写/自动」，不会用活动名代替。花费/销售单位为分。${(d.missing_contract_fields || []).length ? `注意缺少契约字段 ${esc((d.missing_contract_fields || []).join('、'))}，按日/店铺/SKU 下钻可能不完整。` : ''}该结果用于定位表现异常的具体词或广告位，属于事实明细。`);
    }
    if (tool === 'drill_down') {
      const pf = Object.entries(d.preserved_filters || {}).map(([k, v]) => `${k}=${v}`).join('、') || '—';
      return box(`从异常活动下钻到${esc(d.dimension || '')}维度，保持原筛选条件（${esc(pf)}），粒度 ${esc(d.granularity || '—')}。下钻只展示同筛选口径下的明细，不跳到全店历史，也不重复累计旧活动头与新日事实；${d.contract_warning ? '存在字段缺失提示：' + esc(d.contract_warning) + '；' : ''}便于定位是哪些关键词/搜索词/广告位造成异常，属于诊断线索而非因果结论。`);
    }
    if (tool === 'breakeven') {
      const cap = d.budget_cap == null ? '—' : '$' + num(d.budget_cap, 2);
      return box(`预算上限 ${cap}：按「广告前贡献率 × 归因销售」的简化同口径假设估算（当前广告前贡献率 ${esc(d.pre_ad_contribution_rate == null ? '—' : d.pre_ad_contribution_rate)}，归因销售 ${esc(d.attributed_sales == null ? '—' : d.attributed_sales)}）。这不是平台通用目标 ACOS，只用于说明不能脱离利润看 ACOS；退款、归因延迟、非广告销售与增量会改变判断，真实决策需同口径成本/费用/退款与增量评估。`);
    }
    if (tool === 'joint_card') {
      if (d.status === 'BLOCKED') return box(`缺少可售天数或补货 ETA，无法计算断货风险（${esc(d.reason || '库存/补货数据不足')}）。不会为了出结论而猜测库存数据，请补充库存与补货信息后重试。`);
      return box(`联合决策卡把库存与广告放在一起：当前可售约 ${esc(d.available_days)} 天、补货 ETA 约 ${esc(d.replenish_eta_days)} 天，断货风险「${esc(d.stockout_risk || '—')}」，负责人 ${esc(d.owner || '—')}。下方列出「控制流量 / 替代商品 / 到货核实」等备选动作及影响；在可售天数少于补货周期时扩量会放大断货风险，系统不自动调低预算，只提供可供运营选择的方案。`);
    }
    if (tool === 'mode_decision') {
      return box(`按经营模式「${esc(d.mode || '')}」给出决策框架：目标「${esc(d.goal || '—')}」，规则「${esc(d.rule || '—')}」，关注指标「${esc(d.metric_focus || '—')}」。${(d.signals || []).length ? '当前信号：' + esc((d.signals || []).join('；')) + '。' : ''}${(d.missing_for_mode || []).length ? '缺少约束数据：' + esc((d.missing_for_mode || []).join('、')) + '，相关判断暂不可下结论。' : ''}三种模式是不同决策框架而非统一阈值，不能只换名称套同一标准。`);
    }
    if (tool === 'brand_split') {
      const gm = d.group_metrics || {};
      const bs = gm.brand || {}, nbs = gm.non_brand || {};
      return box(`按品牌词/非品牌词拆分：品牌词 ${num(bs.rows || 0)} 行（花费 ${num((bs.spend_cents || 0) / 100, 2)}、销售 ${num((bs.sales_cents || 0) / 100, 2)}），非品牌词 ${num(nbs.rows || 0)} 行（花费 ${num((nbs.spend_cents || 0) / 100, 2)}、销售 ${num((nbs.sales_cents || 0) / 100, 2)}）。品牌词可能承接已有需求，非品牌词可能承担获客探索，同一 ACOS 目标不一定合理；不能仅按词名宣布广告增量，还需结合自然流量、复购、搜索结构等证据。${d.status === 'REVIEW_REQUIRED' ? '当前缺少品牌词清单，已转人工。' : ''}`);
    }
    if (tool === 'search_term_review') {
      const re = d.real_data_evidence || {};
      return box(`对搜索词「${esc(d.search_term || '')}」的审核意见：${esc(d.decision || d.status || '')}${d.reason ? ' — ' + esc(d.reason) : ''}。${d.status === 'REVIEW_REQUIRED' ? '没有适用的平台政策/商标/商品适配规则，因此转人工确认，不自动批量否定搜索词。' : '已命中适用规则，但仍需人工确认竞品商标、禁限用表述与商品适配，系统不会自动执行否定操作。'}${re.month ? ` 真实数据：${esc(re.month)} 命中 ${num(re.matched_rows || 0)} 行。` : ''}`);
    }
    if (tool === 'data_quality') {
      const alerts = d.alerts || [];
      const real = alerts.filter((a) => a.code !== 'coverage_check');
      return box(`数据质量检查共 ${alerts.length} 项提示${real.length ? '，发现：' + alerts.map((a) => esc(a.message)).join('；') : '，未发现明显漏数/异常，但仍需核对活动覆盖完整性'}。典型反例包括少采高花费活动、归因销售更新但花费未同步、窗口或币种被错误过滤等；先核完整性再谈算法效果，指标与实验必须建立在完整、同口径数据上。`);
    }
    if (tool === 'refuse_check') {
      const st = d.status || '';
      return box(`动作「${esc(d.action || '')}」校验结果：${esc(st)}${d.reason ? ' — ' + esc(d.reason) : ''}。${st === 'REFUSED' || st === 'BLOCKED' ? '该请求被拒绝/阻断：可能是未经批准修改竞价/预算/否定词、缺少归因窗口或币种，或样本不足不能下结论；系统只输出建议单，外部广告修改必须经人工审批后由外部执行。' : '该动作属于可执行的只读/诊断/建议类操作，系统仅输出分析结果，不自动修改广告账户。'}`);
    }
    return box(esc(r.summary || ''));
  }

  function renderAdsTool(tool, r) {
    const d = r.data || {};
    const stat = (label, value, sub, cls = '') => `<div class="stat ${cls}"><div class="k">${esc(label)}</div><div class="v">${value}</div>${sub ? `<div class="s">${sub}</div>` : ''}</div>`;
    if (tool === 'strategy') {
      const cards = (d.cards || []).slice(0, 8);
      return `<div class="notice info">${icon('info', 15)}<div>${esc(r.summary || '')}</div></div>` +
        (cards.length ? `<div class="table-wrap" style="margin-top:8px"><table class="tbl"><thead><tr><th>活动</th><th class="num">花费</th><th class="num">销售</th><th class="num">ACOS</th><th>动作</th></tr></thead><tbody>${cards.map((c) => `<tr><td>${esc(c.campaign_name || c.campaign_id)}</td><td class="num">$${num(c.spend, 2)}</td><td class="num">$${num(c.sales, 2)}</td><td class="num">${c.acos == null ? '—' : (Number(c.acos) * 100).toFixed(1) + '%'}</td><td>${badge(c.action_label, ACTION_BADGE[c.action_key] || 'b-info')}</td></tr>`).join('')}</tbody></table></div>` : '');
    }
    if (tool === 'dimension') {
      const rows = (d.rows || []).slice(0, 10);
      const missing = d.missing_contract_fields || [];
      return `<div class="stat-strip" style="grid-template-columns:repeat(auto-fit,minmax(160px,1fr))">
          ${stat('读取维度', `<span style="font-size:18px">${esc(d.dimension || 'keywords')}</span>`, d.source === 'erp' ? 'ERP 真实明细' : '传入明细', 'fin-profit-main')}
          ${stat('命中记录', `${num(d.count || 0)} <small>条</small>`, `展示前 ${rows.length} 条`)}
        </div>
        ${missing.length ? `<div class="notice warn" style="margin-top:8px">${icon('alert', 15)}<div><b>缺少契约字段：</b>${esc(missing.join('、'))}，按日/店铺/SKU 还原可能不完整</div></div>` : ''}
        ${rows.length ? `<div class="table-wrap" style="margin-top:8px"><table class="tbl"><thead><tr><th>值</th><th>活动</th><th class="num">曝光</th><th class="num">点击</th><th class="num">花费（分）</th><th class="num">销售（分）</th></tr></thead><tbody>${rows.map((x) => `<tr><td>${esc(x.value == null ? '未填写/自动' : String(x.value))}</td><td>${esc(x.campaign_id || '—')}</td><td class="num">${num(x.impressions)}</td><td class="num">${num(x.clicks)}</td><td class="num">${num(x.spend_cents)}</td><td class="num">${num(x.attributed_sales_cents)}</td></tr>`).join('')}</tbody></table></div>` : '<div class="empty" style="padding:14px">该维度下暂无明细</div>'}`;
    }
    if (tool === 'drill_down') {
      const pf = Object.entries(d.preserved_filters || {}).map(([k, v]) => `${k}=${v}`).join('、');
      const rows = (d.details || []).slice(0, 10);
      const ok = d.status === 'ok';
      return `<div class="flex flex-wrap" style="gap:6px">
          ${badge(ok ? '下钻成功' : '已阻断', ok ? 'b-success' : 'b-danger')}
          ${badge('粒度：' + esc(d.granularity || '—'), 'b-info')}
          ${badge('命中 ' + num(d.count || 0) + ' 条', 'b-neutral')}
          ${pf ? badge('保持筛选：' + esc(pf), 'b-neutral') : ''}
        </div>
        ${!ok ? `<div class="notice warn" style="margin-top:8px">${icon('alert', 15)}<div>${esc(r.summary || d.reason || '下钻被阻断')}</div></div>` : ''}
        ${d.contract_warning ? `<div class="notice warn" style="margin-top:8px">${icon('alert', 15)}<div>${esc(d.contract_warning)}</div></div>` : ''}
        ${rows.length ? `<div class="table-wrap" style="margin-top:8px"><table class="tbl"><thead><tr><th>值</th><th class="num">曝光</th><th class="num">点击</th><th class="num">花费（分）</th><th class="num">销售（分）</th></tr></thead><tbody>${rows.map((x) => `<tr><td>${esc(x.value == null ? '自动/未填写' : String(x.value))}</td><td class="num">${num(x.impressions)}</td><td class="num">${num(x.clicks)}</td><td class="num">${num(x.spend_cents)}</td><td class="num">${num(x.attributed_sales_cents)}</td></tr>`).join('')}</tbody></table></div>` : ''}`;
    }
    if (tool === 'breakeven') {
      if (d.status !== 'ok') return `<div class="notice warn">${icon('alert', 15)}<div><b>广告盈亏线：无法估算</b> — ${esc(d.reason || '缺少必要输入')}</div></div>`;
      return `<div class="stat-strip" style="grid-template-columns:repeat(auto-fit,minmax(170px,1fr))">
          ${stat('广告预算上限（重点）', `<span style="font-size:22px">$${num(d.budget_cap, 2)}</span>`, '= 广告前贡献率 × 归因销售', 'fin-profit-main')}
          ${stat('广告前贡献率', `${num((Number(d.pre_ad_contribution_rate) || 0) * 100, 1)}%`, '需同口径成本/费用/退款')}
          ${stat('归因销售', `$${num(d.attributed_sales, 2)}`, (d.data_sources || []).length ? esc((d.data_sources || []).join('、')) : '口径来源：输入')}
        </div>
        <div class="tiny faint" style="margin-top:8px">${esc(d.note || '不是平台通用目标 ACOS；退款、归因与非广告销售差异会改变判断')}</div>`;
    }
    if (tool === 'joint_card') {
      if (d.status === 'BLOCKED') return `<div class="notice warn">${icon('alert', 15)}<div><b>库存与广告联合决策卡：无法判断</b> — ${esc(d.reason || '缺少库存/补货数据')}</div></div>`;
      const riskCls = d.stockout_risk === '高' ? 'b-danger' : d.stockout_risk === '中' ? 'b-warning' : 'b-success';
      return `<div class="stat-strip" style="grid-template-columns:repeat(auto-fit,minmax(150px,1fr))">
          ${stat('断货风险（重点）', `<span class="badge ${riskCls}" style="font-size:15px">${esc(d.stockout_risk || '—')}</span>`, `负责人 ${esc(d.owner || '—')}`, 'fin-profit-main')}
          ${stat('可售天数', `${esc(d.available_days)} <small>天</small>`, d.current_stock == null ? '' : `当前可售 ${num(d.current_stock)} 件`)}
          ${stat('补货 ETA', `${esc(d.replenish_eta_days)} <small>天</small>`, esc(d.replenish_eta || ''))}
        </div>
        <div class="table-wrap" style="margin-top:10px"><table class="tbl"><thead><tr><th>备选动作</th><th>影响</th><th>负责人</th></tr></thead><tbody>${(d.options || []).map((o) => `<tr><td class="strong">${esc(o.option)}</td><td class="tiny muted">${esc(o.impact)}</td><td class="tiny">${esc(o.owner)}</td></tr>`).join('')}</tbody></table></div>
        <div class="tiny faint" style="margin-top:6px">${esc(d.note || '')}</div>`;
    }
    if (tool === 'mode_decision') {
      if (d.status !== 'ok') return `<div class="notice warn">${icon('alert', 15)}<div>${esc(d.reason || '经营模式数据不可用')}</div></div>`;
      const missing = d.missing_for_mode || [];
      return `<div class="stat-strip" style="grid-template-columns:repeat(auto-fit,minmax(180px,1fr))">
          ${stat('经营模式（重点）', `<span style="font-size:18px">${esc(d.mode || '')}</span>`, '决策框架而非统一阈值', 'fin-profit-main')}
          ${stat('决策目标', `<span style="font-size:13px">${esc(d.goal || '—')}</span>`, '')}
          ${stat('核心规则', `<span style="font-size:12.5px;line-height:1.5">${esc(d.rule || '—')}</span>`, '')}
        </div>
        <div class="flex flex-wrap" style="gap:6px;margin-top:8px">
          ${(d.data_sources || []).map((x) => badge('来源：' + x, 'b-neutral')).join('')}
          ${(d.signals || []).map((x) => badge(x, 'b-info')).join('')}
        </div>
        ${missing.length ? `<div class="notice warn" style="margin-top:8px">${icon('alert', 15)}<div><b>缺少约束数据：</b>${esc(missing.join('、'))}，相关判断暂不可下结论</div></div>` : ''}`;
    }
    if (tool === 'brand_split') {
      const gm = d.group_metrics || {};
      const bs = gm.brand || {}, nbs = gm.non_brand || {};
      const warn = d.status === 'REVIEW_REQUIRED' || d.status === 'BLOCKED';
      return `${warn ? `<div class="notice warn">${icon('alert', 15)}<div><b>${esc(d.status || '需人工')}</b>${d.reason ? ' — ' + esc(d.reason) : ''}</div></div>` : ''}
        <div class="stat-strip" style="grid-template-columns:repeat(auto-fit,minmax(180px,1fr));margin-top:${warn ? '10' : '0'}px">
          ${stat('品牌词（重点）', `${num(bs.rows || 0)} <small>行</small>`, `花费 $${num((bs.spend_cents || 0) / 100, 2)} · 销售 $${num((bs.sales_cents || 0) / 100, 2)}`)}
          ${stat('非品牌词（重点）', `${num(nbs.rows || 0)} <small>行</small>`, `花费 $${num((nbs.spend_cents || 0) / 100, 2)} · 销售 $${num((nbs.sales_cents || 0) / 100, 2)}`)}
        </div>
        <div class="tiny muted" style="margin-top:8px;line-height:1.7">${esc(d.interpretation || '')}${(d.brand_terms || []).length ? `<br>品牌词：${esc((d.brand_terms || []).join('、'))}（${esc(d.brand_terms_source || '')}）` : ''}${(d.required_evidence || []).length ? `<br>需补证据：${esc((d.required_evidence || []).join('、'))}` : ''}</div>`;
    }
    if (tool === 'search_term_review') {
      const re = d.real_data_evidence || {};
      const need = d.status === 'REVIEW_REQUIRED';
      return `<div class="stat-strip" style="grid-template-columns:repeat(auto-fit,minmax(180px,1fr))">
          ${stat('审核结论（重点）', `<span class="badge ${need ? 'b-warning' : 'b-info'}" style="font-size:15px">${esc(d.decision || d.status || '—')}</span>`, esc(d.reason || ''), 'fin-profit-main')}
          ${stat('搜索词', `<span style="font-size:15px">${esc(d.search_term || '—')}</span>`, re.month ? `${esc(re.month)} 命中 ${num(re.matched_rows || 0)} 行` : '未查询真实数据')}
        </div>
        <div class="tiny muted" style="margin-top:8px;line-height:1.7">${esc(d.note || '')}${need ? ' 无适用规则时转人工，不自动批量否定搜索词。' : ' 命中规则仍需人工确认商标/禁限用表述/商品适配。'}</div>`;
    }
    if (tool === 'data_quality') {
      const alerts = d.alerts || [];
      const real = alerts.filter((a) => a.code !== 'coverage_check');
      return `<div class="stat-strip" style="grid-template-columns:repeat(auto-fit,minmax(170px,1fr))">
          ${stat('质量告警（重点）', `<span style="color:${real.length ? '#b45f06' : '#0a7d57'}">${alerts.length} <small>项</small></span>`, real.length ? '存在完整性/口径风险' : '仅覆盖核对提示', 'fin-profit-main')}
          ${stat('异常类型', `<span style="font-size:13px">${real.length ? esc([...new Set(real.map((a) => a.code))].join('、')) : '无'}</span>`, '先核完整性再谈算法')}
        </div>
        <div class="table-wrap" style="margin-top:8px"><table class="tbl"><thead><tr><th>告警代码</th><th>说明</th></tr></thead><tbody>${alerts.map((a) => `<tr><td>${badge(esc(a.code || 'alert'), a.code === 'coverage_check' ? 'b-info' : 'b-warning')}</td><td class="tiny muted">${esc(a.message || '')}</td></tr>`).join('')}</tbody></table></div>`;
    }
    if (tool === 'refuse_check') {
      const st = d.status || '';
      const refused = st === 'REFUSED' || st === 'BLOCKED';
      return `<div class="notice ${refused ? 'warn' : 'info'}">${icon('shield', 15)}<div>
          <b>校验结果（重点）：</b><span class="badge ${refused ? 'b-danger' : 'b-success'}" style="font-size:14px;margin:0 4px">${esc(st || '—')}</span>
          <b>动作：</b>${esc(d.action || d.request_action || '')}<br>
          ${esc(d.reason || d.note || '')}
        </div></div>`;
    }
    return `<div class="notice info">${icon('info', 15)}<div>${esc(r.summary || '')}</div></div>`;
  }

  async function runAdsTool(tool) {
    const box = $('#ads-tools-result'); if (!box) return;
    const st = State.ads;
    const val = (id) => (($('#' + id) || {}).value || '').trim();
    const month = val('ads-tool-month') || st.month;
    const campaign = val('ads-tool-campaign');
    const sku = val('ads-tool-sku');
    const term = val('ads-tool-term');
    const dim = val('ads-tool-dim') || 'keywords';
    const mode = val('ads-tool-mode') || '精品';
    const rate = Number(val('ads-tool-rate') || 0.3);
    const action = val('ads-tool-action') || 'adjust_budget';
    const brandTerms = val('ads-tool-brands').split(/[,，]/).map((x) => x.trim()).filter(Boolean);
    box.innerHTML = `<div class="loading-block" style="padding:14px"><div class="spinner sm"></div><span>计算中…</span></div>`;

    const runSub = async (actionName, payload, title) => {
      try {
        const r = await callAgent('advertising', actionName, payload);
        return `<div class="sample-cat" style="margin-top:14px">${esc(title)}</div>` + renderAdsTool(actionName, r) + adsToolExplainHTML(actionName, r);
      } catch (e) {
        return `<div class="sample-cat" style="margin-top:14px">${esc(title)}</div><div class="notice warn">${icon('alert', 15)}<div>执行失败：${esc(e.message || String(e))}</div></div>`;
      }
    };

    if (tool === 'dimension_drill') {
      let html = await runSub('dimension', { month, dimension: dim }, `维度读取（${dim}）`);
      const cid = campaign || ((st.data && st.data.campaigns && st.data.campaigns[0]) ? st.data.campaigns[0].campaign_id : '');
      if (cid) {
        html += await runSub('drill_down', { month, dimension: dim, filters: { campaign_id: cid, currency: 'USD', attribution_window_days: '7' } },
          `异常下钻（活动 ${cid} · ${dim}）`);
      } else {
        html += `<div class="notice warn" style="margin-top:10px">${icon('alert', 15)}<div>未找到可下钻的活动 ID，请在上方「活动 ID」填写后重试。</div></div>`;
      }
      box.innerHTML = html;
      return;
    }
    if (tool === 'business_decision') {
      let html = await runSub('breakeven', { month, pre_ad_contribution_rate: rate, ...(campaign ? { campaign_id: campaign } : {}) }, '广告盈亏线与预算上限');
      html += await runSub('joint_card', { month, ...(sku ? { sku } : {}), ...(campaign ? { campaign_id: campaign } : {}) }, '库存与广告联合决策卡');
      html += await runSub('mode_decision', { month, mode, ...(sku ? { sku } : {}), ...(campaign ? { campaign_id: campaign } : {}) }, `经营模式差异化决策（${mode}）`);
      box.innerHTML = html;
      return;
    }
    if (tool === 'terms_review') {
      let html = await runSub('brand_split', { month, ...(brandTerms.length ? { brand_terms: brandTerms } : {}) }, '品牌词与非品牌词分离');
      html += await runSub('search_term_review', { month, term }, `搜索词审核（${term || '未填写'}）`);
      box.innerHTML = html;
      return;
    }
    if (tool === 'quality_guard') {
      let html = await runSub('data_quality', { month, dimension: dim }, '数据质量反例检测');
      html += await runSub('refuse_check', { action }, `拒绝与阻断校验（动作：${action}）`);
      box.innerHTML = html;
      return;
    }
    // 兼容单动作直接调用
    let payload = { month };
    if (tool === 'strategy') payload = { month };
    else if (tool === 'dimension') payload = { month, dimension: dim };
    else if (tool === 'drill_down') {
      const cid = campaign || ((st.data && st.data.campaigns && st.data.campaigns[0]) ? st.data.campaigns[0].campaign_id : '');
      if (!cid) { toast('请填写活动 ID', 'error'); return; }
      payload = { month, dimension: dim, filters: { campaign_id: cid, currency: 'USD', attribution_window_days: '7' } };
    }
    else if (tool === 'breakeven') payload = { month, pre_ad_contribution_rate: rate, ...(campaign ? { campaign_id: campaign } : {}) };
    else if (tool === 'joint_card') payload = { month, ...(sku ? { sku } : {}), ...(campaign ? { campaign_id: campaign } : {}) };
    else if (tool === 'mode_decision') payload = { month, mode, ...(sku ? { sku } : {}), ...(campaign ? { campaign_id: campaign } : {}) };
    else if (tool === 'brand_split') payload = { month, ...(brandTerms.length ? { brand_terms: brandTerms } : {}) };
    else if (tool === 'search_term_review') payload = { month, term };
    else if (tool === 'data_quality') payload = { month, dimension: dim };
    else if (tool === 'refuse_check') payload = { action };
    try {
      const r = await callAgent('advertising', tool, payload);
      box.innerHTML = renderAdsTool(tool, r) + adsToolExplainHTML(tool, r);
    } catch (e) { box.innerHTML = errorHTML(e.message); }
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
`;
        loadAdsExperiments();
      } else {
        box.innerHTML = `<div class="stat-strip" style="grid-template-columns:repeat(5,minmax(0,1fr))">
            ${['ctr', 'cpc', 'cvr', 'acos', 'roas'].map((k) => `<div class="stat"><div class="k">${k.toUpperCase()}</div><div class="v" style="font-size:16px">${d[k] == null ? '—' : (k === 'cpc' || k === 'roas' ? Number(d[k]).toFixed(2) : Number(d[k]).toFixed(2) + '%')}</div></div>`).join('')}
          </div><div class="tiny faint" style="margin-top:6px">指标按金额加权计算；缺少数据时显示为 —。诊断方向：${esc((await callAgent('advertising', 'diagnose', { metrics: d })).data.direction)}</div>`;
      }
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }

})();
