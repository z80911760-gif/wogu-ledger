/* 渥古灯饰 Dashboard v3 — 完整交互逻辑 */
(function() {
'use strict';

const $ = (s, p) => (p||document).querySelector(s);
const $$ = (s, p) => [...(p||document).querySelectorAll(s)];

let currentPage = 'home';
let currentCat = '';
let currentSupplier = '';
let currentPageNum = 1;
const PER_PAGE = 20;
let currentSort = 'margin';
let currentDays = 30;
let currentStoreId = '';  // 空=全部店铺

// ── 工具 ──
const fmt = n => (+n).toLocaleString('zh-CN', {minimumFractionDigits:2,maximumFractionDigits:2});
const fmtInt = n => (+n).toLocaleString('zh-CN');
const esc = s => { const d=document.createElement('div'); d.textContent=s; return d.innerHTML; };
const thumb = p => p ? '/api/images/' + p.replace('data/images/','data/thumbnails/').replace('.jpeg','.jpg') : '';
const fullImg = p => p ? '/api/images/' + p : '';

async function api(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

function toast(msg, type) {
  const el = $('#toast');
  el.textContent = msg;
  el.className = 'toast ' + (type||'') + ' show';
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.remove('show'), 3000);
}

// ── 店铺管理 ──
async function loadStores() {
  try {
    const d = await api('/api/stores');
    const sel = $('#storeSelect');
    if (!sel) return;
    sel.innerHTML = '<option value="">🏪 全部店铺</option>' +
      d.data.map(s => `<option value="${s.id}" ${s.id==currentStoreId?'selected':''}>🏪 ${esc(s.name)}</option>`).join('');
  } catch(e) { /* ignore */ }
}

function changeStore(id) {
  currentStoreId = id || '';
  render('home');
}

function addStore() {
  // 不依赖浏览器原生 prompt()：原生对话框在部分浏览器/被嵌入场景下会被静默拦截
  // （返回null、不显示任何UI），表现为"点击没反应"。改用页面内自定义浮层，
  // 行为完全在我们控制之内，且只会被触发一次（不存在重复绑定导致连续弹窗的问题）。
  if ($('#storeAddDialog')) return; // 已经开着就不重复创建
  const overlay = document.createElement('div');
  overlay.className = 'lightbox';
  overlay.id = 'storeAddDialog';
  overlay.innerHTML = `
    <div class="lightbox-content" style="flex-direction:column;gap:1rem;max-width:360px">
      <button class="lightbox-close" onclick="this.closest('.lightbox').remove()">✕</button>
      <h3 style="margin:0">🏪 添加店铺</h3>
      <input id="storeAddInput" class="form-input" placeholder="例如：老树枝、渥古" maxlength="50">
      <div style="display:flex;gap:0.6rem;justify-content:flex-end">
        <button class="btn" onclick="this.closest('.lightbox').remove()">取消</button>
        <button class="btn btn-primary" onclick="submitNewStore()">确定</button>
      </div>
    </div>`;
  overlay.addEventListener('click', e => { if (e.target === overlay) overlay.remove(); });
  document.body.appendChild(overlay);
  const input = $('#storeAddInput');
  input.focus();
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter') submitNewStore();
    if (e.key === 'Escape') overlay.remove();
  });
}

async function submitNewStore() {
  const input = $('#storeAddInput');
  const name = input ? input.value.trim() : '';
  if (!name) { toast('请输入店铺名称', 'error'); return; }
  const dialog = $('#storeAddDialog');
  const confirmBtn = dialog ? dialog.querySelector('.btn-primary') : null;
  if (confirmBtn) { confirmBtn.disabled = true; confirmBtn.textContent = '⏳ 添加中...'; }
  try {
    const res = await fetch('/api/stores', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name, code: name})});
    const d = await res.json();
    if (d.ok) {
      currentStoreId = d.store.id;
      if (dialog) dialog.remove();
      await loadStores();
      await populateStoreDropdowns();
      render('home');
      toast('店铺已添加: ' + esc(d.store.name), 'success');
    } else {
      toast('添加失败: ' + (d.error || '未知错误'), 'error');
      if (confirmBtn) { confirmBtn.disabled = false; confirmBtn.textContent = '确定'; }
    }
  } catch(e) {
    toast('添加失败: ' + e.message, 'error');
    if (confirmBtn) { confirmBtn.disabled = false; confirmBtn.textContent = '确定'; }
  }
}

async function populateStoreDropdowns() {
  try {
    const d = await api('/api/stores');
    const opts = d.data.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join('');
    ['spStore','soStore','srStore'].forEach(id => {
      const el = $('#' + id);
      if (el) el.innerHTML = '<option value="">请选择店铺</option>' + opts;
    });
  } catch(e) { /* ignore */ }
}

// ── 导航 ──
function navigate(page) {
  currentPage = page;
  currentCat = '';
  currentPageNum = 1;
  $$('.topnav-item').forEach(el => el.classList.remove('active'));
  const item = $(`.topnav-item[data-page="${page}"]`);
  if (item) item.classList.add('active');
  render(page);
}

// ── 渲染分发 ──
async function render(page) {
  const main = $('#main');
  main.innerHTML = '<div class="skeleton"><div class="skeleton-chart"></div></div>';
  try {
    let html = '';
    switch (page) {
      case 'home': html = await renderHome(); break;
      case 'catalog': html = await renderCatalog(); break;
      case 'quotes': html = await renderQuotes(); break;
      case 'matching': html = await renderMatching(); break;
      case 'profit': html = await renderProfit(); break;
      case 'alerts': html = await renderAlerts(); break;
      case 'import': html = renderImport(); break;
      case 'guide': html = renderGuide(); break;
    }
    main.innerHTML = html;
    // 后渲染钩子
    if (page === 'home') drawChart();
    if (page === 'import') { bindImport(); loadFixedCosts(); }
    if (page === 'profit') { bindProfitSort(); loadOrders(); }
  } catch (e) {
    main.innerHTML = `<div class="error-state"><div class="icon">⚠️</div><h3>加载失败</h3><p>${esc(e.message)}</p><button class="btn btn-primary" onclick="location.reload()">刷新重试</button></div>`;
    console.error('Render error:', e);
  }
}

// ═══════════════════════════════════════
// 首页
// ═══════════════════════════════════════
async function renderHome() {
  const sid = currentStoreId ? `&store_id=${currentStoreId}` : '';
  const [stats, trend, daily] = await Promise.all([
    api(`/api/stats?days=${currentDays}${sid}`),
    api(`/api/revenue-trend?days=${currentDays}${sid}`),
    api(`/api/daily-breakdown?days=${currentDays}${sid}`)
  ]);
  window._trendData = trend.trends;
  window._dailyData = daily.data;

  const periodLabel = currentDays === 1 ? '今日' : `近${currentDays}天`;
  const cards = [
    { icon:'💰', cls:'primary', val:'¥'+fmt(stats.total_revenue), lbl:periodLabel+'营收' },
    { icon:'📈', cls:'success', val:'¥'+fmt(stats.total_profit), lbl:periodLabel+'利润' },
    { icon:'🎯', cls:'info', val:stats.avg_margin+'%', lbl:'平均利润率' },
    { icon:'📦', cls:'warning', val:fmtInt(stats.products), lbl:'产品总数' },
    { icon:'📬', cls:'primary', val:fmtInt(stats.orders), lbl:periodLabel+'订单' },
    { icon:'🏪', cls:'success', val:fmtInt(stats.skus), lbl:'店铺SKU' },
    { icon:'🔥', cls:'warning', val:fmtInt(stats.high_profit), lbl:'高利润产品' },
    { icon:'💀', cls:'danger', val:fmtInt(stats.dead_stock), lbl:'死货预警' },
  ];

  const days = [1, 7, 30, 90];

  // 每日明细表
  const dailyRows = (window._dailyData || []).slice().reverse().map(d => `
    <tr>
      <td>${d.date.slice(5)}</td>
      <td class="num">&\#165;${fmt(d.revenue)}</td>
      <td class="num">&\#165;${fmt(d.platform_fee)}</td>
      <td class="num">&\#165;${fmt(d.shipping)}</td>
      <td class="num">&\#165;${fmt(d.marketing)}</td>
      <td class="num">&\#165;${fmt(d.fixed_cost)}</td>
      <td class="num">&\#165;${fmt(d.return_loss)}</td>
      <td class="num" style="color:${d.profit>=0?'var(--success)':'var(--danger)'};font-weight:700">&\#165;${fmt(d.profit)}</td>
    </tr>`).join('');

  return `
    <div class="page-header">
      <h2>📊 运营概览</h2>
      <p>${stats.period_start} ~ ${stats.period_end}</p>
    </div>
    <div class="filter-bar" style="margin-bottom:1rem">
      ${days.map(d => `<span class="filter-btn ${currentDays===d?'active':''}" onclick="changeDays(${d})">${d===1?'今日':'近'+d+'天'}</span>`).join('')}
      <span class="filter-btn" onclick="customDays()">📅 自定义</span>
    </div>
    <div class="stat-grid">${cards.map(c => `
      <div class="stat-card ${c.cls}">
        <div class="stat-icon">${c.icon}</div>
        <div class="stat-value">${c.val}</div>
        <div class="stat-label">${c.lbl}</div>
      </div>`).join('')}</div>
    <div class="section">
      <div class="section-title">📈 ${periodLabel}营收趋势</div>
      <div class="chart-wrap"><canvas id="trendChart"></canvas></div>
    </div>
    <div class="section">
      <div class="section-title">📋 每日明细 <span class="badge-count">${daily.data.length} 天</span></div>
      <div class="table-wrap" style="max-height:400px;overflow-y:auto">
        <table class="data-table">
          <thead><tr>
            <th>日期</th><th>营收</th><th>平台扣点</th><th>运费</th><th>推广费</th><th>固定成本</th><th>退货损失</th><th>纯利</th>
          </tr></thead>
          <tbody>${dailyRows || '<tr><td colspan="8" style="text-align:center;color:var(--text2);padding:2rem">暂无数据</td></tr>'}</tbody>
        </table>
      </div>
    </div>
    <div class="section">
      <div class="section-title">📂 分类分布 <span class="badge-count">${Object.keys(stats.quote_categories).length} 类</span></div>
      <div class="filter-bar">${Object.entries(stats.quote_categories).map(([k,v]) =>
        `<span class="filter-btn" onclick="navigate('quotes');setCat('${esc(k)}')">${esc(k)} · ${v}</span>`
      ).join('')}</div>
    </div>`;
}

function changeDays(days) {
  currentDays = days;
  render(currentPage);
}
function customDays() {
  // 不用原生 prompt()（部分浏览器/嵌入场景会被静默拦截，表现为"点不开"），改用页面内浮层
  if ($('#customDaysDialog')) return;
  const overlay = document.createElement('div');
  overlay.className = 'lightbox';
  overlay.id = 'customDaysDialog';
  overlay.innerHTML = `
    <div class="lightbox-content" style="display:flex;flex-direction:column;gap:1rem;max-width:320px;width:90vw">
      <button class="lightbox-close" onclick="this.closest('.lightbox').remove()">✕</button>
      <h3 style="margin:0">📅 自定义统计天数</h3>
      <input id="customDaysInput" class="form-input" type="number" min="1" max="3650" placeholder="例如 14" value="${currentDays}">
      <div style="display:flex;gap:0.6rem;justify-content:flex-end">
        <button class="btn" onclick="this.closest('.lightbox').remove()">取消</button>
        <button class="btn btn-primary" onclick="applyCustomDays()">确定</button>
      </div>
    </div>`;
  overlay.addEventListener('click', e => { if (e.target === overlay) overlay.remove(); });
  document.body.appendChild(overlay);
  const inp = $('#customDaysInput');
  inp.focus();
  inp.addEventListener('keydown', e => { if (e.key === 'Enter') applyCustomDays(); if (e.key === 'Escape') overlay.remove(); });
}

