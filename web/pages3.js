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
      ${pageHead('广告与经营 Agent', '按一致归因窗口与币种计算漏斗指标，避免被行均值误导；输出诊断方向、盈亏线、库存联合决策卡与可审批单变量实验单，只出建议单，不自动调整广告账户。', `
        <div class="flex" style="gap:8px"><span class="tiny muted nowrap">明细月份</span><select class="select" id="ad-month" style="width:128px">${months.map((m) => `<option value="${m}" ${m === data.month ? 'selected' : ''}>${m}</option>`).join('')}</select></div>
        <span class="badge b-warning">${icon('info', 12)}只读分析 · 不自动投放</span>`)}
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
        <div class="card-head"><div><div class="card-title">${icon('spark', 16)}漏斗加权与单变量实验单</div><div class="card-sub">按金额加权计算，避免被单行均值误导；无数据显示为空；只出可审批实验单，不自动改广告平台</div></div></div>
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
        <div class="card-head"><div><div class="card-title">${icon('file', 17)}广告实验单与审批</div><div class="card-sub">一次只改一个主因素；审批人批准后由外部执行，平台不自动修改广告账户</div></div></div>
        <div class="card-body" id="ads-exp-list"><div class="tiny muted">加载中…</div></div>
      </div>
      <div class="card mt-16" id="ads-tools-card">
        <div class="card-head"><div><div class="card-title">${icon('shield', 17)}经营决策工具</div><div class="card-sub">策略、维度、下钻、盈亏线、联合决策卡、经营模式、品牌词与搜索词、数据质量与拒绝阻断</div></div></div>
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
            ${[['strategy','策略建议'],['dimension','维度读取'],['drill_down','异常下钻'],['breakeven','广告盈亏线'],['joint_card','联合决策卡'],['mode_decision','经营模式'],['brand_split','品牌词分离'],['search_term_review','搜索词审核'],['data_quality','数据质量'],['refuse_check','拒绝阻断']].map(([k,label]) => `<button class="btn btn-soft btn-sm" data-ads-tool="${k}">${label}</button>`).join('')}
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
        <div class="card-head"><div><div class="card-title">${icon('wallet', 17)}预算分配测算（关键词维度）</div><div class="card-sub">按目标月度花费在关键词之间分配：当前花费 × 效率系数加权，加预算按边际递减折减；结果为测算，不修改广告平台</div></div></div>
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

  function renderAdsTool(tool, r) {
    const d = r.data || {};
    if (tool === 'strategy') {
      const cards = (d.cards || []).slice(0, 8);
      return `<div class="notice info">${icon('info', 15)}<div>${esc(r.summary || '')}</div></div>` +
        (cards.length ? `<div class="table-wrap" style="margin-top:8px"><table class="tbl"><thead><tr><th>活动</th><th class="num">花费</th><th class="num">销售</th><th class="num">ACOS</th><th>动作</th></tr></thead><tbody>${cards.map((c) => `<tr><td>${esc(c.campaign_name || c.campaign_id)}</td><td class="num">$${num(c.spend, 2)}</td><td class="num">$${num(c.sales, 2)}</td><td class="num">${c.acos == null ? '—' : (Number(c.acos) * 100).toFixed(1) + '%'}</td><td>${badge(c.action_label, ACTION_BADGE[c.action_key] || 'b-info')}</td></tr>`).join('')}</tbody></table></div>` : '');
    }
    if (tool === 'dimension') {
      const rows = (d.rows || []).slice(0, 8);
      return `<div class="notice info">${icon('info', 15)}<div>维度 ${esc(d.dimension || '')}：共 ${num(d.count || 0)} 条${d.source === 'erp' ? '（真实明细）' : ''}${(d.missing_contract_fields || []).length ? `；缺少字段：${esc((d.missing_contract_fields || []).join('、'))}` : ''}</div></div>` +
        (rows.length ? `<div class="table-wrap" style="margin-top:8px"><table class="tbl"><thead><tr><th>值</th><th>活动</th><th class="num">曝光</th><th class="num">点击</th><th class="num">花费（分）</th><th class="num">销售（分）</th></tr></thead><tbody>${rows.map((x) => `<tr><td>${esc(x.value == null ? '未填写/自动' : String(x.value))}</td><td>${esc(x.campaign_id || '—')}</td><td class="num">${num(x.impressions)}</td><td class="num">${num(x.clicks)}</td><td class="num">${num(x.spend_cents)}</td><td class="num">${num(x.attributed_sales_cents)}</td></tr>`).join('')}</tbody></table></div>` : '');
    }
    if (tool === 'drill_down') {
      const pf = Object.entries(d.preserved_filters || {}).map(([k, v]) => `${k}=${v}`).join('，');
      const rows = (d.details || []).slice(0, 8);
      return `<div class="notice ${d.status === 'ok' ? 'info' : 'warn'}">${icon('info', 15)}<div>${esc(r.summary || '')}；粒度：${esc(d.granularity || '—')}${pf ? '；保持筛选：' + esc(pf) : ''}${d.contract_warning ? '；' + esc(d.contract_warning) : ''}</div></div>` +
        (rows.length ? `<div class="table-wrap" style="margin-top:8px"><table class="tbl"><thead><tr><th>值</th><th class="num">曝光</th><th class="num">点击</th><th class="num">花费（分）</th><th class="num">销售（分）</th></tr></thead><tbody>${rows.map((x) => `<tr><td>${esc(x.value == null ? '自动/未填写' : String(x.value))}</td><td class="num">${num(x.impressions)}</td><td class="num">${num(x.clicks)}</td><td class="num">${num(x.spend_cents)}</td><td class="num">${num(x.attributed_sales_cents)}</td></tr>`).join('')}</tbody></table></div>` : '');
    }
    if (tool === 'breakeven') {
      return `<div class="notice ${d.status === 'ok' ? 'info' : 'warn'}">${icon('info', 15)}<div><b>预算上限：</b>${d.budget_cap == null ? '—' : '$' + num(d.budget_cap, 2)}${d.reason ? '；' + esc(d.reason) : ''}${(d.data_sources || []).length ? '；数据来源：' + esc(d.data_sources.join('、')) : ''}${d.note ? '<br>' + esc(d.note) : ''}</div></div>`;
    }
    if (tool === 'joint_card') {
      if (d.status === 'BLOCKED') return `<div class="notice warn">${icon('alert', 15)}<div>${esc(d.reason || '缺少库存/补货数据')}</div></div>`;
      return `<div class="notice info">${icon('info', 15)}<div><b>断货风险：</b>${esc(d.stockout_risk || '—')} · 可售 ${esc(d.available_days)} 天 · 补货 ETA ${esc(d.replenish_eta_days)} 天 · 负责人 ${esc(d.owner || '—')}${(d.data_sources || []).length ? '<br>数据来源：' + esc(d.data_sources.join('、')) : ''}</div></div>` +
        `<div class="table-wrap" style="margin-top:8px"><table class="tbl"><thead><tr><th>备选动作</th><th>影响</th><th>负责人</th></tr></thead><tbody>${(d.options || []).map((o) => `<tr><td class="strong">${esc(o.option)}</td><td class="tiny muted">${esc(o.impact)}</td><td class="tiny">${esc(o.owner)}</td></tr>`).join('')}</tbody></table></div><div class="tiny faint" style="margin-top:6px">${esc(d.note || '')}</div>`;
    }
    if (tool === 'mode_decision') {
      return `<div class="notice ${d.status === 'ok' ? 'info' : 'warn'}">${icon('info', 15)}<div><b>${esc(d.mode || '')}：</b>${esc(d.goal || d.reason || '')} · ${esc(d.rule || '')}${(d.data_sources || []).length ? '<br>数据来源：' + esc(d.data_sources.join('、')) : ''}${(d.missing_for_mode || []).length ? '<br>缺少：' + esc(d.missing_for_mode.join('、')) : ''}<br>${(d.signals || []).map(esc).join('；')}</div></div>`;
    }
    if (tool === 'brand_split') {
      const gm = d.group_metrics || {};
      return `<div class="notice ${d.status === 'REVIEW_REQUIRED' || d.status === 'BLOCKED' ? 'warn' : 'info'}">${icon('info', 15)}<div><b>状态：</b>${esc(d.status || '—')}${d.reason ? '；' + esc(d.reason) : ''}；品牌词：${esc(d.brand_terms_source || '—')}${(d.brand_terms || []).length ? '（' + esc((d.brand_terms || []).join('、')) + '）' : ''}<br>品牌词 ${num(gm.brand ? gm.brand.rows : 0)} 行 · 非品牌词 ${num(gm.non_brand ? gm.non_brand.rows : 0)} 行${d.interpretation ? '<br>' + esc(d.interpretation) : ''}</div></div>`;
    }
    if (tool === 'search_term_review') {
      const re = d.real_data_evidence || {};
      return `<div class="notice ${d.status === 'REVIEW_REQUIRED' ? 'warn' : 'info'}">${icon('info', 15)}<div><b>${esc(d.search_term || '')}</b> · ${esc(d.decision || d.status || '')}${d.reason ? '；' + esc(d.reason) : ''}${re.month ? `<br>真实数据：${esc(re.month)} 命中 ${num(re.matched_rows || 0)} 行${re.unavailable ? '（' + esc(re.unavailable) + '）' : ''}` : ''}${d.note ? '<br>' + esc(d.note) : ''}</div></div>`;
    }
    if (tool === 'data_quality') {
      return `<div class="notice ${(d.alerts || []).length && (d.alerts || []).some((a) => a.code !== 'coverage_check') ? 'warn' : 'info'}">${icon('info', 15)}<div><b>数据质量：</b>${(d.alerts || []).map((a) => esc(a.message)).join('；') || '无告警'}</div></div>`;
    }
    if (tool === 'refuse_check') {
      return `<div class="notice ${d.status === 'ok' ? 'info' : 'warn'}">${icon('shield', 15)}<div><b>${esc(d.status || '—')}：</b>${esc(d.reason || d.note || '')}</div></div>`;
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
    box.innerHTML = `<div class="loading-block" style="padding:14px"><div class="spinner sm"></div><span>计算中…</span></div>`;
    try {
      const r = await callAgent('advertising', tool, payload);
      box.innerHTML = renderAdsTool(tool, r);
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
      } else {
        box.innerHTML = `<div class="stat-strip" style="grid-template-columns:repeat(5,minmax(0,1fr))">
            ${['ctr', 'cpc', 'cvr', 'acos', 'roas'].map((k) => `<div class="stat"><div class="k">${k.toUpperCase()}</div><div class="v" style="font-size:16px">${d[k] == null ? '—' : (k === 'cpc' || k === 'roas' ? Number(d[k]).toFixed(2) : Number(d[k]).toFixed(2) + '%')}</div></div>`).join('')}
          </div><div class="tiny faint" style="margin-top:6px">指标按金额加权计算；缺少数据时显示为 —。诊断方向：${esc((await callAgent('advertising', 'diagnose', { metrics: d })).data.direction)}</div>`;
      }
    } catch (e) { box.innerHTML = errorHTML(e.message); }
  }

})();