function applyCustomDays() {
  const inp = $('#customDaysInput');
  const d = inp ? parseInt(inp.value) : 0;
  if (!d || d < 1) { toast('请输入有效天数', 'error'); return; }
  currentDays = d;
  const dlg = $('#customDaysDialog');
  if (dlg) dlg.remove();
  render(currentPage);
}

function drawChart() {
  const canvas = $('#trendChart');
  if (!canvas || !window._trendData) return;
  const data = window._trendData;
  const dpr = window.devicePixelRatio || 1;
  const W = canvas.parentElement.clientWidth;
  const H = 300;
  canvas.width = W * dpr;
  canvas.height = H * dpr;
  canvas.style.width = W + 'px';
  canvas.style.height = H + 'px';
  const ctx = canvas.getContext('2d');
  ctx.scale(dpr, dpr);

  const pad = {top:24, right:24, bottom:40, left:72};
  const pw = W - pad.left - pad.right;
  const ph = H - pad.top - pad.bottom;

  // 四条线数据
  const lines = [
    { key: 'revenue',  label: '营业额',  color: '#3b82f6', width: 2.5, dash: [] },
    { key: 'platform_fee', label: '扣点', color: '#10b981', width: 2, dash: [6,3] },
    { key: 'marketing', label: '推广费',  color: '#ef4444', width: 2, dash: [3,3] },
    { key: 'shipping', label: '运费',  color: '#e8e8f4', width: 2, dash: [] },
  ];

  // 全局最大值
  const max = Math.max(
    ...lines.map(l => Math.max(...data.map(d => d[l.key] || 0), 0)),
    1
  ) * 1.15;

  // Grid
  ctx.strokeStyle = 'rgba(37,37,69,0.6)'; ctx.lineWidth = 1;
  for (let i=0; i<=4; i++) {
    const y = pad.top + ph*i/4;
    ctx.beginPath(); ctx.moveTo(pad.left, y); ctx.lineTo(W-pad.right, y); ctx.stroke();
    ctx.fillStyle = '#5a5a80'; ctx.font = '11px -apple-system, sans-serif'; ctx.textAlign = 'right';
    ctx.fillText('¥'+(max*(4-i)/4).toFixed(0), pad.left-8, y+4);
  }

  const xStep = pw / (data.length-1);

  // 四条线
  lines.forEach((line, li) => {
    ctx.beginPath();
    let hasData = false;
    data.forEach((d,i) => {
      const v = d[line.key] || 0;
      const x = pad.left + i*xStep;
      const y = pad.top + ph - (v/max)*ph;
      if (i===0) ctx.moveTo(x,y); else ctx.lineTo(x,y);
      if (v>0) hasData = true;
    });
    if (!hasData) return;

    ctx.strokeStyle = line.color;
    ctx.lineWidth = line.width;
    ctx.setLineDash(line.dash);
    ctx.stroke();
    ctx.setLineDash([]);

    // 每条线的数据点
    data.forEach((d,i) => {
      if (i%3!==0) return;
      const v = d[line.key] || 0;
      if (v===0) return;
      const x = pad.left + i*xStep;
      const y = pad.top + ph - (v/max)*ph;
      ctx.beginPath(); ctx.arc(x,y,2.5,0,Math.PI*2);
      ctx.fillStyle = line.color; ctx.fill();
      ctx.strokeStyle = '#0a0a14'; ctx.lineWidth = 1.5; ctx.stroke();
    });
  });

  // Labels
  ctx.fillStyle = '#5a5a80'; ctx.font = '10px -apple-system, sans-serif'; ctx.textAlign = 'center';
  data.forEach((d,i) => {
    if (i%5===0 || i===data.length-1)
      ctx.fillText(d.date, pad.left+i*xStep, H-pad.bottom+16);
  });

  // Legend
  const lx = pad.left + 8;
  const ly = pad.top + 6;
  lines.forEach((line, i) => {
    const x = lx + i*90;
    ctx.fillStyle = line.color;
    ctx.fillRect(x, ly, 14, 4);
    ctx.fillStyle = '#a0a0c0';
    ctx.font = '11px -apple-system, sans-serif';
    ctx.textAlign = 'left';
    ctx.fillText(line.label, x+18, ly+6);
  });
}

// ═══════════════════════════════════════
// 产品图库
// ═══════════════════════════════════════
async function renderCatalog() {
  const [d, suppsRes] = await Promise.all([
    api('/api/products?per_page=200'),
    api('/api/suppliers')
  ]);
  const supps = suppsRes.data;
  const cats = [...new Set(d.data.map(p=>p.category))].sort();
  let items = d.data;
  if (currentCat) items = items.filter(p=>p.category===currentCat);
  if (currentSupplier) items = items.filter(p=>p.suppliers&&p.suppliers.includes(currentSupplier));

  return `
    <div class="page-header"><h2>🖼️ 产品图库</h2><p>${items.length} 款产品</p></div>
    <div class="filter-bar">
      <span style="font-size:0.75rem;color:var(--text3);margin-right:0.3rem;align-self:center">类别:</span>
      <span class="filter-btn ${!currentCat?'active':''}" onclick="setCat('')">全部</span>
      ${cats.map(c=>`<span class="filter-btn ${currentCat===c?'active':''}" onclick="setCat('${esc(c)}')">${esc(c)}</span>`).join('')}
    </div>
    <div class="filter-bar">
      <span style="font-size:0.75rem;color:var(--text3);margin-right:0.3rem;align-self:center">供应商:</span>
      <span class="filter-btn ${!currentSupplier?'active':''}" onclick="setSupplier('')">全部</span>
      ${supps.map(s=>`<span class="filter-btn ${currentSupplier===s.name?'active':''}" onclick="setSupplier('${esc(s.name)}')">${esc(s.name)}</span>`).join('')}
    </div>
    ${items.length===0 ? '<div class="empty-state"><div class="icon">📭</div><p>暂无产品</p></div>' :
    `<div class="product-grid">${items.map(p=>{
      const img = p.images&&p.images[0]?p.images[0].path:'';
      const t = thumb(img);
      return `<div class="product-card" onclick="showDetail(${p.id})">
        <div class="img-wrap">${img?`<img src="${esc(t)}" loading="lazy" onerror="this.parentElement.innerHTML='<span class=img-fallback>📷</span>'">`:'<span class="img-fallback">📷</span>'}</div>
        <div class="card-body"><div class="name">${esc(p.name)}</div><div class="meta"><span class="badge badge-info">${esc(p.category)}</span><span>${p.quote_count||0}报价</span><span onclick="event.stopPropagation();editProduct(${p.id})" title="修改" style="cursor:pointer;margin-left:auto">✏️</span></div></div>
      </div>`;
    }).join('')}</div>`}`;
}

async function showDetail(id) {
  try {
    const d = await api(`/api/products/${id}`);
    const img = d.images&&d.images[0]?d.images[0].path:'';
    const src = fullImg(img);
    const overlay = document.createElement('div');
    overlay.className = 'lightbox';
    overlay.onclick = e => { if(e.target===overlay) overlay.remove(); };
    overlay.innerHTML = `<div class="lightbox-content">
      <button class="lightbox-close" onclick="this.closest('.lightbox').remove()">✕</button>
      <div class="lightbox-img">${img?`<img src="${esc(src)}" onerror="this.style.display='none'">`:'<span style="font-size:4rem;opacity:0.3">📷</span>'}</div>
      <div class="lightbox-info">
        <h3>${esc(d.name)}</h3>
        <div class="lightbox-cat">${esc(d.category)}</div>
        ${d.quotes.map(q=>`<div class="quote-mini"><span>${esc(q.supplier_name||'未知')}</span><span class="price">¥${fmt(q.unit_price)}</span></div>`).join('')}
        ${d.skus.length>0?`<div style="margin-top:0.8rem;font-size:0.8rem;color:var(--text2)">关联SKU: ${d.skus.map(s=>esc(s.taobao_title)).join(', ')}</div>`:''}
      </div></div>`;
    document.body.appendChild(overlay);
  } catch(e) { toast('加载失败', 'error'); }
}

// ── 产品(图库)单条编辑:解锁→改名/类别/换图/增删供应商→锁定 ──
async function editProduct(id) {
  if ($('#editProductDialog')) return;
  let d;
  try { d = await api(`/api/products/${id}`); }
  catch(e) { toast('加载失败', 'error'); return; }
  window._editProductId = id;
  const img = d.images && d.images[0] ? d.images[0].path : '';
  const overlay = document.createElement('div');
  overlay.className = 'lightbox';
  overlay.id = 'editProductDialog';
  overlay.addEventListener('click', e => { if (e.target === overlay) overlay.remove(); });
  overlay.innerHTML = `
    <div class="lightbox-content" style="display:flex;flex-direction:column;gap:0.8rem;max-width:600px;width:92vw;max-height:90vh;overflow-y:auto">
      <button class="lightbox-close" onclick="this.closest('.lightbox').remove()">✕</button>
      <h3 style="margin:0">✏️ 修改产品 <span style="font-size:0.8rem;color:var(--text2)">#${id}</span></h3>
      <div id="pLockBar" style="display:flex;align-items:center;gap:0.6rem;padding:0.5rem 0.7rem;background:var(--bg2);border-radius:6px">
        <span style="font-size:0.85rem">🔒 当前为只读，改之前请先解锁</span>
        <button class="btn btn-primary btn-sm" id="pUnlockBtn" onclick="toggleProductLock(true)" style="margin-left:auto">🔓 解锁</button>
        <button class="btn btn-sm" id="pLockBtn" onclick="saveProductEdit(${id})" style="display:none;margin-left:auto">🔒 锁定保存</button>
      </div>
      <div style="display:flex;gap:1rem;align-items:flex-start">
        <div style="flex:0 0 120px">
          <div id="pImgPreview" style="width:120px;height:120px;border-radius:8px;background:var(--bg2) center/cover no-repeat;${img?`background-image:url('${esc(thumb(img))}')`:''};display:flex;align-items:center;justify-content:center;color:var(--text3)">${img?'':'📷'}</div>
          <input type="file" id="pImgFile" accept="image/*" class="form-input" style="margin-top:0.4rem;font-size:0.7rem" disabled onchange="previewProductImg(this)">
        </div>
        <div style="flex:1;display:flex;flex-direction:column;gap:0.5rem">
          <div class="form-group"><label style="font-size:0.75rem">产品名称</label><input class="form-input edit-p-field" data-field="name" value="${esc(d.name||'')}" disabled></div>
          <div class="form-group"><label style="font-size:0.75rem">分类</label><input class="form-input edit-p-field" data-field="category" value="${esc(d.category||'')}" disabled></div>
        </div>
      </div>
      <div>
        <div style="font-size:0.85rem;font-weight:600;margin-bottom:0.4rem">关联的供应商报价（${d.quotes.length}）</div>
        <div id="pQuoteList">${_renderProductQuotes(d.quotes)}</div>
        <div id="pAddSupplier" style="display:none;margin-top:0.5rem">
          <input class="form-input" id="pQuoteSearch" placeholder="搜产品名/货号添加供应商报价…" oninput="searchQuotesForProduct()">
          <div id="pSearchResults" style="max-height:160px;overflow-y:auto;margin-top:0.3rem"></div>
        </div>
      </div>
      <div id="editProductResult" style="font-size:0.85rem"></div>
    </div>`;
  document.body.appendChild(overlay);
}

function _renderProductQuotes(quotes) {
  if (!quotes.length) return '<div style="color:var(--text3);font-size:0.8rem">暂无关联报价</div>';
  return quotes.map(q => `
    <div class="quote-mini" style="align-items:center">
      <span>${esc(q.supplier_name||'未知')} · ${esc(q.product_name||'')}</span>
      <span style="display:flex;align-items:center;gap:0.6rem">
        <span class="price">¥${fmt(q.unit_price)}</span>
        <span class="p-unlink" data-qid="${q.id}" onclick="unlinkQuote(${q.id})" title="移除" style="display:none;cursor:pointer;color:var(--danger)">✕</span>
      </span>
    </div>`).join('');
}

function toggleProductLock(unlock) {
  $$('.edit-p-field').forEach(el => { el.disabled = !unlock; });
  const f = $('#pImgFile'); if (f) f.disabled = !unlock;
  $('#pUnlockBtn').style.display = unlock ? 'none' : '';
  $('#pLockBtn').style.display = unlock ? '' : 'none';
  $('#pAddSupplier').style.display = unlock ? '' : 'none';
  $$('.p-unlink').forEach(el => { el.style.display = unlock ? '' : 'none'; });
  const bar = $('#pLockBar').querySelector('span');
  if (bar) bar.textContent = unlock ? '🔓 已解锁，可改名/类别/换图/增删供应商；改完点"锁定保存"' : '🔒 当前为只读，改之前请先解锁';
}

function previewProductImg(input) {
  if (input.files && input.files[0]) {
    const url = URL.createObjectURL(input.files[0]);
    $('#pImgPreview').style.backgroundImage = `url('${url}')`;
    $('#pImgPreview').textContent = '';
  }
}

let _quoteSearchTimer = null;
function searchQuotesForProduct() {
  clearTimeout(_quoteSearchTimer);
  _quoteSearchTimer = setTimeout(async () => {
    const kw = $('#pQuoteSearch').value.trim();
    if (!kw) { $('#pSearchResults').innerHTML = ''; return; }
    try {
      const d = await api('/api/quotes/search?q=' + encodeURIComponent(kw));
      $('#pSearchResults').innerHTML = d.data.map(q => `
        <div class="quote-mini" style="align-items:center">
          <span>${esc(q.supplier_name||'')} · ${esc(q.product_name||'')} <span style="color:var(--text3)">${esc(q.product_code||'')}</span></span>
          <span style="display:flex;align-items:center;gap:0.6rem"><span class="price">¥${fmt(q.unit_price)}</span>
          <button class="btn btn-sm btn-primary" onclick="linkQuote(${q.id})">+ 加入</button></span>
        </div>`).join('') || '<div style="color:var(--text3);font-size:0.8rem">无结果</div>';
    } catch(e) { /* ignore */ }
  }, 300);
}

async function linkQuote(qid) {
  const pid = window._editProductId;
  try {
    const res = await fetch(`/api/products/${pid}/link-quote`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({quote_id:qid})});
    const d = await res.json();
    if (d.ok) { toast('已添加供应商', 'success'); await _refreshProductQuotes(pid); }
    else toast('添加失败: '+(d.error||''), 'error');
  } catch(e) { toast('添加失败', 'error'); }
}

async function unlinkQuote(qid) {
  const pid = window._editProductId;
  try {
    const res = await fetch(`/api/products/${pid}/unlink-quote`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({quote_id:qid})});
    const d = await res.json();
    if (d.ok) { toast('已移除', 'success'); await _refreshProductQuotes(pid); }
    else toast('移除失败', 'error');
  } catch(e) { toast('移除失败', 'error'); }
}

async function _refreshProductQuotes(pid) {
  try {
    const d = await api(`/api/products/${pid}`);
    $('#pQuoteList').innerHTML = _renderProductQuotes(d.quotes);
    $$('.p-unlink').forEach(el => { el.style.display = ''; });  // 解锁态下保持可移除
  } catch(e) { /* ignore */ }
}

async function saveProductEdit(id) {
  const payload = {};
  $$('.edit-p-field').forEach(el => { payload[el.dataset.field] = el.value; });
  if (!payload.name || !payload.name.trim()) { toast('产品名称不能为空', 'error'); return; }
  const r = $('#editProductResult');
  r.innerHTML = '<span style="color:var(--text2)">保存中…</span>';
  try {
    const res = await fetch(`/api/products/${id}`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
    const d = await res.json();
    if (!d.ok) { r.innerHTML = `<span class="result-err">❌ ${esc(d.error)}</span>`; return; }
    const f = $('#pImgFile');
    if (f && f.files && f.files[0]) {
      const fd = new FormData(); fd.append('file', f.files[0]);
      const ir = await fetch(`/api/products/${id}/image`, {method:'POST', body:fd});
      const idata = await ir.json();
      if (!idata.ok) { r.innerHTML = `<span class="result-err">文案已存,图片失败: ${esc(idata.error)}</span>`; return; }
    }
    toast('产品已保存', 'success');
    $('#editProductDialog').remove();
    render('catalog');
  } catch(e) { r.innerHTML = `<span class="result-err">❌ ${esc(e.message)}</span>`; }
}

// ═══════════════════════════════════════
// 供应商报价
// ═══════════════════════════════════════
async function renderQuotes() {
  let url = `/api/quotes?page=${currentPageNum}&per_page=${PER_PAGE}`;
  if (currentCat) url += '&category='+encodeURIComponent(currentCat);
  if (currentSupplier) url += '&supplier='+encodeURIComponent(currentSupplier);
  const [d, suppsRes] = await Promise.all([api(url), api('/api/suppliers')]);
  const supps = suppsRes.data;
  const tp = Math.ceil(d.total/PER_PAGE);
  window._quotesData = d.data;   // 供 editQuote 取单条数据

  return `
    <div class="page-header"><h2>📋 供应商报价</h2><p>${d.total} 条报价</p></div>
    <div class="filter-bar">
      <span style="font-size:0.75rem;color:var(--text3);margin-right:0.3rem;align-self:center">类别:</span>
      <span class="filter-btn ${!currentCat?'active':''}" onclick="setCat('')">全部</span>
      ${['吊灯','落地灯','吸顶灯','台灯','壁灯','楼梯灯'].map(c=>`<span class="filter-btn ${currentCat===c?'active':''}" onclick="setCat('${c}')">${c}</span>`).join('')}
    </div>
    <div class="filter-bar">
      <span style="font-size:0.75rem;color:var(--text3);margin-right:0.3rem;align-self:center">供应商:</span>
      <span class="filter-btn ${!currentSupplier?'active':''}" onclick="setSupplier('')">全部</span>
      ${supps.map(s=>`<span class="filter-btn ${currentSupplier===s.name?'active':''}" onclick="setSupplier('${esc(s.name)}')">${esc(s.name)}</span>`).join('')}
    </div>
    <div class="table-wrap"><div style="overflow-x:auto"><table style="min-width:1400px">
      <thead><tr>
        <th style="width:56px">图片</th>
        <th>产品名称</th>
        <th>货号</th>
        <th>供应商</th>
        <th>规格</th>
        <th>尺寸</th>
        <th>包装尺寸</th>
        <th>材质</th>
        <th>颜色</th>
        <th>风格</th>
        <th>功率</th>
        <th>重量</th>
        <th style="width:90px">报价</th>
        <th>起订量</th>
        <th>库存</th>
        <th>货期</th>
        <th style="width:70px">分类</th>
        <th style="width:80px">操作</th>
      </tr></thead>
      <tbody>${d.data.map(r=>`
        <tr class="quote-row" ${r.images&&r.images[0]?`style="--thumb-url:url('${esc(thumb(r.images[0].path))}')"`:''}>
          <td class="img-cell">${r.images&&r.images[0]?`<img src="${esc(thumb(r.images[0].path))}" onclick="event.stopPropagation();zoomImg('${esc(r.images[0].path)}')" loading="lazy" onerror="this.style.display='none'">`:'—'}</td>
          <td><strong>${esc(r.product_name)}</strong></td>
          <td style="font-size:0.8rem;color:var(--text2)">${esc(r.product_code||'—')}</td>
          <td>${esc(r.supplier_name||'—')}</td>
          <td>${esc(r.spec||'—')}</td>
          <td>${esc(r.dimensions||'—')}</td>
          <td>${esc(r.packing_dimensions||'—')}</td>
          <td>${esc(r.material||'—')}</td>
          <td>${esc(r.color||'—')}</td>
          <td>${esc(r.style||'—')}</td>
          <td>${esc(r.wattage||'—')}</td>
          <td>${esc(r.weight||'—')}</td>
          <td class="number positive">¥${fmt(r.unit_price)}</td>
          <td class="number">${r.min_qty||1}</td>
          <td class="number">${r.stock_available||'—'}</td>
          <td class="number">${r.lead_time_days?r.lead_time_days+'天':'—'}</td>
          <td><span class="badge badge-neutral">${esc(r.category)}</span></td>
          <td><button class="btn btn-sm" onclick="editQuote(${r.id})">✏️ 修改</button></td>
        </tr>`).join('')}</tbody>
    </table></div></div>
    ${paginate(d.total, PER_PAGE, currentPageNum)}`;
}

// ── 报价单条编辑(解锁→改→锁定) ──
function editQuote(id) {
  const q = (window._quotesData || []).find(x => x.id === id);
  if (!q) { toast('未找到该报价', 'error'); return; }
  if ($('#editQuoteDialog')) return;
  // 可编辑字段定义 [字段, 中文名, 类型]
  const fields = [
    ['product_name', '产品名称', 'text'], ['product_code', '货号', 'text'],
    ['category', '分类', 'text'], ['unit_price', '报价(元)', 'number'],
    ['spec', '规格', 'text'], ['dimensions', '尺寸', 'text'],
    ['packing_dimensions', '包装尺寸', 'text'], ['material', '材质', 'text'],
    ['color', '颜色', 'text'], ['style', '风格', 'text'],
    ['wattage', '功率', 'text'], ['voltage', '电压', 'text'],
    ['weight', '重量', 'text'], ['min_qty', '起订量', 'number'],
    ['notes', '备注', 'text'],
  ];
  const curImg = q.images && q.images[0] ? q.images[0].path : '';
  const overlay = document.createElement('div');
  overlay.className = 'lightbox';
  overlay.id = 'editQuoteDialog';
  overlay.addEventListener('click', e => { if (e.target === overlay) overlay.remove(); });
  overlay.innerHTML = `
    <div class="lightbox-content" style="display:flex;flex-direction:column;gap:0.8rem;max-width:560px;width:92vw;max-height:90vh;overflow-y:auto">
      <button class="lightbox-close" onclick="this.closest('.lightbox').remove()">✕</button>
      <h3 style="margin:0">✏️ 修改报价 <span style="font-size:0.8rem;color:var(--text2)">#${id}</span></h3>
      <div id="editLockBar" style="display:flex;align-items:center;gap:0.6rem;padding:0.5rem 0.7rem;background:var(--bg2);border-radius:6px">
        <span style="font-size:0.85rem">🔒 当前为只读，改之前请先解锁</span>
        <button class="btn btn-primary btn-sm" id="unlockBtn" onclick="toggleQuoteLock(true)" style="margin-left:auto">🔓 解锁</button>
        <button class="btn btn-sm" id="lockBtn" onclick="saveQuoteEdit(${id})" style="display:none;margin-left:auto">🔒 锁定保存</button>
      </div>
      <div style="display:flex;gap:1rem;align-items:flex-start">
        <div style="flex:0 0 130px">
          <div id="editImgPreview" style="width:130px;height:130px;border-radius:8px;background:var(--bg2) center/cover no-repeat;${curImg?`background-image:url('${esc(thumb(curImg))}')`:''};display:flex;align-items:center;justify-content:center;color:var(--text3)">${curImg?'':'📷'}</div>
          <input type="file" id="editImgFile" accept="image/*" class="form-input" style="margin-top:0.4rem;font-size:0.7rem" disabled onchange="previewQuoteImg(this)">
        </div>
        <div style="flex:1;display:grid;grid-template-columns:1fr 1fr;gap:0.5rem">
          ${fields.map(([k, label, type]) => `
            <div class="form-group" style="${k==='product_name'||k==='spec'||k==='notes'?'grid-column:1/3':''}">
              <label style="font-size:0.75rem">${label}</label>
              <input class="form-input edit-q-field" data-field="${k}" type="${type}" value="${esc(q[k]!=null?String(q[k]):'')}" disabled>
            </div>`).join('')}
        </div>
      </div>
      <div id="editQuoteResult" style="font-size:0.85rem"></div>
    </div>`;
  document.body.appendChild(overlay);
}

function toggleQuoteLock(unlock) {
  $$('.edit-q-field').forEach(el => { el.disabled = !unlock; });
  const imgFile = $('#editImgFile'); if (imgFile) imgFile.disabled = !unlock;
  $('#unlockBtn').style.display = unlock ? 'none' : '';
  $('#lockBtn').style.display = unlock ? '' : 'none';
  const bar = $('#editLockBar').querySelector('span');
  if (bar) bar.textContent = unlock ? '🔓 已解锁，可以修改；改完点"锁定保存"' : '🔒 当前为只读，改之前请先解锁';
}

function previewQuoteImg(input) {
  if (input.files && input.files[0]) {
    const url = URL.createObjectURL(input.files[0]);
    $('#editImgPreview').style.backgroundImage = `url('${url}')`;
    $('#editImgPreview').textContent = '';
  }
}

async function saveQuoteEdit(id) {
  const payload = {};
  $$('.edit-q-field').forEach(el => { payload[el.dataset.field] = el.value; });
  if (!payload.product_name || !payload.product_name.trim()) { toast('产品名称不能为空', 'error'); return; }
  const r = $('#editQuoteResult');
  r.innerHTML = '<span style="color:var(--text2)">保存中…</span>';
  try {
    const res = await fetch(`/api/quotes/${id}`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
    const data = await res.json();
    if (!data.ok) { r.innerHTML = `<span class="result-err">❌ ${esc(data.error)}</span>`; return; }
    // 若选了新图片,再上传
    const imgFile = $('#editImgFile');
    if (imgFile && imgFile.files && imgFile.files[0]) {
      const fd = new FormData(); fd.append('file', imgFile.files[0]);
      const ir = await fetch(`/api/quotes/${id}/image`, {method:'POST', body:fd});
      const idata = await ir.json();
      if (!idata.ok) { r.innerHTML = `<span class="result-err">文案已存,但图片失败: ${esc(idata.error)}</span>`; return; }
    }
    toast('修改已保存', 'success');
    $('#editQuoteDialog').remove();
    render('quotes');
  } catch(e) { r.innerHTML = `<span class="result-err">❌ ${esc(e.message)}</span>`; }
}

function zoomImg(path) {
  const overlay = document.createElement('div');
  overlay.className = 'lightbox';
  overlay.onclick = e => { if(e.target===overlay) overlay.remove(); };
  overlay.innerHTML = `<div class="lightbox-content" style="display:block;text-align:center">
    <button class="lightbox-close" onclick="this.closest('.lightbox').remove()">✕</button>
    <img src="${esc(fullImg(path))}" style="max-width:85vw;max-height:80vh;border-radius:8px" onerror="this.style.display='none'">
  </div>`;
  document.body.appendChild(overlay);
}

// ═══════════════════════════════════════
// 智能匹配
// ═══════════════════════════════════════
async function renderMatching() {
  const sid = currentStoreId ? '?store_id=' + currentStoreId : '';
  const d = await api('/api/skus' + sid);
  const skus = d.data || [];
  window._matchingSkus = skus;   // 供筛选/搜索用(客户端过滤,不重复请求)
  const linked = skus.filter(x => x.matched_quote);
  const unlinked = skus.filter(x => !x.matched_quote);
  return `
    <div class="page-header"><h2>🔗 匹配（店铺产品 → 供应商报价）</h2><p>每个店铺产品手动指定它对应的供应商报价 —— 最精准</p></div>
    <div class="alert-grid">
      <div class="alert-stat info"><div class="val">${skus.length}</div><div class="lbl">📦 店铺产品</div></div>
      <div class="alert-stat success"><div class="val">${linked.length}</div><div class="lbl">✅ 已关联供应商</div></div>
      <div class="alert-stat warning"><div class="val">${unlinked.length}</div><div class="lbl">⚠️ 未关联</div></div>
    </div>
    ${skus.length === 0 ? `
      <div style="text-align:center;padding:3rem;color:var(--text2)">
        <div style="font-size:2.5rem">🛒</div>
        <p>还没有店铺产品。</p>
        <p style="font-size:0.85rem">先到 <b>📥 导入</b> 页（选好店铺）上传"店铺产品 CSV"，再回这里把每个店铺产品<b>直接关联</b>到对应的供应商报价。</p>
      </div>` : `
      <div style="display:flex;gap:0.8rem;align-items:center;margin-bottom:0.8rem;flex-wrap:wrap">
        <input class="form-input" id="matchingSearch" placeholder="🔍 搜产品标题/规格…" style="max-width:280px" oninput="filterMatchingRows()">
        <label style="display:flex;align-items:center;gap:0.3rem;font-size:0.85rem;cursor:pointer">
          <input type="checkbox" id="matchingUnlinkedOnly" onchange="filterMatchingRows()"> 只看未关联（${unlinked.length}）
        </label>
      </div>
      <div class="table-wrap"><table>
        <thead><tr><th style="width:50px">图</th><th>店铺产品</th><th>规格</th><th>已关联供应商报价</th><th style="width:170px">操作</th></tr></thead>
        <tbody id="matchingTbody">${_matchingRowsHtml(skus)}</tbody>
      </table></div>`}`;
}

function _matchingRowsHtml(skus) {
  if (!skus.length) return '<tr><td colspan="5" style="text-align:center;color:var(--text3);padding:1.5rem">没有符合条件的产品</td></tr>';
  return skus.map(x => `
    <tr>
      <td>${x.image_path ? `<img src="${esc(thumb(x.image_path))}" style="width:40px;height:40px;object-fit:cover;border-radius:4px" onerror="this.style.display='none'">` : '—'}</td>
      <td><strong>${esc(x.taobao_title)}</strong></td>
      <td>${esc(x.spec || '—')}</td>
      <td>${x.matched_quote ? `<span class="badge badge-success">${esc(x.matched_quote.supplier_name)} · ${esc(x.matched_quote.product_name)} ¥${fmt(x.matched_quote.unit_price)}</span>` : '<span class="badge badge-neutral">未关联</span>'}</td>
      <td>
        <button class="btn btn-sm btn-primary" onclick="openSkuPicker(${x.id})">${x.matched_quote ? '更换' : '选供应商报价'}</button>
        ${x.matched_quote ? `<button class="btn btn-sm" onclick="unlinkSku(${x.id})">解除</button>` : ''}
      </td>
    </tr>`).join('');
}

function filterMatchingRows() {
  const tbody = $('#matchingTbody');
  if (!tbody) return;
  const kw = ($('#matchingSearch')?.value || '').trim().toLowerCase();
  const unlinkedOnly = $('#matchingUnlinkedOnly')?.checked;
  let rows = window._matchingSkus || [];
  if (unlinkedOnly) rows = rows.filter(x => !x.matched_quote);
  if (kw) rows = rows.filter(x =>
    (x.taobao_title || '').toLowerCase().includes(kw) || (x.spec || '').toLowerCase().includes(kw));
  tbody.innerHTML = _matchingRowsHtml(rows);
}

// ── 店铺产品手动选供应商报价 ──
async function openSkuPicker(skuId) {
  window._pickerSkuId = skuId;
  if ($('#skuPickerDialog')) return;
  const overlay = document.createElement('div');
  overlay.className = 'lightbox';
  overlay.id = 'skuPickerDialog';
  overlay.addEventListener('click', e => { if (e.target === overlay) overlay.remove(); });
  overlay.innerHTML = `<div class="lightbox-content" style="display:flex;flex-direction:column;gap:0.8rem;max-width:560px;width:92vw;max-height:90vh;overflow-y:auto">
    <button class="lightbox-close" onclick="this.closest('.lightbox').remove()">✕</button>
    <h3 style="margin:0">选择供应商报价</h3>
    <div id="skuPickerSuggestions"></div>
    <input class="form-input" id="skuPickerSearch" placeholder="搜产品名/货号…" oninput="searchQuotesForSku()">
    <div id="skuPickerResults" style="max-height:50vh;overflow-y:auto"></div>
  </div>`;
  document.body.appendChild(overlay);
  $('#skuPickerSearch').focus();
  loadSkuSuggestions(skuId);
}

async function loadSkuSuggestions(skuId) {
  const box = $('#skuPickerSuggestions');
  if (!box) return;
  try {
    const d = await api(`/api/sku/${skuId}/suggest-quotes`);
    if (!d.data || !d.data.length) { box.innerHTML = ''; return; }
    box.innerHTML = `
      <div style="font-size:0.78rem;color:var(--text2)">🎯 推荐（按标题/规格/品类综合打分排序，仅供参考，请人工确认）</div>
      ${d.data.map(q => `
        <div class="quote-mini" style="align-items:center">
          <span>${esc(q.supplier_name||'')} · ${esc(q.product_name||'')} <span style="color:var(--text3)">${esc(q.product_code||'')}</span>
            <span class="badge ${q.score>=0.6?'badge-success':'badge-warning'}" style="margin-left:0.4rem">${(q.score*100).toFixed(0)}%</span>
          </span>
          <span style="display:flex;gap:0.5rem;align-items:center"><span class="price">¥${fmt(q.unit_price)}</span>
          <button class="btn btn-sm btn-primary" onclick="linkSku(${q.quote_id})">选它</button></span>
        </div>`).join('')}
      <div style="font-size:0.75rem;color:var(--text3);margin:0.4rem 0">— 或者自己搜 —</div>`;
  } catch(e) { box.innerHTML = ''; }
}

let _skuSearchTimer = null;
function searchQuotesForSku() {
  clearTimeout(_skuSearchTimer);
  _skuSearchTimer = setTimeout(async () => {
    const kw = $('#skuPickerSearch').value.trim();
    if (!kw) { $('#skuPickerResults').innerHTML = ''; return; }
    try {
      const d = await api('/api/quotes/search?q=' + encodeURIComponent(kw));
      $('#skuPickerResults').innerHTML = d.data.map(q => `
        <div class="quote-mini" style="align-items:center">
          <span>${esc(q.supplier_name || '')} · ${esc(q.product_name || '')} <span style="color:var(--text3)">${esc(q.product_code || '')}</span></span>
          <span style="display:flex;gap:0.5rem;align-items:center"><span class="price">¥${fmt(q.unit_price)}</span>
          <button class="btn btn-sm btn-primary" onclick="linkSku(${q.id})">选它</button></span>
        </div>`).join('') || '<div style="color:var(--text3);font-size:0.8rem">无结果</div>';
    } catch(e) { /* ignore */ }
  }, 300);
}

async function linkSku(qid) {
  const skuId = window._pickerSkuId;
  try {
    const res = await fetch(`/api/sku/${skuId}/link-quote`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({quote_id:qid})});
    const d = await res.json();
    if (d.ok) { toast('已关联', 'success'); const dlg=$('#skuPickerDialog'); if(dlg)dlg.remove(); render('matching'); }
    else toast('关联失败: ' + (d.error || ''), 'error');
  } catch(e) { toast('关联失败', 'error'); }
}

async function unlinkSku(skuId) {
  try {
    const res = await fetch(`/api/sku/${skuId}/unlink-quote`, {method:'POST'});
    const d = await res.json();
    if (d.ok) { toast('已解除', 'success'); render('matching'); }
  } catch(e) { toast('解除失败', 'error'); }
}

// ⚠️ 实验性/死代码：调用后端的自动匹配接口(CLIP图片相似度),当前"匹配"页UI
// 已改为人工直选供应商报价，没有任何按钮调用这个函数。详见 README「已知限制」。
async function runMatch() {
  const r = $('#matchRunResult');
  if (r) r.textContent = '⏳ 执行中...';
  try {
    const res = await fetch('/api/match/run', {method:'POST'});
    const d = await res.json();
    if (!d.ok) throw new Error(d.error || '执行失败');
    toast(`✅ 处理报价${d.quotes_processed}个，新匹配SKU${d.skus_matched}个，待审核${d.pending_review}个`, 'success');
    render('matching');
  } catch(e) {
    if (r) r.textContent = '';
    toast('❌ 执行失败: ' + e.message, 'error');
  }
}

async function confirmMatch(sourceType, sourceId, productId) {
  try {
    const res = await fetch('/api/match/confirm', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({source_type: sourceType, source_id: sourceId, product_id: productId}),
    });
    const d = await res.json();
    if (!d.ok) throw new Error(d.error || '确认失败');
    toast('✅ 已确认匹配', 'success');
    render('matching');
  } catch(e) {
    toast('❌ ' + e.message, 'error');
  }
}

async function rejectMatch(sourceType, sourceId) {
  try {
    const res = await fetch('/api/match/reject', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({source_type: sourceType, source_id: sourceId}),
    });
    const d = await res.json();
    if (!d.ok) throw new Error(d.error || '拒绝失败');
    toast('✅ 已拒绝，' + (sourceType==='supplier_quote' ? '已新建产品' : '已标记孤立'), 'success');
    render('matching');
  } catch(e) {
    toast('❌ ' + e.message, 'error');
  }
}

// ═══════════════════════════════════════
// 利润核算
// ═══════════════════════════════════════
async function renderProfit() {
  const sid = currentStoreId ? '&store_id=' + currentStoreId : '';
  const sidQ = currentStoreId ? '?store_id=' + currentStoreId : '';
  const [summary, detail, daily, costSettings, marketing] = await Promise.all([
    api(`/api/profit?days=${currentDays}` + sid),
    api(`/api/profit/detail?days=${currentDays}&sort=${currentSort}&page=${currentPageNum}&per_page=${PER_PAGE}`),
    api(`/api/daily-breakdown?days=${currentDays}${sid}`),
    api(`/api/cost-settings${sidQ}`),
    api(`/api/marketing-costs?days=${currentDays}${sid}`),
  ]);
  window._profitDaily = daily.data;
  const periodLabel = currentDays === 1 ? '今日' : `近${currentDays}天`;
  const days = [1, 7, 30, 90];
  const overhead = summary.store_overhead || {};

  // 每日明细表
  const dailyRows = (daily.data || []).slice().reverse().map(d => `
    <tr>
      <td style="font-weight:500">${d.date.slice(5)}</td>
      <td class="num">¥${fmt(d.revenue)}</td>
      <td class="num">¥${fmt(d.purchase_cost)}</td>
      <td class="num">¥${fmt(d.platform_fee)}</td>
      <td class="num">¥${fmt(d.shipping)}</td>
      <td class="num">¥${fmt(d.tax_cost)}</td>
      <td class="num">¥${fmt(d.marketing)}</td>
      <td class="num">¥${fmt(d.fixed_cost)}</td>
      <td class="num" style="color:var(--danger)">¥${fmt(d.return_loss)}</td>
      <td class="num" style="color:${d.profit>=0?'var(--success)':'var(--danger)'};font-weight:700">¥${fmt(d.profit)}</td>
    </tr>`).join('');

  // 推广费最近记录
  const marketingRows = (marketing.data || []).slice(0, 10).map(m => `
    <tr><td>${esc(m.date||'—')}</td><td>${esc(m.channel||'—')}</td><td class="num">¥${fmt(m.amount)}</td></tr>
  `).join('');

  return `
    <div class="page-header"><h2>💰 利润核算</h2><p>${summary.sku_count} 个活跃SKU · ${periodLabel}</p></div>
    <div class="filter-bar" style="margin-bottom:1rem">
      ${days.map(d => `<span class="filter-btn ${currentDays===d?'active':''}" onclick="changeDays(${d})">${d===1?'今日':'近'+d+'天'}</span>`).join('')}
      <span class="filter-btn" onclick="customDays()">📅 自定义</span>
    </div>
    <div class="stat-grid">
      <div class="stat-card primary"><div class="stat-icon">💰</div><div class="stat-value">¥${fmt(summary.total_revenue)}</div><div class="stat-label">总营收</div></div>
      <div class="stat-card success"><div class="stat-icon">📈</div><div class="stat-value">¥${fmt(summary.total_profit)}</div><div class="stat-label">总利润</div></div>
      <div class="stat-card info"><div class="stat-icon">🎯</div><div class="stat-value">${summary.avg_margin}%</div><div class="stat-label">平均利润率</div></div>
      <div class="stat-card warning"><div class="stat-icon">📦</div><div class="stat-value">${summary.sku_count}</div><div class="stat-label">活跃SKU</div></div>
    </div>

    <!-- 支出明细（可编辑） -->
    <div class="section" style="margin-bottom:1rem">
      <div class="section-title">💸 固定开支 <span style="font-size:0.75rem;color:var(--text2);margin-left:0.5rem">每月，直接修改保存</span></div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:0.8rem">
        <div class="form-group"><label>👷 人工</label><input type="number" class="form-input expense-input" data-key="人工" value="${summary.fixed_costs?.labor||0}" step="0.01" onchange="saveExpense('人工',this.value)"></div>
        <div class="form-group"><label>🏠 场租</label><input type="number" class="form-input expense-input" data-key="场租" value="${summary.fixed_costs?.rent||0}" step="0.01" onchange="saveExpense('场租',this.value)"></div>
        <div class="form-group"><label>💡 水电</label><input type="number" class="form-input expense-input" data-key="水电" value="${summary.fixed_costs?.utilities||0}" step="0.01" onchange="saveExpense('水电',this.value)"></div>
        <div class="form-group"><label>📦 其他</label><input type="number" class="form-input expense-input" data-key="其他" value="${summary.fixed_costs?.other||0}" step="0.01" onchange="saveExpense('其他',this.value)"></div>
        <div class="form-group"><label>↩️ 退货损失</label><input type="text" class="form-input" value="¥${fmt(summary.return_loss||0)}" readonly style="color:var(--danger)"></div>
        <div class="form-group"><label>💵 退款</label><input type="text" class="form-input" value="¥${fmt(summary.total_refunds||0)}" readonly></div>
      </div>
      <div id="expenseResult" style="margin-top:0.5rem;display:none"></div>
    </div>

    <!-- 推广费 -->
    <div class="section" style="margin-bottom:1rem">
      <div class="section-title">📣 推广费 <span style="font-size:0.75rem;color:var(--text2);margin-left:0.5rem">按日期+渠道记录</span></div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:0.8rem;align-items:end">
        <div class="form-group"><label>日期</label><input type="date" class="form-input" id="mcDate" value="${new Date().toISOString().slice(0,10)}"></div>
        <div class="form-group"><label>渠道</label><input type="text" class="form-input" id="mcChannel" placeholder="直通车/超推/..."></div>
        <div class="form-group"><label>金额</label><input type="number" class="form-input" id="mcAmount" step="0.01" min="0" placeholder="0.00"></div>
        <button class="btn btn-primary" onclick="saveMarketingCost()">➕ 添加</button>
      </div>
      <div id="marketingResult" style="margin-top:0.5rem;display:none"></div>
      <div class="table-wrap" style="margin-top:0.8rem;max-height:200px;overflow-y:auto">
        <table class="data-table">
          <thead><tr><th>日期</th><th>渠道</th><th>金额</th></tr></thead>
          <tbody>${marketingRows || '<tr><td colspan="3" style="text-align:center;color:var(--text2);padding:1rem">暂无推广费记录</td></tr>'}</tbody>
        </table>
      </div>
    </div>

    <!-- 成本设置 -->
    <div class="section" style="margin-bottom:1rem">
      <div class="section-title">⚙️ 成本设置</div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:0.8rem;align-items:end">
        <div class="form-group"><label>🧾 税率 (%)</label><input type="number" class="form-input" id="csTaxRate" value="${(costSettings.tax_rate*100).toFixed(2)}" step="0.01" min="0"></div>
        <div class="form-group"><label>📐 速算店铺开支比例 (%)</label><input type="number" class="form-input" id="csEstimateRate" value="${(costSettings.estimate_overhead_rate*100).toFixed(1)}" step="0.1" min="0"></div>
        <div class="form-group" style="display:flex;align-items:center;gap:0.5rem">
          <input type="checkbox" id="csUseEstimate" ${costSettings.use_estimate_mode?'checked':''} style="width:18px;height:18px">
          <label for="csUseEstimate" style="margin:0">启用速算模式</label>
        </div>
        <button class="btn btn-primary" onclick="saveCostSettings()">💾 保存</button>
      </div>
      <p style="font-size:0.8rem;color:var(--text2);margin-top:0.5rem">
        当前店铺开支：<strong>${overhead.is_estimated ? '速算模式' : '精确计算'}</strong>，
        实际占销售额 <strong>${overhead.actual_rate||0}%</strong>
        ${overhead.is_estimated ? '' : `（预设速算比例 ${overhead.configured_estimate_rate||0}% 仅供参考对比）`}
      </p>
      <div id="costSettingsResult" style="margin-top:0.5rem;display:none"></div>
    </div>

    <!-- 每日明细 -->
    <div class="section" style="margin-bottom:1rem">
      <div class="section-title">📋 每日收支明细 <span class="badge-count">${daily.data.length} 天</span></div>
      <div class="table-wrap" style="max-height:400px;overflow-y:auto">
        <table class="data-table">
          <thead><tr>
            <th>日期</th><th>营收</th><th>采购成本</th><th>平台扣点</th><th>运费</th><th>税务成本</th><th>推广费</th><th>固定成本</th><th>退货损失</th><th>纯利</th>
          </tr></thead>
          <tbody>${dailyRows || '<tr><td colspan="10" style="text-align:center;color:var(--text2);padding:2rem">暂无数据</td></tr>'}</tbody>
        </table>
      </div>
    </div>

    <!-- 订单列表 -->
    <div class="section" style="margin-bottom:1rem">
      <div class="section-title">📋 订单明细</div>
      <div class="table-wrap"><div style="overflow-x:auto"><table>
        <thead><tr><th>订单号</th><th>产品</th><th>数量</th><th>单价</th><th>实付</th><th>扣点</th><th>运费</th><th>日期</th></tr></thead>
        <tbody id="orderTableBody"></tbody>
      </table></div></div>
      <div id="orderPager" style="margin-top:0.5rem;text-align:center"></div>
    </div>

    <div class="section">
      <div class="section-title">🔥 利润 TOP 10</div>
      <div class="table-wrap"><table>
        <thead><tr><th>#</th><th>产品</th><th>营收</th><th>利润</th><th>利润率</th></tr></thead>
        <tbody>${summary.top_profit.map((a,i)=>`
          <tr><td>${i+1}</td><td>${esc(a.name)}</td><td class="number">¥${fmt(a.revenue)}</td><td class="number positive">¥${fmt(a.profit)}</td><td><span class="badge badge-success">${a.margin}%</span></td></tr>
        `).join('')}</tbody>
      </table></div>
    </div>
    <div class="section">
      <div class="section-title">📊 全部利润明细</div>
      <div class="filter-bar">
        <span class="filter-btn ${currentSort==='margin'?'active':''}" data-sort="margin">按利润率</span>
        <span class="filter-btn ${currentSort==='revenue'?'active':''}" data-sort="revenue">按营收</span>
        <span class="filter-btn ${currentSort==='profit'?'active':''}" data-sort="profit">按利润</span>
      </div>
      <div class="table-wrap"><table>
        <thead><tr><th>产品</th><th>营收</th><th>采购</th><th>光源</th><th>税务</th><th>营销</th><th>利润</th><th>利润率</th></tr></thead>
        <tbody>${detail.data.map(a=>`
          <tr><td>${esc(a.name)}</td><td class="number">¥${fmt(a.revenue)}</td><td class="number">¥${fmt(a.purchase_cost)}</td><td class="number">¥${fmt(a.light_source_cost)}</td><td class="number">¥${fmt(a.tax_cost)}</td><td class="number">¥${fmt(a.marketing_share)}</td><td class="number positive">¥${fmt(a.profit)}</td><td><span class="badge ${a.margin>=30?'badge-success':a.margin>=0?'badge-warning':'badge-danger'}">${a.margin}%</span></td></tr>
        `).join('')}</tbody>
      </table></div>
      ${paginate(detail.total, PER_PAGE, currentPageNum)}
    </div>`;
}

function bindProfitSort() {
  $$('.filter-btn[data-sort]').forEach(btn => {
    btn.addEventListener('click', () => {
      currentSort = btn.dataset.sort;
      currentPageNum = 1;
      render('profit');
    });
  });
}

async function saveExpense(key, value) {
  const r = $('#expenseResult');
  try {
    const body = {type:key, amount:parseFloat(value)||0};
    if (currentStoreId) body.store_id = currentStoreId;
    await fetch('/api/fixed-costs', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    r.style.display = 'block';
    r.innerHTML = '<div class="result-ok">✅ '+key+' 已保存</div>';
    setTimeout(() => r.style.display = 'none', 2000);
  } catch(e) {
    r.innerHTML = '<div class="result-err">❌ 保存失败</div>';
  }
}

async function saveMarketingCost() {
  const r = $('#marketingResult');
  const amount = parseFloat($('#mcAmount')?.value || 0);
  if (!amount) { toast('请填写推广费金额', 'error'); return; }
  try {
    const body = {
      date: $('#mcDate')?.value || null,
      channel: $('#mcChannel')?.value || '其他',
      amount,
    };
    if (currentStoreId) body.store_id = currentStoreId;
    await fetch('/api/marketing-costs', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    r.style.display = 'block';
    r.innerHTML = '<div class="result-ok">✅ 推广费已添加</div>';
    setTimeout(() => render('profit'), 600);
  } catch(e) {
    r.style.display = 'block';
    r.innerHTML = '<div class="result-err">❌ 保存失败</div>';
  }
}

async function saveCostSettings() {
  const r = $('#costSettingsResult');
  try {
    const body = {
      tax_rate: (parseFloat($('#csTaxRate')?.value || 0)) / 100,
      estimate_overhead_rate: (parseFloat($('#csEstimateRate')?.value || 20)) / 100,
      use_estimate_mode: !!$('#csUseEstimate')?.checked,
    };
    if (currentStoreId) body.store_id = currentStoreId;
    await fetch('/api/cost-settings', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    r.style.display = 'block';
    r.innerHTML = '<div class="result-ok">✅ 成本设置已保存</div>';
    setTimeout(() => render('profit'), 600);
  } catch(e) {
    r.style.display = 'block';
    r.innerHTML = '<div class="result-err">❌ 保存失败</div>';
  }
}

let orderPage = 1;
async function loadOrders(page = 1) {
  orderPage = page;
  try {
    const d = await api(`/api/orders?days=${currentDays}&page=${page}&per_page=20${currentStoreId?'&store_id='+currentStoreId:''}`);
    const tbody = $('#orderTableBody');
    if (!tbody) return;
    if (d.data.length === 0) {
      tbody.innerHTML = '<tr><td colspan="8" style="text-align:center;color:var(--text2);padding:2rem">暂无订单数据，请先导入店铺订单</td></tr>';
      return;
    }
    tbody.innerHTML = d.data.map(o => `
      <tr>
        <td style="font-size:0.8rem;color:var(--text2)">${esc(o.order_no||'—')}</td>
        <td><strong>${esc(o.product_name||'—')}</strong></td>
        <td class="number">${o.quantity}</td>
        <td class="number">¥${fmt(o.unit_price)}</td>
        <td class="number positive">¥${fmt(o.buyer_paid)}</td>
        <td class="number">¥${fmt(o.platform_fee)}</td>
        <td class="number">¥${fmt(o.shipping_cost)}</td>
        <td style="font-size:0.8rem">${esc(o.order_date?.slice(0,10)||'—')}</td>
      </tr>
    `).join('');

    const pager = $('#orderPager');
    if (pager) {
      const totalPages = Math.ceil(d.total / 20);
      pager.innerHTML = totalPages <= 1 ? '' :
        Array.from({length:totalPages}, (_,i) => `<span class="page-btn ${i+1===page?'active':''}" onclick="loadOrders(${i+1})">${i+1}</span>`).join('');
    }
  } catch(e) { /* ignore */ }
}

// ═══════════════════════════════════════
// 预警中心
// ═══════════════════════════════════════
async function renderAlerts() {
  const d = await api('/api/alerts');
  const ma = d.margin_alerts;
  const da = d.dead_stock_alerts;

  return `
    <div class="page-header"><h2>⚠️ 预警中心</h2><p>实时监控利润与库存风险</p></div>
    <div class="alert-grid">
      <div class="alert-stat danger"><div class="val">${ma.loss_count}</div><div class="lbl">🚨 亏损产品</div></div>
      <div class="alert-stat warning"><div class="val">${ma.low_count}</div><div class="lbl">⚠️ 低利润产品</div></div>
      <div class="alert-stat success"><div class="val">${ma.high_count}</div><div class="lbl">🔥 高利润产品</div></div>
      <div class="alert-stat info"><div class="val">${da.count}</div><div class="lbl">💀 死货预警</div></div>
    </div>
    ${ma.loss.length>0?`
    <div class="section"><div class="section-title">🚨 亏损产品</div>
    <div class="table-wrap"><table><thead><tr><th>产品</th><th>利润率</th><th>建议</th></tr></thead>
    <tbody>${ma.loss.map(a=>`<tr><td>${esc(a.name)}</td><td class="number negative">${a.margin}%</td><td>${esc(a.suggestion)}</td></tr>`).join('')}</tbody></table></div></div>`:''}
    ${ma.low.length>0?`
    <div class="section"><div class="section-title">⚠️ 低利润产品</div>
    <div class="table-wrap"><table><thead><tr><th>产品</th><th>利润率</th><th>建议</th></tr></thead>
    <tbody>${ma.low.slice(0,10).map(a=>`<tr><td>${esc(a.name)}</td><td class="number">${a.margin}%</td><td>${esc(a.suggestion)}</td></tr>`).join('')}</tbody></table></div></div>`:''}
    ${ma.high.length>0?`
    <div class="section"><div class="section-title">🔥 高利润产品（建议加大推广）</div>
    <div class="table-wrap"><table><thead><tr><th>产品</th><th>利润率</th><th>建议</th></tr></thead>
    <tbody>${ma.high.slice(0,10).map(a=>`<tr><td>${esc(a.name)}</td><td class="number positive">${a.margin}%</td><td>${esc(a.suggestion)}</td></tr>`).join('')}</tbody></table></div></div>`:''}
    <div class="section"><div class="section-title">💀 死货预警</div>
    <div class="table-wrap"><table><thead><tr><th>产品</th><th>库存</th><th>库存天数</th><th>月销</th><th>建议</th></tr></thead>
    <tbody>${da.items.slice(0,20).map(a=>`<tr><td>${esc(a.name)}</td><td class="number">${a.stock}</td><td class="number">${a.days}天</td><td class="number">${a.monthly_sales}件</td><td>${esc(a.suggestion)}</td></tr>`).join('')}</tbody></table></div></div>`;
}

// ═══════════════════════════════════════
// 数据导入
// ═══════════════════════════════════════
function renderImport() {
  return `
    <div class="page-header"><h2>📥 数据导入</h2><p>四个独立数据通道，每条通道可选店铺</p></div>

    <!-- 通道1：供应商报价（全局共享） -->
    <div class="card" style="margin-bottom:1.5rem;border-left:3px solid var(--primary)">
      <div class="card-badge" style="display:inline-block;background:var(--primary);color:#fff;padding:0.15rem 0.6rem;border-radius:4px;font-size:0.7rem;margin-bottom:0.5rem">通道 1 · 全局共享</div>
      <h3 style="margin-bottom:0.3rem">🏭 供应商报价</h3>
      <p style="color:var(--text2);font-size:0.85rem;margin-bottom:1rem">上传供应商 Excel 报价表，自动解析产品、价格和图片（所有店铺共享）</p>
      <form id="supplierForm">
        <div class="form-group"><label>供应商名称</label><input type="text" name="name" class="form-input" placeholder="例如：捷觅照明" required></div>
        <div class="form-group"><label>供应商代号</label><input type="text" name="code" class="form-input" placeholder="例如：JM" required maxlength="10"></div>
        <div class="form-group"><label>Excel 报价表</label><input type="file" name="file" class="form-input" accept=".xlsx,.xls" required></div>
        <button type="submit" class="btn btn-primary">📤 上传并导入</button>
      </form>
      <div id="supplierResult" style="margin-top:1rem;display:none"></div>
    </div>

    <!-- 通道2：店铺产品 -->
    <div class="card" style="margin-bottom:1.5rem;border-left:3px solid var(--success)">
      <div class="card-badge" style="display:inline-block;background:var(--success);color:#fff;padding:0.15rem 0.6rem;border-radius:4px;font-size:0.7rem;margin-bottom:0.5rem">通道 2</div>
      <h3 style="margin-bottom:0.3rem">🛒 店铺产品</h3>
      <p style="color:var(--text2);font-size:0.85rem;margin-bottom:1rem">从淘宝千牛导出店铺产品 CSV，导入 SKU 和库存数据</p>
      <form id="storeProductForm">
        <div class="form-group"><label>🏪 选择店铺</label><select name="store_id" class="form-input" id="spStore"><option value="">请选择店铺</option></select></div>
        <div class="form-group"><label>千牛产品 CSV 文件</label><input type="file" name="file" class="form-input" accept=".csv"></div>
        <button type="submit" class="btn btn-primary" style="background:var(--success)">📤 上传产品</button>
      </form>
      <div id="storeProductResult" style="margin-top:1rem;display:none"></div>
      <p style="color:var(--warning);font-size:0.75rem;margin-top:0.5rem">💡 千牛 → 商品管理 → 导出CSV → 选择"出售中"商品</p>
    </div>

    <!-- 通道3：当日订单 -->
    <div class="card" style="margin-bottom:1.5rem;border-left:3px solid var(--warning)">
      <div class="card-badge" style="display:inline-block;background:var(--warning);color:#000;padding:0.15rem 0.6rem;border-radius:4px;font-size:0.7rem;margin-bottom:0.5rem">通道 3</div>
      <h3 style="margin-bottom:0.3rem">📦 当日订单</h3>
      <p style="color:var(--text2);font-size:0.85rem;margin-bottom:1rem">从千牛导出当日订单 CSV，导入销售数据用于利润核算</p>
      <form id="storeOrderForm">
        <div class="form-group"><label>🏪 选择店铺</label><select name="store_id" class="form-input" id="soStore"><option value="">请选择店铺</option></select></div>
        <div class="form-group"><label>千牛订单 CSV 文件</label><input type="file" name="file" class="form-input" accept=".csv"></div>
        <button type="submit" class="btn btn-primary" style="background:var(--warning)">📤 上传订单</button>
      </form>
      <div id="storeOrderResult" style="margin-top:1rem;display:none"></div>
      <p style="color:var(--text2);font-size:0.75rem;margin-top:0.5rem">💡 千牛 → 交易管理 → 导出订单 → 选当天时间范围导出</p>
    </div>

    <!-- 通道4：当日退货 -->
    <div class="card" style="margin-bottom:1.5rem;border-left:3px solid var(--danger)">
      <div class="card-badge" style="display:inline-block;background:var(--danger);color:#fff;padding:0.15rem 0.6rem;border-radius:4px;font-size:0.7rem;margin-bottom:0.5rem">通道 4</div>
      <h3 style="margin-bottom:0.3rem">↩️ 当日退货</h3>
      <p style="color:var(--text2);font-size:0.85rem;margin-bottom:1rem">从千牛导出退货/退款 CSV，导入退货损失数据</p>
      <form id="storeReturnForm">
        <div class="form-group"><label>🏪 选择店铺</label><select name="store_id" class="form-input" id="srStore"><option value="">请选择店铺</option></select></div>
        <div class="form-group"><label>千牛退货 CSV 文件</label><input type="file" name="file" class="form-input" accept=".csv"></div>
        <button type="submit" class="btn btn-primary" style="background:var(--danger)">📤 上传退货</button>
      </form>
      <div id="storeReturnResult" style="margin-top:1rem;display:none"></div>
      <p style="color:var(--text2);font-size:0.75rem;margin-top:0.5rem">💡 千牛 → 售后管理 → 导出退款/退货记录</p>
    </div>

    <!-- 固定成本 -->
    <div class="card" style="border-left:3px solid var(--text3)">
      <div class="card-badge" style="display:inline-block;background:var(--text3);color:#000;padding:0.15rem 0.6rem;border-radius:4px;font-size:0.7rem;margin-bottom:0.5rem">⚙️ 设置</div>
      <h3 style="margin-bottom:0.3rem">💸 固定成本</h3>
      <p style="color:var(--text2);font-size:0.85rem;margin-bottom:1rem">人工、场租、其他固定支出（按月分摊，按店铺独立）</p>
      <div id="fixedCostForm" style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:1rem">
        <div class="form-group"><label>💰 人工成本</label><input type="number" id="fcLabor" class="form-input" placeholder="月/元" step="0.01" min="0"></div>
        <div class="form-group"><label>🏠 场租</label><input type="number" id="fcRent" class="form-input" placeholder="月/元" step="0.01" min="0"></div>
        <div class="form-group"><label>📦 其他</label><input type="number" id="fcOther" class="form-input" placeholder="月/元" step="0.01" min="0"></div>
      </div>
      <button class="btn btn-primary" style="margin-top:0.8rem" onclick="saveFixedCosts()">💾 保存</button>
      <div id="fixedCostResult" style="margin-top:0.5rem;display:none"></div>
    </div>`;
}

// ═══════════════════════════════════════
// 使用教程（静态内容）
// ═══════════════════════════════════════
function renderGuide() {
  const step = (n, title, body) => `
    <div class="card" style="margin-bottom:1rem">
      <h3 style="margin:0 0 0.5rem"><span style="display:inline-block;width:1.6rem;height:1.6rem;line-height:1.6rem;text-align:center;background:var(--primary);color:#fff;border-radius:50%;font-size:0.85rem;margin-right:0.5rem">${n}</span>${title}</h3>
      <div style="color:var(--text2);font-size:0.9rem;line-height:1.7">${body}</div>
    </div>`;

  return `
    <div class="page-header"><h2>📖 使用教程</h2><p>从零开始：建店铺 → 导入数据 → 撞单匹配 → 看利润。照着做即可。</p></div>

    <div class="card" style="margin-bottom:1.5rem;border-left:3px solid var(--primary);background:var(--bg2)">
      <strong>⏱️ 一句话流程</strong>
      <p style="color:var(--text2);font-size:0.88rem;margin:0.5rem 0 0;line-height:1.8">
        新建店铺 → 导入供应商报价（全局，一次）→ 选店铺导入店铺产品 → 选店铺导入订单 / 退货
        → 匹配页「一键执行匹配」→ 人工审核确认 → 利润页配成本 → 看利润 / 预警
      </p>
    </div>

    ${step(1, '先建店铺（必做第一步）', `
      系统是<b>多店铺隔离</b>架构，所有产品 / 订单 / 退货导入时都必须先选定店铺。<br>
      操作：点顶部左侧店铺选择器右边的 <b>＋</b> 号 → 浮层里填店铺名 → 回车确定 → 自动选中。<br>
      <span style="color:var(--warning)">注意：顶部「全部店铺」是跨店汇总视图，只用来看总览，<b>不能用来导入</b>。</span>`)}

    ${step(2, '导入供应商报价（通道1 · 全局共享）', `
      到 <b>📥 导入</b> 页第一个卡片，上传供应商 Excel 报价表，自动解析产品、价格、图片，<b>所有店铺共享</b>。<br>
      填供应商名称 + 代号（如 JM）→ 选 Excel → 上传。<br>
      <span style="color:var(--warning)">报价若<b>不含光源</b>，系统会标记，但光源单价需你之后到 <b>📋 报价</b> 页手动补填，否则利润会被高估。</span>`)}

    ${step(3, '导入店铺产品（通道2 · 选店铺）', `
      千牛后台 → 商品管理 → 导出 CSV（选「出售中」）。<br>
      在通道2先选店铺（强制，不选会报错）→ 选 CSV → 上传。这步导入店铺 SKU，还没和报价关联（等第5步匹配）。`)}

    ${step(4, '导入订单 / 退货（通道3、4 · 选店铺）', `
      千牛 → 交易管理 / 售后管理 → 导出 CSV → 选店铺 → 上传。<br>
      订单按订单号去重，<b>可重复导入不会重复</b>。「实付款」即真实成交额（已含折扣满减），无需额外处理优惠。`)}

    ${step(5, '撞单匹配（最关键、需人工介入）', `
      到 <b>🔗 匹配</b> 页点 <b>🚀 一键执行匹配</b>。系统用图片相似度（70%）+ 标题文字（30%）综合打分：<br>
      • 高置信度 → 自动确认<br>
      • 中等置信度 → 进入「待人工审核」列表，你逐条 <b>✅ 确认</b> 或 <b>❌ 拒绝</b><br>
      • 低置信度 → 留在未匹配<br>
      <span style="color:var(--warning)">当前限制：只给单一最佳候选（无备选2/3）；不按灯头数 / 直径等规格精确区分到具体 SKU，请核对图片和标题规格是否真一致再确认。</span>`)}

    ${step(6, '配置成本（影响利润准确度）', `
      到 <b>💰 利润</b> 页：<br>
      • <b>税率</b>：按营收比例计提税务成本<br>
      • <b>速算店铺开支比例</b> + <b>启用速算模式</b>：建议<b>不勾选</b>，用订单真实平台扣点精确计算更准<br>
      • <b>固定开支</b>（人工 / 场租 / 水电 / 其他）：按月填，改输入框自动保存<br>
      • <b>推广费</b>：按日期+渠道逐笔手动登记（无平台自动同步）<br>
      <span style="color:var(--text3)">以上均<b>按店铺独立</b>，切换顶部店铺会跟着变。</span>`)}

    ${step(7, '看利润 & 预警', `
      <b>📊 概览</b> / <b>💰 利润</b>：切顶部周期（今日 / 7 / 30 / 90 天），看每日收支明细、利润 TOP10、全部明细。<br>
      <b>⚠️ 预警</b>：亏损 / 低利润 / 高利润 / 死货预警。切「全部店铺」看汇总，切具体店铺看单店。`)}

    <div class="card" style="border-left:3px solid var(--danger)">
      <h3 style="margin:0 0 0.5rem">⚠️ 哪些必须手动</h3>
      <ol style="color:var(--text2);font-size:0.88rem;line-height:1.9;margin:0;padding-left:1.2rem">
        <li>新建店铺（首次）</li>
        <li>从千牛导出三类 CSV（产品 / 订单 / 退货）—— 系统不连千牛 API</li>
        <li>撞单中等置信度的人工审核确认 / 拒绝</li>
        <li>报价缺光源时补填光源单价</li>
        <li>推广费逐笔登记、固定开支按月填、税率等成本参数设置</li>
      </ol>
    </div>`;
}

function bindImport() {
  // 供应商表单
  const sf = $('#supplierForm');
  if (sf) sf.addEventListener('submit', async e => {
    e.preventDefault();
    const fileInput = sf.querySelector('[name=file]');
    if (!fileInput || !fileInput.files[0]) { toast('请先选择文件', 'error'); return; }
    const btn = sf.querySelector('button');
    btn.disabled = true; btn.textContent = '⏳ 识别中...';
    const r = $('#supplierResult');
    r.style.display = 'block';
    try {
      // 第一步：先预览，让用户确认/纠正列对应（不同供应商表格格式不一）
      const fd = new FormData();
      fd.append('file', fileInput.files[0]);
      const res = await fetch('/api/upload/supplier/preview', {method:'POST', body:fd});
      const data = await res.json();
      if (data.ok) {
        renderSupplierMapping(data);
      } else {
        r.innerHTML = `<div class="result-err">❌ ${esc(data.error)}</div>`;
        toast('识别失败', 'error');
      }
    } catch(err) { toast('识别失败: '+err.message, 'error'); }
    btn.disabled = false; btn.textContent = '📤 上传并导入';
  });

  // 店铺产品表单
  const spf = $('#storeProductForm');
  if (spf) spf.addEventListener('submit', async e => {
    e.preventDefault();
    const btn = spf.querySelector('button');
    btn.disabled = true; btn.textContent = '⏳ 导入中...';
    const fd = new FormData(spf);
    const sid = fd.get('store_id') || currentStoreId;
    if (!sid) {
      toast('请先选择店铺：店铺产品必须归属到具体店铺', 'error');
      btn.disabled = false; btn.textContent = '📤 上传产品';
      return;
    }
    fd.set('store_id', sid);
    try {
      const res = await fetch('/api/upload/store-products', {method:'POST', body:fd});
      const data = await res.json();
      const r = $('#storeProductResult');
      r.style.display = 'block';
      if (data.ok) {
        r.innerHTML = `<div class="result-ok">✅ 导入成功！${data.count} 个SKU</div>`;
        toast('店铺产品导入成功！', 'success');
      } else {
        r.innerHTML = `<div class="result-err">❌ ${esc(data.error)}</div>`;
        toast('导入失败', 'error');
      }
    } catch(err) { toast('上传失败: '+err.message, 'error'); }
    btn.disabled = false; btn.textContent = '📤 上传产品';
  });

  // 店铺订单表单
  const sof = $('#storeOrderForm');
  if (sof) sof.addEventListener('submit', async e => {
    e.preventDefault();
    const btn = sof.querySelector('button');
    btn.disabled = true; btn.textContent = '⏳ 导入中...';
    const fd = new FormData(sof);
    const sid = fd.get('store_id') || currentStoreId;
    if (!sid) {
      toast('请先选择店铺：订单必须归属到具体店铺', 'error');
      btn.disabled = false; btn.textContent = '📤 上传订单';
      return;
    }
    fd.set('store_id', sid);
    try {
      const res = await fetch('/api/upload/store-orders', {method:'POST', body:fd});
      const data = await res.json();
      const r = $('#storeOrderResult');
      r.style.display = 'block';
      if (data.ok) {
        r.innerHTML = `<div class="result-ok">✅ 导入成功！${data.count} 条订单</div>`;
        toast('订单导入成功！', 'success');
      } else {
        r.innerHTML = `<div class="result-err">❌ ${esc(data.error)}</div>`;
        toast('导入失败', 'error');
      }
    } catch(err) { toast('上传失败: '+err.message, 'error'); }
    btn.disabled = false; btn.textContent = '📤 上传订单';
  });

  // 退货表单
  const srf = $('#storeReturnForm');
  if (srf) srf.addEventListener('submit', async e => {
    e.preventDefault();
    const btn = srf.querySelector('button');
    btn.disabled = true; btn.textContent = '⏳ 导入中...';
    const fd = new FormData(srf);
    const sid = fd.get('store_id') || currentStoreId;
    if (!sid) {
      toast('请先选择店铺：退货必须归属到具体店铺', 'error');
      btn.disabled = false; btn.textContent = '📤 上传退货';
      return;
    }
    fd.set('store_id', sid);
    try {
      const res = await fetch('/api/upload/store-returns', {method:'POST', body:fd});
      const data = await res.json();
      const r = $('#storeReturnResult');
      r.style.display = 'block';
      if (data.ok) {
        r.innerHTML = `<div class="result-ok">✅ 导入成功！${data.count} 条退货</div>`;
        toast('退货导入成功！', 'success');
      } else {
        r.innerHTML = `<div class="result-err">❌ ${esc(data.error)}</div>`;
        toast('导入失败', 'error');
      }
    } catch(err) { toast('上传失败: '+err.message, 'error'); }
    btn.disabled = false; btn.textContent = '📤 上传退货';
  });

  // 填充店铺下拉框
  populateStoreDropdowns();
}

// ── 供应商导入：列对应确认（自动猜 + 人工确认） ──
// 渲染"确认列对应"面板：每个关键字段一个下拉框，预选自动识别结果，用户可改
function renderSupplierMapping(data) {
  const r = $('#supplierResult');
  const cols = data.columns || [];
  const fields = data.standard_fields || {};
  const mapping = data.mapping || {};
  const required = ['product_name', 'unit_price'];
  const opt = (sel) => `<option value="">（无）</option>` +
    cols.map(c => `<option value="${esc(c)}" ${c===sel?'selected':''}>${esc(c)}</option>`).join('');
  const rows = Object.keys(fields).map(f => {
    const req = required.includes(f);
    return `<div style="display:flex;align-items:center;gap:0.6rem;margin-bottom:0.5rem">
      <span style="width:110px;color:${req?'var(--warning)':'var(--text2)'};font-size:0.85rem">${esc(fields[f])}${req?' *':''}</span>
      <select class="form-input map-select" data-field="${esc(f)}" style="flex:1">${opt(mapping[f])}</select>
    </div>`;
  }).join('');
  const warn = (data.missing_required && data.missing_required.length)
    ? `<div class="result-err" style="margin-bottom:0.6rem">⚠️ 自动识别没认出：${data.missing_required.map(f=>esc(fields[f]||f)).join('、')}，请在下方手动选择对应的列。</div>`
    : `<div class="result-ok" style="margin-bottom:0.6rem">✅ 已自动识别，请核对下面的列对应是否正确，可手动调整。</div>`;
  const sampleCols = cols.slice(0, 6);
  const sampleTbl = (data.sample && data.sample.length) ? `
    <div style="overflow-x:auto;margin:0.6rem 0"><table style="font-size:0.78rem;width:100%">
      <thead><tr>${sampleCols.map(c=>`<th style="text-align:left;padding:2px 8px;color:var(--text3)">${esc(c)}</th>`).join('')}</tr></thead>
      <tbody>${data.sample.map(row=>`<tr>${sampleCols.map(c=>`<td style="padding:2px 8px">${esc(String(row[c]??''))}</td>`).join('')}</tr>`).join('')}</tbody>
    </table></div>` : '';
  r.innerHTML = `${warn}
    <div style="font-size:0.8rem;color:var(--text3);margin-bottom:0.4rem">数据预览（前几行）：</div>
    ${sampleTbl}
    <div style="font-size:0.8rem;color:var(--text3);margin:0.6rem 0 0.4rem">请确认每个字段对应表里的哪一列（带 * 必填）：</div>
    ${rows}
    <button class="btn btn-primary" style="margin-top:0.6rem" onclick="confirmSupplierImport()">✅ 确认并导入</button>`;
}

// 收集用户确认的列映射 → 带 column_override 真正导入
async function confirmSupplierImport() {
  const sf = $('#supplierForm');
  const fileInput = sf ? sf.querySelector('[name=file]') : null;
  if (!fileInput || !fileInput.files[0]) { toast('文件已丢失，请重新选择', 'error'); return; }
  const override = {};
  $$('.map-select').forEach(sel => { if (sel.value) override[sel.dataset.field] = sel.value; });
  if (!override.product_name || !override.unit_price) {
    toast('请先指定"产品名称"和"价格"对应的列', 'error'); return;
  }
  const r = $('#supplierResult');
  const fd = new FormData();
  fd.append('file', fileInput.files[0]);
  fd.append('name', sf.querySelector('[name=name]').value || '新供应商');
  fd.append('code', sf.querySelector('[name=code]').value || 'NEW');
  fd.append('column_override', JSON.stringify(override));
  try {
    const res = await fetch('/api/upload/supplier', {method:'POST', body:fd});
    const data = await res.json();
    if (data.ok) {
      let html = `<div class="result-ok">✅ 导入成功！${data.quotes} 条报价，${data.images} 张图片</div>`;
      if (data.skipped_rows && data.skipped_rows.length) {
        html += `<div class="result-err" style="margin-top:0.4rem">⚠️ ${data.skipped_rows.length} 行价格无法识别，<b>未入库</b>（请在表格里补上数字价格后重新导入这部分）：<br>${data.skipped_rows.slice(0,10).map(x => `· ${esc(x.name)}（${esc(x.reason)}）`).join('<br>')}</div>`;
      }
      r.innerHTML = html;
      toast('供应商导入成功！', 'success');
    } else {
      r.innerHTML = `<div class="result-err">❌ ${esc(data.error)}</div>`;
      toast('导入失败', 'error');
    }
  } catch(err) { toast('导入失败: '+err.message, 'error'); }
}

// 供 HTML inline onclick 调用
window.confirmSupplierImport = confirmSupplierImport;

// ── 固定成本管理 ──
async function loadFixedCosts() {
  try {
    const sid = currentStoreId ? '?store_id=' + currentStoreId : '';
    const res = await fetch('/api/fixed-costs' + sid);
    const data = await res.json();
    data.data.forEach(c => {
      if (c.type === '人工') { const el = $('#fcLabor'); if (el) el.value = c.amount; }
      if (c.type === '场租') { const el = $('#fcRent'); if (el) el.value = c.amount; }
      if (c.type === '其他') { const el = $('#fcOther'); if (el) el.value = c.amount; }
    });
  } catch(e) { /* ignore */ }
}

async function saveFixedCosts() {
  const costs = [
    { type: '人工', amount: parseFloat($('#fcLabor')?.value||0) },
    { type: '场租', amount: parseFloat($('#fcRent')?.value||0) },
    { type: '其他', amount: parseFloat($('#fcOther')?.value||0) },
  ];
  const r = $('#fixedCostResult');
  r.style.display = 'block';
  try {
    for (const c of costs) {
      const body = { ...c };
      if (currentStoreId) body.store_id = currentStoreId;
      await fetch('/api/fixed-costs', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    }
    r.innerHTML = '<div class="result-ok">✅ 固定成本已保存</div>';
  } catch(e) {
    r.innerHTML = '<div class="result-err">❌ 保存失败</div>';
  }
}

// ── 分页 ──
function paginate(total, pp, pn) {
  const tp = Math.ceil(total/pp);
  if (tp<=1) return '';
  return `<div class="pagination">
    <button class="btn btn-sm" ${pn<=1?'disabled':''} onclick="goPage(${pn-1})">‹ 上一页</button>
    <span class="page-info">${pn} / ${tp}</span>
    <button class="btn btn-sm" ${pn>=tp?'disabled':''} onclick="goPage(${pn+1})">下一页 ›</button>
  </div>`;
}

// ── 全局函数 ──
window.navigate = navigate;
window.setCat = function(cat) { currentCat = cat; currentPageNum = 1; render(currentPage); };
window.setSupplier = function(s) { currentSupplier = s; currentPageNum = 1; render(currentPage); };
window.goPage = function(n) { currentPageNum = n; render(currentPage); };
window.showDetail = showDetail;
window.zoomImg = zoomImg;
window.changeDays = changeDays;
window.customDays = customDays;
window.applyCustomDays = applyCustomDays;
window.editQuote = editQuote;
window.toggleQuoteLock = toggleQuoteLock;
window.previewQuoteImg = previewQuoteImg;
window.saveQuoteEdit = saveQuoteEdit;
window.editProduct = editProduct;
window.toggleProductLock = toggleProductLock;
window.previewProductImg = previewProductImg;
window.searchQuotesForProduct = searchQuotesForProduct;
window.linkQuote = linkQuote;
window.unlinkQuote = unlinkQuote;
window.saveProductEdit = saveProductEdit;
window.openSkuPicker = openSkuPicker;
window.searchQuotesForSku = searchQuotesForSku;
window.linkSku = linkSku;
window.unlinkSku = unlinkSku;
window.filterMatchingRows = filterMatchingRows;
window.saveFixedCosts = saveFixedCosts;
window.saveExpense = saveExpense;
window.saveMarketingCost = saveMarketingCost;
window.saveCostSettings = saveCostSettings;
window.runMatch = runMatch;
window.confirmMatch = confirmMatch;
window.rejectMatch = rejectMatch;
window.changeStore = changeStore;
window.addStore = addStore;
window.submitNewStore = submitNewStore;
window.loadOrders = loadOrders;

// ── 启动 ──
$$('.topnav-item').forEach(item => {
  item.addEventListener('click', () => navigate(item.dataset.page));
});

// 店铺添加按钮 — 双重绑定确保可靠
const storeAddBtn = $('#storeAdd');
if (storeAddBtn) {
  storeAddBtn.addEventListener('click', (e) => {
    e.preventDefault();
    e.stopPropagation();
    addStore();
  });
}

// 初始加载
loadStores();
navigate('home');

})();