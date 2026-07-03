"""渥古灯饰 API 服务 — Flask 后端（完整版）

提供所有核心功能的 REST API：
- 首页统计 / 利润分析 / 预警中心 / 产品管理 / 报价管理 / 订单管理
"""

import sys
import os
import secrets
from pathlib import Path
from datetime import date, datetime, timedelta
from typing import Optional

PROJECT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT))

from flask import Flask, jsonify, request, send_from_directory, send_file, session, redirect
from flask_cors import CORS
from src.db import init_db, get_session
from src.models import (
    Supplier, SupplierQuote, SupplierProductImage,
    Product, ProductImage, ShopSku, Store, Order, Return, MarketingCost, FixedCost, MatchRecord,
    StoreCostSettings,
)
from src.ingest.normalizer import classify_product
from src.ingest.shop_product import import_shop_products
from src.finance.cost_allocator import CostAllocator
from src.alerts.margin import check_margin, AlertLevel
from src.alerts.dead_stock import check_dead_stock
from src.services.import_service import find_or_create_supplier, save_supplier_quotes, save_taobao_orders
from src.matcher.match_workflow import MatchWorkflow
import pandas as pd

app = Flask(__name__, static_folder='static', static_url_path='')
# 上传大小上限 64MB:供应商报价表(含图)通常几MB~几十MB,够用;防超大文件拖垮服务
app.config['MAX_CONTENT_LENGTH'] = 64 * 1024 * 1024
# 跨域:同源前端不需要跨域;如需第三方调用,把 origins 改成你的白名单域名
CORS(app)
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'


# ═══════════════════════════════════════════════════════════════
#  登录门禁(公司内网共享密码) — data/ 下的文件不进 git,重启不丢密钥/密码
# ═══════════════════════════════════════════════════════════════

def _get_or_create_secret_key() -> str:
    """Flask session 签名密钥：持久化到本地文件，重启服务不会让所有人掉登录"""
    key_file = PROJECT / 'data' / '.secret_key'
    if key_file.exists():
        return key_file.read_text().strip()
    key = secrets.token_hex(32)
    key_file.parent.mkdir(parents=True, exist_ok=True)
    key_file.write_text(key)
    return key


def _get_login_password() -> str:
    """登录密码：环境变量 WOGU_PASSWORD 优先；否则首次启动随机生成并持久化保存。"""
    env_pw = os.environ.get('WOGU_PASSWORD')
    if env_pw:
        return env_pw
    pw_file = PROJECT / 'data' / '.login_password'
    if pw_file.exists():
        return pw_file.read_text().strip()
    pw = secrets.token_urlsafe(9)
    pw_file.parent.mkdir(parents=True, exist_ok=True)
    pw_file.write_text(pw)
    return pw


app.secret_key = _get_or_create_secret_key()
_LOGIN_PASSWORD = _get_login_password()
if not os.environ.get('WOGU_PASSWORD'):
    print(f"🔑 本次登录密码（已保存到 data/.login_password，固定密码请设置环境变量 WOGU_PASSWORD）：{_LOGIN_PASSWORD}")

_LOGIN_PAGE = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>登录 · 渥古灯饰</title>
<style>
body{{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:#0d0f1a;color:#e6e8f0;
  display:flex;align-items:center;justify-content:center;height:100vh;margin:0}}
form{{background:#161929;padding:2.5rem;border-radius:12px;width:300px;box-shadow:0 8px 30px rgba(0,0,0,.4)}}
h2{{margin:0 0 1.2rem;text-align:center}}
input{{width:100%;box-sizing:border-box;padding:0.7rem;margin-bottom:1rem;border-radius:6px;
  border:1px solid #2a2e45;background:#0d0f1a;color:#e6e8f0;font-size:1rem}}
button{{width:100%;padding:0.7rem;border:none;border-radius:6px;background:#6366f1;color:#fff;
  font-size:1rem;cursor:pointer}}
.err{{color:#f87171;font-size:0.85rem;text-align:center;margin:-0.5rem 0 1rem}}
</style></head><body>
<form method="POST" action="/login">
  <h2>💡 渥古灯饰</h2>
  {error}
  <input type="password" name="password" placeholder="请输入访问密码" autofocus required>
  <button type="submit">进入</button>
</form></body></html>"""


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        pw = request.form.get('password', '')
        if secrets.compare_digest(pw, _LOGIN_PASSWORD):
            session['authed'] = True
            session.permanent = True
            return redirect('/')
        return _LOGIN_PAGE.format(error='<div class="err">密码错误</div>'), 401
    return _LOGIN_PAGE.format(error='')


@app.route('/logout')
def logout():
    session.clear()
    return redirect('/login')


@app.before_request
def _require_login():
    if request.path in ('/login', '/logout'):
        return
    if not session.get('authed'):
        if request.path.startswith('/api/'):
            return jsonify({'error': '未登录，请刷新页面重新登录'}), 401
        return redirect('/login')

@app.after_request
def add_no_cache(response):
    """禁用缓存，确保每次刷新都拿到最新文件"""
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response

init_db()


def _read_csv_with_fallback(file_path: str) -> pd.DataFrame:
    """读取CSV，自动尝试GBK/UTF-8编码（千牛/淘宝后台导出常见GBK编码）"""
    try:
        return pd.read_csv(file_path, encoding='gbk')
    except UnicodeDecodeError:
        return pd.read_csv(file_path, encoding='utf-8')


def _normalize_csv_encoding(file_path: str) -> str:
    """把GBK编码的CSV统一转成UTF-8临时文件，返回新文件路径（供只支持UTF-8读取的解析器使用）"""
    df = _read_csv_with_fallback(file_path)
    import tempfile
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.csv', mode='w', encoding='utf-8')
    df.to_csv(tmp.name, index=False)
    tmp.close()
    return tmp.name


# ═══════════════════════════════════════════════════════════════
#  首页统计
# ═══════════════════════════════════════════════════════════════

@app.route('/api/stores', methods=['GET', 'POST'])
def stores():
    """店铺管理"""
    s = get_session()
    try:
        if request.method == 'POST':
            data = request.get_json()
            if not data:
                return jsonify({'error': '请求体不能为空'}), 400
            name = data.get('name', '').strip()
            code = data.get('code', '').strip()
            if not name:
                return jsonify({'error': '店铺名不能为空'}), 400
            existing = s.query(Store).filter(Store.name == name).first()
            if existing:
                return jsonify({'ok': True, 'store': {'id': existing.id, 'name': existing.name, 'code': existing.code}})
            store = Store(name=name, code=code or name)
            s.add(store)
            s.commit()
            return jsonify({'ok': True, 'store': {'id': store.id, 'name': store.name, 'code': store.code}})

        stores = s.query(Store).all()
        return jsonify({'data': [{'id': st.id, 'name': st.name, 'code': st.code} for st in stores]})
    except Exception as e:
        s.rollback()
        return jsonify({'error': str(e)}), 400
    finally:
        s.close()


@app.route('/api/stats')
def stats():
    s = get_session()
    try:
        days = int(request.args.get('days', 30))
        store_id = request.args.get('store_id')
        product_count = s.query(Product).filter(Product.status == 'active').count()
        quote_count = s.query(SupplierQuote).count()
        supplier_count = s.query(Supplier).count()

        # 店铺过滤
        sku_q = s.query(ShopSku)
        order_q = s.query(Order).filter(Order.is_brush_order == False)
        if store_id:
            sku_q = sku_q.filter(ShopSku.store_id == int(store_id))
            order_q = order_q.filter(Order.store_id == int(store_id))
        sku_count = sku_q.count()

        # 计算利润数据（按日期范围）
        today = date.today()
        start = today - timedelta(days=days)
        allocator = CostAllocator(s)
        allocations = allocator.allocate_by_date_range(start, today, store_id=int(store_id) if store_id else None)
        total_revenue = sum(a.total_sales for a in allocations)
        total_profit = sum(a.net_profit for a in allocations)
        margins = [a.profit_margin for a in allocations if a.total_sales > 0]
        avg_margin = round(sum(margins) / len(margins), 1) if margins else 0

        order_count = order_q.filter(
            Order.order_date >= start, Order.order_date <= today
        ).count()

        high = sum(1 for a in allocations if a.profit_margin >= 30)
        low = sum(1 for a in allocations if 0 < a.profit_margin <= 10)
        loss = sum(1 for a in allocations if a.profit_margin < 0)

        # 死货
        dead = 0
        for sku in s.query(ShopSku).all():
            a = check_dead_stock(sku.taobao_title, sku.id, sku.stock_qty or 0,
                                 sku.last_sale_date or '2026-01-01', sku.monthly_avg_sales or 0)
            if a:
                dead += 1

        # 分类统计
        cats = _quote_categories(s)

        return jsonify({
            'period_days': days,
            'period_start': start.strftime('%Y-%m-%d'),
            'period_end': today.strftime('%Y-%m-%d'),
            'products': product_count, 'quotes': quote_count,
            'skus': sku_count, 'orders': order_count,
            'suppliers': supplier_count,
            'total_revenue': round(total_revenue, 2),
            'total_profit': round(total_profit, 2),
            'avg_margin': avg_margin,
            'high_profit': high, 'low_profit': low, 'loss': loss,
            'dead_stock': dead,
            'quote_categories': cats,
        })
    finally:
        s.close()

def _quote_categories(s):
    quotes = s.query(SupplierQuote).all()
    cats = {}
    for q in quotes:
        cat = classify_product(q.product_name)
        cats[cat] = cats.get(cat, 0) + 1
    return cats


# ═══════════════════════════════════════════════════════════════
#  利润分析
# ═══════════════════════════════════════════════════════════════

@app.route('/api/fixed-costs', methods=['GET', 'POST'])
def fixed_costs():
    """固定成本管理（人工、场租、其他）— 按店铺隔离"""
    s = get_session()
    try:
        if request.method == 'POST':
            data = request.get_json()
            cost_type = data.get('type')
            amount = float(data.get('amount', 0))
            rule = data.get('rule', '')
            store_id = data.get('store_id') or None

            q = s.query(FixedCost).filter(FixedCost.cost_type == cost_type)
            if store_id:
                q = q.filter(FixedCost.store_id == int(store_id))
            else:
                q = q.filter(FixedCost.store_id == None)
            existing = q.first()

            if existing:
                existing.monthly_amount = amount
                existing.allocation_rule = rule
            else:
                s.add(FixedCost(cost_type=cost_type, monthly_amount=amount, allocation_rule=rule, store_id=int(store_id) if store_id else None))
            s.commit()
            return jsonify({'ok': True})

        store_id = request.args.get('store_id') or None
        q = s.query(FixedCost)
        if store_id:
            q = q.filter(FixedCost.store_id == int(store_id))
        else:
            q = q.filter(FixedCost.store_id == None)
        costs = q.all()
        return jsonify({
            'data': [{'id': c.id, 'type': c.cost_type, 'amount': c.monthly_amount, 'rule': c.allocation_rule, 'store_id': c.store_id} for c in costs],
            'total': sum(c.monthly_amount for c in costs),
        })
    finally:
        s.close()


@app.route('/api/marketing-costs', methods=['GET', 'POST'])
def marketing_costs():
    """推广费管理（按日期+渠道记录，按店铺隔离）"""
    s = get_session()
    try:
        if request.method == 'POST':
            data = request.get_json()
            if not data:
                return jsonify({'error': '请求体不能为空'}), 400
            amount = float(data.get('amount', 0))
            channel = data.get('channel', '') or '其他'
            cost_type = data.get('cost_type', '') or channel
            store_id = data.get('store_id') or None
            date_str = data.get('date')
            cost_date = pd.to_datetime(date_str).to_pydatetime() if date_str else datetime.now()
            notes = data.get('notes') or None

            s.add(MarketingCost(
                cost_type=cost_type, amount=amount, channel=channel,
                date=cost_date, notes=notes,
                store_id=int(store_id) if store_id else None,
            ))
            s.commit()
            return jsonify({'ok': True})

        store_id = request.args.get('store_id') or None
        days = int(request.args.get('days', 30))
        today = date.today()
        start = today - timedelta(days=days)
        q = s.query(MarketingCost).filter(MarketingCost.date >= start)
        if store_id:
            q = q.filter(MarketingCost.store_id == int(store_id))
        else:
            q = q.filter(MarketingCost.store_id == None)
        costs = q.order_by(MarketingCost.date.desc()).all()
        return jsonify({
            'data': [{
                'id': c.id, 'channel': c.channel, 'amount': c.amount,
                'date': c.date.strftime('%Y-%m-%d') if c.date else None,
                'notes': c.notes, 'store_id': c.store_id,
            } for c in costs],
            'total': round(sum(c.amount for c in costs), 2),
        })
    except Exception as e:
        s.rollback()
        return jsonify({'error': str(e)}), 400
    finally:
        s.close()


def _get_store_cost_settings(session, store_id):
    """获取店铺成本配置：按store_id查询，回退全局默认，再回退硬编码默认值（不入库，仅返回值对象）"""
    settings = None
    sid = int(store_id) if store_id else None
    if sid:
        settings = session.query(StoreCostSettings).filter(StoreCostSettings.store_id == sid).first()
    if settings is None:
        settings = session.query(StoreCostSettings).filter(StoreCostSettings.store_id.is_(None)).first()
    if settings is None:
        settings = StoreCostSettings(tax_rate=0.0, use_estimate_mode=False, estimate_overhead_rate=0.20)
    return settings


@app.route('/api/cost-settings', methods=['GET', 'POST'])
def cost_settings():
    """店铺成本配置管理：税率 / 店铺开支速算模式 / 速算比例"""
    s = get_session()
    try:
        if request.method == 'POST':
            data = request.get_json()
            if not data:
                return jsonify({'error': '请求体不能为空'}), 400
            store_id = data.get('store_id') or None
            sid = int(store_id) if store_id else None

            q = s.query(StoreCostSettings).filter(
                StoreCostSettings.store_id == sid if sid else StoreCostSettings.store_id.is_(None)
            )
            existing = q.first()
            if not existing:
                existing = StoreCostSettings(store_id=sid)
                s.add(existing)

            existing.tax_rate = float(data.get('tax_rate', existing.tax_rate or 0.0))
            existing.use_estimate_mode = bool(data.get('use_estimate_mode', existing.use_estimate_mode))
            existing.estimate_overhead_rate = float(
                data.get('estimate_overhead_rate', existing.estimate_overhead_rate or 0.20)
            )
            s.commit()
            return jsonify({'ok': True})

        store_id = request.args.get('store_id')
        settings = _get_store_cost_settings(s, store_id)
        return jsonify({
            'tax_rate': settings.tax_rate,
            'use_estimate_mode': settings.use_estimate_mode,
            'estimate_overhead_rate': settings.estimate_overhead_rate,
        })
    except Exception as e:
        s.rollback()
        return jsonify({'error': str(e)}), 400
    finally:
        s.close()


@app.route('/api/profit')
def profit():
    s = get_session()
    try:
        days = int(request.args.get('days', 30))
        store_id = request.args.get('store_id')
        today = date.today()
        start = today - timedelta(days=days)
        allocator = CostAllocator(s)
        allocations = allocator.allocate_by_date_range(start, today, store_id=int(store_id) if store_id else None)

        # 按利润排序
        top = sorted(allocations, key=lambda a: a.profit_margin, reverse=True)[:10]
        bottom = sorted(allocations, key=lambda a: a.profit_margin)[:10]

        total_rev = sum(a.total_sales for a in allocations)
        total_profit = sum(a.net_profit for a in allocations)
        margins = [a.profit_margin for a in allocations if a.total_sales > 0]
        avg_margin = round(sum(margins) / len(margins), 1) if margins else 0

        # 店铺开支构成：税务/光源/精确vs速算占比对比
        total_light_source = round(sum(a.light_source_cost for a in allocations), 2)
        total_tax = round(sum(a.tax_cost for a in allocations), 2)
        total_store_overhead = round(sum(a.store_overhead for a in allocations), 2)
        actual_overhead_rate = round(total_store_overhead / total_rev * 100, 1) if total_rev > 0 else 0.0
        is_estimated = allocations[0].is_estimated if allocations else False

        # 退货损失汇总
        ret_q = s.query(Return).filter(
            Return.return_date >= start, Return.return_date <= today
        )
        if store_id:
            ret_q = ret_q.filter(Return.store_id == int(store_id))
        returns = ret_q.all()
        total_return_loss = round(sum(
            r.loss_amount + r.return_shipping_cost + r.return_packaging_cost
            for r in returns
        ), 2)
        total_refunds = round(sum(r.return_amount for r in returns), 2)

        # 固定成本
        fixed = {c.cost_type: c.monthly_amount for c in (
            s.query(FixedCost).filter(FixedCost.store_id == int(store_id)).all() if store_id
            else s.query(FixedCost).filter(FixedCost.store_id == None).all()
        )}

        cost_cfg = _get_store_cost_settings(s, store_id)

        return jsonify({
            'period_days': days,
            'total_revenue': round(total_rev, 2),
            'total_profit': round(total_profit, 2),
            'avg_margin': avg_margin,
            'sku_count': len(allocations),
            'return_loss': total_return_loss,
            'total_refunds': total_refunds,
            'return_count': len(returns),
            'light_source_cost': total_light_source,
            'tax_cost': total_tax,
            'store_overhead': {
                'total': total_store_overhead,
                'is_estimated': is_estimated,
                'actual_rate': actual_overhead_rate,
                'configured_estimate_rate': round(cost_cfg.estimate_overhead_rate * 100, 1),
            },
            'fixed_costs': {
                'labor': fixed.get('人工', 0),
                'rent': fixed.get('场租', 0),
                'utilities': fixed.get('水电', 0),
                'other': fixed.get('其他', 0),
            },
            'top_profit': [{
                'name': a.sku_title[:40], 'sku_id': a.sku_id,
                'profit': round(a.net_profit, 2), 'margin': round(a.profit_margin, 1),
                'revenue': round(a.total_sales, 2),
            } for a in top],
            'bottom_profit': [{
                'name': a.sku_title[:40], 'sku_id': a.sku_id,
                'profit': round(a.net_profit, 2), 'margin': round(a.profit_margin, 1),
                'revenue': round(a.total_sales, 2),
            } for a in bottom],
        })
    finally:
        s.close()


@app.route('/api/daily-breakdown')
def daily_breakdown():
    """每日收支明细 — 按天返回收入、支出、利润

    复用 CostAllocator 逐日计算，与 /api/profit 口径一致
    （此前这里是独立的一套简化算法，完全没有计入采购成本，已改掉）。
    """
    s = get_session()
    try:
        days = int(request.args.get('days', 30))
        store_id = request.args.get('store_id')
        store_id_int = int(store_id) if store_id else None
        today = date.today()
        start = today - timedelta(days=days - 1)
        allocator = CostAllocator(s)

        result = []
        for offset in range(days):
            d = start + timedelta(days=offset)
            allocations = allocator.allocate_by_date_range(d, d, store_id=store_id_int)

            daily_revenue = sum(a.total_sales for a in allocations)
            daily_purchase_cost = sum(a.purchase_cost + a.light_source_cost for a in allocations)
            daily_platform_fee = sum(a.platform_fee for a in allocations)
            daily_shipping = sum(a.shipping_cost for a in allocations)
            daily_tax = sum(a.tax_cost for a in allocations)
            daily_return_loss = sum(a.total_refunds for a in allocations)
            daily_marketing = sum(a.marketing_share for a in allocations)
            daily_fixed = sum(a.fixed_cost_share for a in allocations)
            daily_profit = sum(a.net_profit for a in allocations)

            result.append({
                'date': d.strftime('%Y-%m-%d'),
                'revenue': round(daily_revenue, 2),
                'purchase_cost': round(daily_purchase_cost, 2),
                'platform_fee': round(daily_platform_fee, 2),
                'shipping': round(daily_shipping, 2),
                'tax_cost': round(daily_tax, 2),
                'return_loss': round(daily_return_loss, 2),
                'marketing': round(daily_marketing, 2),
                'fixed_cost': round(daily_fixed, 2),
                'profit': round(daily_profit, 2),
            })

        return jsonify({'data': result, 'days': days})
    finally:
        s.close()


@app.route('/api/profit/detail')
def profit_detail():
    s = get_session()
    try:
        days = int(request.args.get('days', 30))
        page = int(request.args.get('page', 1))
        per_page = int(request.args.get('per_page', 20))
        sort = request.args.get('sort', 'margin')  # margin, revenue, profit
        cat = request.args.get('category')
        store_id = request.args.get('store_id')

        today = date.today()
        start = today - timedelta(days=days)
        allocator = CostAllocator(s)
        allocations = allocator.allocate_by_date_range(start, today, store_id=int(store_id) if store_id else None)

        if cat:
            allocations = [a for a in allocations
                          if a.product_id and _get_product_category(s, a.product_id) == cat]

        if sort == 'revenue':
            allocations.sort(key=lambda a: a.total_sales, reverse=True)
        elif sort == 'profit':
            allocations.sort(key=lambda a: a.net_profit, reverse=True)
        else:
            allocations.sort(key=lambda a: a.profit_margin, reverse=True)

        total = len(allocations)
        page_items = allocations[(page-1)*per_page: page*per_page]

        return jsonify({
            'total': total, 'page': page, 'per_page': per_page,
            'data': [{
                'sku_id': a.sku_id, 'name': a.sku_title[:50],
                'revenue': round(a.total_sales, 2),
                'cost': round(a.total_cost, 2),
                'profit': round(a.net_profit, 2),
                'margin': round(a.profit_margin, 1),
                'purchase_cost': round(a.purchase_cost, 2),
                'light_source_cost': round(a.light_source_cost, 2),
                'tax_cost': round(a.tax_cost, 2),
                'store_overhead': round(a.store_overhead, 2),
                'is_estimated': a.is_estimated,
                'marketing_share': round(a.marketing_share, 2),
                'fixed_share': round(a.fixed_cost_share, 2),
                'product_id': a.product_id,
            } for a in page_items]
        })
    finally:
        s.close()


def _get_product_category(session, product_id):
    p = session.query(Product).get(product_id)
    return p.category if p else ''

def _get_product_suppliers(session, product_id):
    quotes = session.query(SupplierQuote).filter(
        SupplierQuote.product_id == product_id
    ).all()
    return list(set(q.supplier.name for q in quotes if q.supplier))


@app.route('/api/revenue-trend')
def revenue_trend():
    s = get_session()
    try:
        days = int(request.args.get('days', 30))
        today = date.today()
        start = today - timedelta(days=days)

        trends = []
        for d in range(days):
            day = start + timedelta(days=d)
            day_start = datetime.combine(day, datetime.min.time())
            day_end = datetime.combine(day, datetime.max.time())

            orders = s.query(Order).filter(
                Order.order_date >= day_start, Order.order_date <= day_end,
                Order.is_brush_order == False,
            ).all()

            revenue = round(sum(o.buyer_paid for o in orders), 2)
            platform_fee = round(sum(o.platform_fee for o in orders), 2)
            shipping = round(sum(o.shipping_cost for o in orders), 2)

            # 推广费用：按天均摊
            day_marketing = s.query(MarketingCost).filter(
                MarketingCost.date >= day_start,
                MarketingCost.date <= day_end
            ).all()
            marketing = round(sum(m.amount for m in day_marketing), 2)

            trends.append({
                'date': day.strftime('%m-%d'),
                'revenue': revenue,
                'platform_fee': platform_fee,
                'marketing': marketing,
                'shipping': shipping,
                'orders': len(orders),
            })

        return jsonify({'trends': trends})
    finally:
        s.close()


# ═══════════════════════════════════════════════════════════════
#  预警中心
# ═══════════════════════════════════════════════════════════════

@app.route('/api/alerts')
def alerts():
    s = get_session()
    try:
        store_id = request.args.get('store_id')
        today = date.today()
        start = today - timedelta(days=30)
        allocator = CostAllocator(s)
        allocations = allocator.allocate_by_date_range(start, today, store_id=int(store_id) if store_id else None)

        # 利润率预警
        margin_alerts = []
        for a in allocations:
            alert = check_margin(a.sku_title, a.sku_id, a.profit_margin)
            if alert.alert_level != AlertLevel.NORMAL:
                margin_alerts.append({
                    'name': a.sku_title[:40], 'sku_id': a.sku_id,
                    'margin': round(a.profit_margin, 1),
                    'level': alert.alert_level.value,
                    'suggestion': alert.suggestion,
                })

        # 死货预警
        dead_alerts = []
        for sku in s.query(ShopSku).all():
            a = check_dead_stock(sku.taobao_title, sku.id, sku.stock_qty or 0,
                                 sku.last_sale_date or '2026-01-01', sku.monthly_avg_sales or 0)
            if a:
                dead_alerts.append({
                    'name': a.product_name[:40], 'sku_id': a.sku_id,
                    'stock': a.current_stock, 'days': a.days_in_stock,
                    'monthly_sales': a.monthly_sales, 'suggestion': a.suggestion,
                })

        high = [a for a in margin_alerts if a['level'] == 'high']
        low = [a for a in margin_alerts if a['level'] == 'low']
        loss = [a for a in margin_alerts if a['level'] == 'loss']

        return jsonify({
            'margin_alerts': {
                'high': high, 'low': low, 'loss': loss,
                'high_count': len(high), 'low_count': len(low), 'loss_count': len(loss),
            },
            'dead_stock_alerts': {
                'items': sorted(dead_alerts, key=lambda a: a['days'], reverse=True)[:20],
                'count': len(dead_alerts),
            },
        })
    finally:
        s.close()


# ═══════════════════════════════════════════════════════════════
#  产品管理
# ═══════════════════════════════════════════════════════════════

@app.route('/api/products')
def products():
    s = get_session()
    try:
        page = int(request.args.get('page', 1))
        per_page = int(request.args.get('per_page', 20))
        cat = request.args.get('category')
        supplier = request.args.get('supplier')
        q = s.query(Product)
        if cat:
            q = q.filter(Product.category == cat)
        if supplier:
            # 筛选有该供应商报价的产品
            supplier_ids = s.query(SupplierQuote.product_id).filter(
                SupplierQuote.supplier.has(Supplier.name == supplier)
            ).distinct().subquery()
            q = q.filter(Product.id.in_(s.query(supplier_ids.c.product_id)))
        total = q.count()
        rows = q.order_by(Product.id).offset((page-1)*per_page).limit(per_page).all()

        return jsonify({
            'total': total, 'page': page, 'per_page': per_page,
            'data': [{
                'id': r.id, 'name': r.name, 'category': r.category,
                'status': r.status, 'created_at': r.created_at.isoformat() if r.created_at else None,
                'images': _get_product_images(s, r.id),
                'quote_count': s.query(SupplierQuote).filter(SupplierQuote.product_id == r.id).count(),
                'sku_count': s.query(ShopSku).filter(ShopSku.product_id == r.id).count(),
                'suppliers': _get_product_suppliers(s, r.id),
            } for r in rows]
        })
    finally:
        s.close()


def _get_product_images(session, product_id):
    imgs = session.query(ProductImage).filter(
        ProductImage.product_id == product_id
    ).order_by(ProductImage.sort_order).all()
    return [{'path': i.image_path, 'is_main': i.is_main} for i in imgs]


@app.route('/api/products/<int:product_id>')
def product_detail(product_id):
    s = get_session()
    try:
        p = s.query(Product).get(product_id)
        if not p:
            return jsonify({'error': '产品不存在'}), 404

        quotes = s.query(SupplierQuote).filter(
            SupplierQuote.product_id == product_id
        ).order_by(SupplierQuote.unit_price).all()

        skus = s.query(ShopSku).filter(
            ShopSku.product_id == product_id
        ).all()

        return jsonify({
            'id': p.id, 'name': p.name, 'category': p.category,
            'status': p.status, 'created_at': p.created_at.isoformat() if p.created_at else None,
            'images': _get_product_images(s, p.id),
            'quotes': [{
                'id': q.id, 'product_name': q.product_name,
                'unit_price': q.unit_price, 'dimensions': q.dimensions,
                'supplier_name': q.supplier.name if q.supplier else '',
            } for q in quotes],
            'skus': [{
                'id': sku.id, 'taobao_title': sku.taobao_title,
                'selling_price': sku.selling_price, 'cost_price': sku.cost_price,
                'stock_qty': sku.stock_qty, 'monthly_avg_sales': sku.monthly_avg_sales,
            } for sku in skus],
        })
    finally:
        s.close()


@app.route('/api/products/<int:product_id>', methods=['POST'])
def update_product(product_id):
    """修改产品名称/分类（图库 解锁→改→锁定 的保存动作）"""
    s = get_session()
    try:
        p = s.query(Product).get(product_id)
        if not p:
            return jsonify({'error': '产品不存在'}), 404
        data = request.get_json() or {}
        if 'name' in data:
            name = str(data.get('name') or '').strip()
            if not name:
                return jsonify({'error': '产品名称不能为空'}), 400
            p.name = name
        if 'category' in data:
            p.category = str(data.get('category')).strip() or None
        s.commit()
        return jsonify({'ok': True})
    except Exception as e:
        s.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        s.close()


@app.route('/api/products/<int:product_id>/image', methods=['POST'])
def update_product_image(product_id):
    """替换产品主图"""
    import time
    s = get_session()
    try:
        p = s.query(Product).get(product_id)
        if not p:
            return jsonify({'error': '产品不存在'}), 404
        f = request.files.get('file')
        if not f or not f.filename:
            return jsonify({'error': '请上传图片文件'}), 400
        img_dir = Path('data/images') / 'products'
        img_dir.mkdir(parents=True, exist_ok=True)
        suffix = Path(f.filename).suffix.lower() or '.png'
        fname = f"p{product_id}_{int(time.time())}{suffix}"
        f.save(str(img_dir / fname))
        rel = f"data/images/products/{fname}"
        existing = s.query(ProductImage).filter_by(product_id=product_id, is_main=True).first()
        if existing:
            existing.image_path = rel
        else:
            s.add(ProductImage(product_id=product_id, image_path=rel, is_main=True))
        s.commit()
        return jsonify({'ok': True, 'path': rel})
    except Exception as e:
        s.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        s.close()


@app.route('/api/products/<int:product_id>/link-quote', methods=['POST'])
def link_quote_to_product(product_id):
    """把某条供应商报价关联到该产品（图库"增加供应商"）"""
    s = get_session()
    try:
        p = s.query(Product).get(product_id)
        if not p:
            return jsonify({'error': '产品不存在'}), 404
        qid = (request.get_json() or {}).get('quote_id')
        quote = s.query(SupplierQuote).get(int(qid)) if qid else None
        if not quote:
            return jsonify({'error': '报价不存在'}), 404
        quote.product_id = product_id
        s.commit()
        return jsonify({'ok': True})
    except (ValueError, TypeError):
        return jsonify({'error': 'quote_id 无效'}), 400
    except Exception as e:
        s.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        s.close()


@app.route('/api/products/<int:product_id>/unlink-quote', methods=['POST'])
def unlink_quote_from_product(product_id):
    """解除某条供应商报价与该产品的关联（图库"删减供应商"）"""
    s = get_session()
    try:
        qid = (request.get_json() or {}).get('quote_id')
        quote = s.query(SupplierQuote).get(int(qid)) if qid else None
        if not quote:
            return jsonify({'error': '报价不存在'}), 404
        if quote.product_id == product_id:
            quote.product_id = None
            s.commit()
        return jsonify({'ok': True})
    except (ValueError, TypeError):
        return jsonify({'error': 'quote_id 无效'}), 400
    except Exception as e:
        s.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        s.close()


@app.route('/api/quotes/search')
def search_quotes():
    """按产品名/货号搜索供应商报价（图库"添加供应商"的选择器用）"""
    s = get_session()
    try:
        kw = (request.args.get('q') or '').strip()
        query = s.query(SupplierQuote)
        if kw:
            like = f"%{kw}%"
            query = query.filter(
                SupplierQuote.product_name.like(like)
                | SupplierQuote.product_code.like(like)
            )
        rows = query.order_by(SupplierQuote.id).limit(30).all()
        return jsonify({'data': [{
            'id': r.id, 'product_name': r.product_name, 'product_code': r.product_code,
            'unit_price': r.unit_price, 'category': r.category,
            'supplier_name': r.supplier.name if r.supplier else '',
            'product_id': r.product_id,
        } for r in rows]})
    finally:
        s.close()


# ═══════════════════════════════════════════════════════════════
#  匹配管理
# ═══════════════════════════════════════════════════════════════

@app.route('/api/skus')
def list_skus():
    """列出店铺SKU(店铺产品)及其已关联的供应商报价 — 手动匹配页用

    未关联的排在前面(匹配页的主要工作对象就是它们)；已关联报价一次性
    批量查出，避免每个SKU单独查一次的 N+1 问题。
    """
    s = get_session()
    try:
        store_id = request.args.get('store_id')
        q = s.query(ShopSku).filter(ShopSku.is_isolated == False)
        if store_id:
            q = q.filter(ShopSku.store_id == int(store_id))
        rows = q.order_by(ShopSku.matched_quote_id.isnot(None), ShopSku.id).all()

        quote_ids = {sku.matched_quote_id for sku in rows if sku.matched_quote_id}
        quotes_by_id = {}
        if quote_ids:
            for quote in s.query(SupplierQuote).filter(SupplierQuote.id.in_(quote_ids)):
                quotes_by_id[quote.id] = {
                    'id': quote.id, 'product_name': quote.product_name,
                    'unit_price': quote.unit_price,
                    'supplier_name': quote.supplier.name if quote.supplier else '',
                }

        out = [{
            'id': sku.id, 'taobao_title': sku.taobao_title, 'spec': sku.spec,
            'image_path': sku.image_path,
            'matched_quote': quotes_by_id.get(sku.matched_quote_id),
        } for sku in rows]
        return jsonify({'data': out, 'total': len(out)})
    finally:
        s.close()


@app.route('/api/sku/<int:sku_id>/suggest-quotes')
def suggest_sku_quotes(sku_id):
    """给店铺SKU推荐最可能对应的供应商报价（按文字/规格/品类综合打分排序）。

    只返回排序建议，不做任何写入；最终关联仍要人工在前端点击确认。
    """
    s = get_session()
    try:
        from src.matcher.quote_recommender import suggest_quotes_for_sku
        results = suggest_quotes_for_sku(s, sku_id, top_n=5)
        return jsonify({'data': [
            {
                'quote_id': r.quote_id, 'product_name': r.product_name,
                'product_code': r.product_code, 'supplier_name': r.supplier_name,
                'unit_price': r.unit_price, 'score': r.score,
            } for r in results
        ]})
    finally:
        s.close()


@app.route('/api/sku/<int:sku_id>/link-quote', methods=['POST'])
def link_sku_quote(sku_id):
    """把店铺SKU手动关联到某条供应商报价（用户精准指定，取代模糊自动匹配）"""
    s = get_session()
    try:
        sku = s.query(ShopSku).get(sku_id)
        if not sku:
            return jsonify({'error': 'SKU不存在'}), 404
        qid = (request.get_json() or {}).get('quote_id')
        quote = s.query(SupplierQuote).get(int(qid)) if qid else None
        if not quote:
            return jsonify({'error': '报价不存在'}), 404
        sku.matched_quote_id = quote.id
        sku.match_method = 'manual'
        sku.match_confidence = 1.0
        if quote.product_id:
            sku.product_id = quote.product_id
        s.commit()
        return jsonify({'ok': True})
    except (ValueError, TypeError):
        return jsonify({'error': 'quote_id 无效'}), 400
    except Exception as e:
        s.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        s.close()


@app.route('/api/sku/<int:sku_id>/unlink-quote', methods=['POST'])
def unlink_sku_quote(sku_id):
    """解除店铺SKU与供应商报价的关联"""
    s = get_session()
    try:
        sku = s.query(ShopSku).get(sku_id)
        if not sku:
            return jsonify({'error': 'SKU不存在'}), 404
        sku.matched_quote_id = None
        sku.match_method = None
        sku.match_confidence = None
        s.commit()
        return jsonify({'ok': True})
    except Exception as e:
        s.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        s.close()


# ── 以下4个 /api/match/* 端点是实验性的自动匹配接口(CLIP图片+文字相似度)，
# 当前前端"匹配"页已改为人工直选供应商报价(/api/sku/<id>/link-quote)，不再调用
# 这几个端点。保留是为了以后想恢复自动候选推荐时可以直接用，详见 README「已知限制」。
@app.route('/api/match/run', methods=['POST'])
def match_run():
    """[实验性/未接入主界面] 一键执行匹配：报价→产品(必要时新建)，店铺SKU→产品"""
    s = get_session()
    try:
        workflow = MatchWorkflow(s)
        result = workflow.run_full_match()
        return jsonify({'ok': True, **result})
    except Exception as e:
        s.rollback()
        return jsonify({'ok': False, 'error': str(e)}), 500
    finally:
        s.close()


@app.route('/api/match/pending')
def match_pending():
    """待人工审核的匹配候选（中等置信度 0.5~0.9）"""
    s = get_session()
    try:
        records = s.query(MatchRecord).filter(
            MatchRecord.status == 'pending'
        ).order_by(MatchRecord.confidence.desc()).all()

        data = []
        for r in records:
            product = s.query(Product).get(r.product_id)
            source_name = ''
            extra = {}
            if r.source_type == 'supplier_quote':
                quote = s.query(SupplierQuote).get(r.source_id)
                if quote:
                    source_name = quote.product_name
                    extra = {
                        'unit_price': quote.unit_price,
                        'supplier_name': quote.supplier.name if quote.supplier else '',
                    }
            elif r.source_type == 'shop_sku':
                sku = s.query(ShopSku).get(r.source_id)
                if sku:
                    source_name = sku.taobao_title

            data.append({
                'id': r.id,
                'source_type': r.source_type,
                'source_id': r.source_id,
                'source_name': source_name[:50],
                'target_product_id': r.product_id,
                'target_product_name': product.name[:50] if product else '',
                'confidence': round(r.confidence, 2) if r.confidence else 0,
                'method': r.match_method,
                **extra,
            })
        return jsonify({'data': data, 'total': len(data)})
    finally:
        s.close()


@app.route('/api/match/confirm', methods=['POST'])
def match_confirm():
    """人工确认一条待审核匹配候选"""
    s = get_session()
    try:
        data = request.get_json() or {}
        source_type = data.get('source_type')
        source_id = data.get('source_id')
        product_id = data.get('product_id')
        if not (source_type and source_id and product_id):
            return jsonify({'error': '缺少必要参数'}), 400

        workflow = MatchWorkflow(s)
        workflow.confirm_match(source_type, int(source_id), int(product_id))
        return jsonify({'ok': True})
    except Exception as e:
        s.rollback()
        return jsonify({'ok': False, 'error': str(e)}), 500
    finally:
        s.close()


@app.route('/api/match/reject', methods=['POST'])
def match_reject():
    """人工拒绝一条待审核匹配候选（报价会新建产品，SKU会标记为孤立）"""
    s = get_session()
    try:
        data = request.get_json() or {}
        source_type = data.get('source_type')
        source_id = data.get('source_id')
        if not (source_type and source_id):
            return jsonify({'error': '缺少必要参数'}), 400

        workflow = MatchWorkflow(s)
        workflow.reject_match(source_type, int(source_id))
        return jsonify({'ok': True})
    except Exception as e:
        s.rollback()
        return jsonify({'ok': False, 'error': str(e)}), 500
    finally:
        s.close()


# ═══════════════════════════════════════════════════════════════
#  报价管理
# ═══════════════════════════════════════════════════════════════

@app.route('/api/quotes')
def quotes():
    s = get_session()
    try:
        page = int(request.args.get('page', 1))
        per_page = int(request.args.get('per_page', 20))
        cat = request.args.get('category')
        supplier = request.args.get('supplier')
        q = s.query(SupplierQuote)
        if supplier:
            q = q.filter(SupplierQuote.supplier.has(Supplier.name == supplier))
        if cat:
            all_quotes = q.all()
            filtered = [r for r in all_quotes if (r.category or classify_product(r.product_name)) == cat]
            ids = [r.id for r in filtered]
            q = q.filter(SupplierQuote.id.in_(ids)) if ids else q.filter(SupplierQuote.id == -1)
        total = q.count()
        rows = q.order_by(SupplierQuote.id).offset((page-1)*per_page).limit(per_page).all()
        return jsonify({
            'total': total, 'page': page, 'per_page': per_page,
            'data': [{
                'id': r.id, 'product_name': r.product_name,
                'product_code': r.product_code,
                'spec': r.spec, 'dimensions': r.dimensions,
                'is_mm_dimensions': r.is_mm_dimensions,
                'packing_dimensions': r.packing_dimensions,
                'material': r.material, 'color': r.color,
                'style': r.style, 'wattage': r.wattage,
                'voltage': r.voltage, 'weight': r.weight,
                'unit_price': r.unit_price,
                'includes_light_source': r.includes_light_source,
                'light_source_cost': r.light_source_cost,
                'min_qty': r.min_qty,
                'stock_available': r.stock_available,
                'lead_time_days': r.lead_time_days,
                'category': r.category or classify_product(r.product_name),
                'product_id': r.product_id,
                'supplier_name': r.supplier.name if r.supplier else '',
                'images': _get_quote_images(s, r.id),
            } for r in rows]
        })
    finally:
        s.close()


def _get_quote_images(session, quote_id):
    imgs = session.query(SupplierProductImage).filter(
        SupplierProductImage.quote_id == quote_id
    ).order_by(SupplierProductImage.sort_order).all()
    return [{'path': i.image_path, 'type': i.image_type} for i in imgs]


# 报价可编辑字段白名单 {字段: 类型}
_QUOTE_EDITABLE = {
    'product_name': 'str', 'product_code': 'str', 'spec': 'str', 'dimensions': 'str',
    'material': 'str', 'color': 'str', 'style': 'str', 'wattage': 'str',
    'voltage': 'str', 'weight': 'str', 'category': 'str', 'notes': 'str',
    'packing_dimensions': 'str',
    'unit_price': 'float', 'min_qty': 'int',
}


@app.route('/api/quotes/<int:quote_id>', methods=['POST'])
def update_quote(quote_id):
    """修改单条报价的文案/价格/规格等字段（前端"解锁→编辑→锁定"的保存动作）"""
    s = get_session()
    try:
        quote = s.query(SupplierQuote).get(quote_id)
        if not quote:
            return jsonify({'error': '报价不存在'}), 404
        data = request.get_json() or {}
        # 先校验产品名不为空(若本次要改它)
        if 'product_name' in data and not str(data.get('product_name') or '').strip():
            return jsonify({'error': '产品名称不能为空'}), 400
        for field, kind in _QUOTE_EDITABLE.items():
            if field not in data:
                continue
            val = data[field]
            if kind == 'str':
                setattr(quote, field, str(val).strip() if val not in (None, '') else None)
            elif kind == 'float':
                setattr(quote, field, float(val) if val not in (None, '') else 0.0)
            elif kind == 'int':
                setattr(quote, field, int(val) if val not in (None, '') else 1)
        s.commit()
        return jsonify({'ok': True})
    except (ValueError, TypeError) as e:
        s.rollback()
        return jsonify({'error': f'数据格式错误: {e}'}), 400
    except Exception as e:
        s.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        s.close()


@app.route('/api/quotes/<int:quote_id>/image', methods=['POST'])
def update_quote_image(quote_id):
    """替换/新增某条报价的主图（上传新图片文件）"""
    import time
    s = get_session()
    try:
        quote = s.query(SupplierQuote).get(quote_id)
        if not quote:
            return jsonify({'error': '报价不存在'}), 404
        f = request.files.get('file')
        if not f or not f.filename:
            return jsonify({'error': '请上传图片文件'}), 400
        supplier = s.query(Supplier).get(quote.supplier_id)
        code = (supplier.short_code if supplier else 'EDIT') or 'EDIT'
        img_dir = Path('data/images') / code
        img_dir.mkdir(parents=True, exist_ok=True)
        suffix = Path(f.filename).suffix.lower() or '.png'
        fname = f"q{quote_id}_{int(time.time())}{suffix}"
        f.save(str(img_dir / fname))
        rel = f"data/images/{code}/{fname}"
        existing = s.query(SupplierProductImage).filter_by(
            quote_id=quote_id, image_type='main'
        ).first()
        if existing:
            existing.image_path = rel
        else:
            s.add(SupplierProductImage(
                quote_id=quote_id, image_path=rel, image_type='main', sort_order=0
            ))
        s.commit()
        return jsonify({'ok': True, 'path': rel})
    except Exception as e:
        s.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        s.close()


@app.route('/api/quotes/<int:quote_id>/light-source', methods=['POST'])
def update_quote_light_source(quote_id):
    """补填/修改某条报价的光源成本信息"""
    s = get_session()
    try:
        quote = s.query(SupplierQuote).get(quote_id)
        if not quote:
            return jsonify({'error': '报价不存在'}), 404
        data = request.get_json()
        if not data:
            return jsonify({'error': '请求体不能为空'}), 400
        quote.includes_light_source = bool(data.get('includes_light_source', True))
        cost = data.get('light_source_cost')
        quote.light_source_cost = float(cost) if cost not in (None, '') else None
        s.commit()
        return jsonify({'ok': True})
    except Exception as e:
        s.rollback()
        return jsonify({'error': str(e)}), 400
    finally:
        s.close()


# ═══════════════════════════════════════════════════════════════
#  供应商管理
# ═══════════════════════════════════════════════════════════════

@app.route('/api/suppliers')
def suppliers():
    s = get_session()
    try:
        rows = s.query(Supplier).all()
        return jsonify({'data': [{
            'id': r.id, 'name': r.name, 'short_code': r.short_code,
            'quote_count': s.query(SupplierQuote).filter(SupplierQuote.supplier_id == r.id).count(),
            'created_at': r.created_at.isoformat() if r.created_at else None
        } for r in rows]})
    finally:
        s.close()


# ═══════════════════════════════════════════════════════════════
#  订单管理
# ═══════════════════════════════════════════════════════════════

@app.route('/api/orders')
def orders():
    s = get_session()
    try:
        days = int(request.args.get('days', 30))
        page = int(request.args.get('page', 1))
        per_page = int(request.args.get('per_page', 20))
        store_id = request.args.get('store_id')
        today = date.today()
        start = today - timedelta(days=days)

        q = s.query(Order).filter(
            Order.is_brush_order == False,
            Order.order_date >= start, Order.order_date <= today
        )
        if store_id:
            q = q.filter(Order.store_id == int(store_id))
        total = q.count()
        rows = q.order_by(Order.order_date.desc()).offset((page-1)*per_page).limit(per_page).all()
        return jsonify({
            'total': total, 'page': page, 'per_page': per_page,
            'data': [{
                'id': r.id, 'order_no': r.order_no,
                'product_name': r.product_name or r.sku.taobao_title[:40] if r.sku else '',
                'quantity': r.quantity, 'unit_price': r.unit_price,
                'buyer_paid': r.buyer_paid,
                'platform_fee': r.platform_fee, 'shipping_cost': r.shipping_cost,
                'order_date': r.order_date.strftime('%Y-%m-%d %H:%M') if r.order_date else '',
            } for r in rows]
        })
    finally:
        s.close()


# ═══════════════════════════════════════════════════════════════
#  图片服务
# ═══════════════════════════════════════════════════════════════

_ALLOWED_IMAGE_ROOT = (PROJECT / 'data').resolve()


def _ensure_thumbnail(thumb_path: Path, max_size: int = 240) -> None:
    """按需生成缩略图并缓存到磁盘。

    前端把原图路径里的 'data/images/' 替换成 'data/thumbnails/' 来请求缩略图
    （见 dashboard.js 的 thumb()）。这里做反向映射找到原图，等比缩放后写到
    thumb_path，下次请求直接命中磁盘。原图不存在或图片损坏则跳过（上层回落404）。
    """
    sep = os.sep
    src = Path(str(thumb_path).replace(f'{sep}thumbnails{sep}', f'{sep}images{sep}'))
    # 前端会把 .jpeg 统一写成 .jpg，反向映射时若找不到要回退尝试 .jpeg
    if not src.is_file() and src.suffix.lower() == '.jpg':
        alt = src.with_suffix('.jpeg')
        if alt.is_file():
            src = alt
    if not src.is_file():
        return
    try:
        from PIL import Image  # 延迟导入，避免影响启动及与 faiss/torch 的导入顺序
        thumb_path.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(src) as im:
            im.thumbnail((max_size, max_size))
            if thumb_path.suffix.lower() in ('.jpg', '.jpeg') and im.mode in ('RGBA', 'P'):
                im = im.convert('RGB')
            im.save(thumb_path)
    except (OSError, ValueError):
        # 损坏图片 / 不支持的格式：放弃生成
        pass


@app.route('/api/images/<path:img_path>')
def serve_image(img_path):
    target = (PROJECT / img_path).resolve()
    if not str(target).startswith(str(_ALLOWED_IMAGE_ROOT) + os.sep) and target != _ALLOWED_IMAGE_ROOT:
        return jsonify({'error': '非法路径'}), 403
    # 缩略图按需生成：首次请求时从对应原图实时生成并缓存
    if not target.is_file() and 'thumbnails' in target.parts:
        _ensure_thumbnail(target)
    if not target.is_file():
        return jsonify({'error': '图片不存在'}), 404
    return send_file(target, conditional=True)


# ═══════════════════════════════════════════════════════════════
#  上传供应商 Excel
# ═══════════════════════════════════════════════════════════════

def _auto_create_products(session, supplier_id):
    """从供应商报价自动创建统一产品，按系列名分组"""
    import re
    quotes = session.query(SupplierQuote).filter(
        SupplierQuote.supplier_id == supplier_id
    ).all()

    # 按系列前缀分组（去掉规格后缀）
    groups = {}
    for q in quotes:
        # 提取系列名: JM7001-300圆真蚕丝壁灯 → JM7001, BD-001-北欧吊灯 → BD-001
        m = re.match(r'([A-Z]+[\-]?\d+)', q.product_name)
        if m:
            prefix = m.group(1)
            if prefix not in groups:
                groups[prefix] = []
            groups[prefix].append(q)

    count = 0
    for prefix, qs in groups.items():
        # 用第一个报价的名称作为产品名
        first = qs[0]
        cat = first.category or classify_product(first.product_name)

        # 取第一条报价的第一张图片作为产品主图
        first_img = session.query(SupplierProductImage).filter(
            SupplierProductImage.quote_id == first.id
        ).order_by(SupplierProductImage.sort_order).first()

        product = Product(
            name=first.product_name,
            category=cat,
            status='active',
        )
        session.add(product)
        session.flush()

        # 关联图片
        if first_img:
            session.add(ProductImage(
                product_id=product.id,
                image_path=first_img.image_path,
                is_main=True,
            ))

        # 关联所有报价到产品
        for q in qs:
            q.product_id = product.id

        count += 1

    return count


@app.route('/api/upload/supplier/preview', methods=['POST'])
def preview_supplier():
    """解析报价表但【不入库】：返回识别到的列、自动猜的映射、样本数据，

    供前端让用户确认/纠正"哪一列是产品名、哪一列是价格"。不同供应商表格
    格式各异，自动识别不一定对，所以入库前先给用户看一眼、能手动改。
    """
    from src.ingest.supplier_parser import _read_file, SUPPLIER_COLUMN_PATTERNS
    from src.ingest.column_mapper import ColumnMapper
    import tempfile

    f = request.files.get('file')
    if not f:
        return jsonify({'ok': False, 'error': '请上传文件'}), 400
    suffix = Path(f.filename).suffix.lower() or '.xlsx'
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    f.save(tmp.name)
    tmp.close()
    try:
        raw_df = _read_file(tmp.name)
        raw_df.columns = [str(c) for c in raw_df.columns]
        all_cols = list(raw_df.columns)
        auto = ColumnMapper(patterns=SUPPLIER_COLUMN_PATTERNS).auto_map(raw_df)  # {原始列: 标准字段}
        # 反转给前端: {标准字段: 原始列}，同一字段取第一个命中的列
        std_to_orig = {}
        for orig, std in auto.items():
            std_to_orig.setdefault(std, str(orig))
        sample = raw_df.head(3).astype(str).to_dict('records')
        missing = [r for r in ('product_name', 'unit_price') if r not in auto.values()]
        return jsonify({
            'ok': True,
            'columns': all_cols,
            'mapping': std_to_orig,
            'sample': sample,
            'missing_required': missing,
            'standard_fields': {
                'product_name': '产品名称/型号', 'unit_price': '价格/单价',
                'product_code': '货号', 'spec': '规格', 'dimensions': '尺寸',
                'material': '材质', 'color': '颜色', 'image': '图片',
            },
        })
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 400
    finally:
        os.unlink(tmp.name)


@app.route('/api/upload/supplier', methods=['POST'])
def upload_supplier():
    from src.ingest.supplier_parser import parse_supplier_quotes, parse_all_sheets
    import tempfile
    import shutil
    import json

    f = request.files.get('file')
    if not f:
        return jsonify({'error': '请上传文件'}), 400

    # 用文件真实后缀,不要写死 .xlsx —— 否则 CSV/xls/pdf 会被当成 xlsx 解析而报错
    # (须与 /preview 接口保持一致)
    suffix = Path(f.filename).suffix.lower() or '.xlsx'
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    f.save(tmp.name)
    tmp.close()

    name = request.form.get('name', '新供应商')
    code = request.form.get('code', 'NEW')
    light_source_cost_param = request.form.get('light_source_cost')
    light_source_cost = float(light_source_cost_param) if light_source_cost_param else None
    # 人工纠正的列映射（前端确认后以 JSON 传入：{标准字段: 原始列名}）
    override_param = request.form.get('column_override')
    column_override = None
    if override_param:
        try:
            column_override = json.loads(override_param)
        except (ValueError, TypeError):
            column_override = None

    s = get_session()
    try:
        supplier = find_or_create_supplier(s, name, code)

        # 按供应商分子目录存放图片，避免不同供应商图片重名互相覆盖
        img_dir = Path('data/images') / supplier.short_code
        img_dir.mkdir(parents=True, exist_ok=True)

        # 多工作表报价表(如华雅:吊灯/吸顶灯/壁灯/年份表分页签)→ 全部导入,
        # 灯型表(表名以"灯"结尾)按页签名自动定灯型;单表文件走原逻辑(含图片提取)。
        sheet_summary = None
        data_sheets = []
        if suffix in ('.xlsx', '.xls'):
            try:
                data_sheets = [
                    x for x in pd.ExcelFile(tmp.name).sheet_names
                    if 'WpsReserved' not in str(x) and str(x).strip()
                ]
            except Exception:
                data_sheets = []
        if len(data_sheets) > 1:
            df, sheet_summary = parse_all_sheets(
                tmp.name, supplier_name=name, column_override=column_override
            )
            mapping = {}
        else:
            df, mapping = parse_supplier_quotes(
                tmp.name, supplier_name=name, column_override=column_override
            )

        # 守卫:认不出"产品名称/价格"列、或这两列解析出来全是空 → 直接拒绝，
        # 不要静默导入一堆空记录(用户踩过的真实坑:华雅报价表161条全空)。
        # 同时回报检测到的真实表头,方便定位是列名不识别还是表头不在第一行。
        def _col_has_text(frame, col):
            if col not in frame.columns:
                return False
            ser = frame[col].astype(str).str.strip().replace("nan", "")
            return (ser.str.len() > 0).any()

        problems = []
        if not _col_has_text(df, "product_name"):
            problems.append("产品名称/型号")
        price_ok = (
            "unit_price" in df.columns
            and pd.to_numeric(df["unit_price"], errors="coerce").fillna(0).gt(0).any()
        )
        if not price_ok:
            problems.append("价格/单价")

        if problems:
            s.rollback()
            try:
                raw_cols = [str(c) for c in pd.read_excel(tmp.name, nrows=0).columns]
            except Exception:
                raw_cols = []
            return jsonify({
                "ok": False,
                "error": (
                    f"无法识别【{('、'.join(problems))}】列，已停止导入（避免生成空记录）。"
                    f"系统读到的第一行表头为：{raw_cols or '（未能读到表头）'}。"
                    "请确认：① 报价表第一行就是列标题（不要有标题/合并行占着第一行）；"
                    "② 含有『产品名称/型号』和『价格/单价/报价』列。"
                ),
                "detected_columns": raw_cols,
                "recognized_mapping": mapping,
            }), 400

        # 把解析出来的临时图片路径搬到永久存储目录，再统一交给共享入库函数处理
        img_count = 0
        new_image_paths = []
        for _, row in df.iterrows():
            paths = row.get('image_paths', [])
            copied = []
            if isinstance(paths, list):
                for img_path in paths:
                    if img_path and os.path.exists(img_path):
                        src = Path(img_path)
                        dst = img_dir / src.name
                        if not dst.exists():
                            shutil.copy2(src, dst)
                        copied.append(f"data/images/{supplier.short_code}/{src.name}")
                        img_count += 1
            new_image_paths.append(copied)
        df['image_paths'] = new_image_paths

        quote_count, _, missing_light_cost, skipped_rows = save_supplier_quotes(
            s, supplier, df, light_source_cost=light_source_cost
        )

        # 🔗 自动创建统一产品（按系列名分组）
        product_count = _auto_create_products(s, supplier.id)
        s.commit()

        return jsonify({
            'ok': True, 'supplier': name, 'quotes': quote_count, 'images': img_count,
            'products': product_count, 'missing_light_cost': missing_light_cost,
            'sheets': sheet_summary,
            # 价格洗不出数字(如"电议"/空)的行不入库,前端要明确提示用户补录
            'skipped_rows': skipped_rows,
        })
    except Exception as e:
        s.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        os.unlink(tmp.name)
        s.close()


# ═══════════════════════════════════════════════════════════════
#  静态文件
# ═══════════════════════════════════════════════════════════════

@app.route('/')
def index():
    return send_from_directory(app.static_folder, 'dashboard.html')

@app.route('/<path:path>')
def static_files(path):
    return send_from_directory(app.static_folder, path)


@app.route('/api/upload/store-products', methods=['POST'])
def upload_store_products():
    """导入店铺产品（淘宝/千牛后台导出CSV或Excel）"""
    import tempfile
    f = request.files.get('file')
    if not f:
        return jsonify({'error': '请上传文件'}), 400

    suffix = Path(f.filename).suffix.lower() or '.csv'
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    f.save(tmp.name)
    tmp.close()

    store_id = request.form.get('store_id')
    if not store_id:
        os.unlink(tmp.name)
        return jsonify({'ok': False, 'error': '请先选择店铺：店铺产品必须归属到具体店铺，否则会污染多店统计'}), 400

    s = get_session()
    norm_path = None
    try:
        # parse_shop_products 只按UTF-8读CSV，先统一转码（Excel不需要）
        parse_path = _normalize_csv_encoding(tmp.name) if suffix == '.csv' else tmp.name
        norm_path = parse_path if parse_path != tmp.name else None

        count = import_shop_products(
            s, parse_path, store_id=int(store_id) if store_id else None
        )
        return jsonify({'ok': True, 'count': count})
    except Exception as e:
        s.rollback()
        return jsonify({'ok': False, 'error': str(e)}), 500
    finally:
        s.close()
        os.unlink(tmp.name)
        if norm_path:
            os.unlink(norm_path)


# 列名别名 → 标准字段。必须与 taobao_parser 的 TAOBAO_COLUMN_PATTERNS 覆盖一致，
# 否则千牛/淘宝导出的常见列名(如"买家实付""SKU")映射不上，会导致 buyer_paid=0、
# sku_info 丢失，最终营收为 0、利润核算失真。
_QIANNIU_ORDER_COLUMN_MAP = {
    '商品名称': 'product_title', '商品标题': 'product_title',
    '宝贝标题': 'product_title', '宝贝名称': 'product_title', 'title': 'product_title',
    'SKU': 'sku_info', 'sku': 'sku_info', '规格': 'sku_info',
    '宝贝属性': 'sku_info', '销售属性': 'sku_info', '产品规格': 'sku_info',
    '数量': 'quantity', '购买数量': 'quantity', '件数': 'quantity', 'qty': 'quantity',
    '实付款': 'buyer_paid', '买家实付': 'buyer_paid', '实付金额': 'buyer_paid',
    '买家支付': 'buyer_paid', '实收': 'buyer_paid', '成交价': 'buyer_paid',
    '价格': 'buyer_paid', 'price': 'buyer_paid',
    '平台扣点': 'platform_fee', '佣金': 'platform_fee',
    '技术服务费': 'platform_fee', '平台服务费': 'platform_fee',
    '运费': 'shipping_cost', '快递费': 'shipping_cost', '物流费': 'shipping_cost',
    '订单编号': 'order_no', '订单号': 'order_no', '编号': 'order_no', 'order_id': 'order_no',
    '下单时间': 'order_date', '订单时间': 'order_date', '成交时间': 'order_date',
    '交易时间': 'order_date', '创建时间': 'order_date', 'date': 'order_date',
}


@app.route('/api/upload/store-orders', methods=['POST'])
def upload_store_orders():
    """导入店铺订单（千牛/淘宝后台导出CSV），复用淘宝订单标准入库逻辑"""
    import tempfile
    f = request.files.get('file')
    if not f:
        return jsonify({'error': '请上传CSV文件'}), 400

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.csv')
    f.save(tmp.name)
    tmp.close()

    s = get_session()
    try:
        store_id = request.form.get('store_id')
        if not store_id:
            return jsonify({'ok': False, 'error': '请先选择店铺：订单必须归属到具体店铺，否则会污染多店统计'}), 400
        df = _read_csv_with_fallback(tmp.name)
        df = df.rename(columns={
            k: v for k, v in _QIANNIU_ORDER_COLUMN_MAP.items() if k in df.columns
        })
        if 'order_date' in df.columns:
            df['order_date'] = pd.to_datetime(df['order_date'], errors='coerce')

        order_count, sku_count = save_taobao_orders(
            s, df, store_id=int(store_id) if store_id else None
        )
        return jsonify({'ok': True, 'count': order_count, 'new_skus': sku_count})
    except Exception as e:
        s.rollback()
        return jsonify({'ok': False, 'error': str(e)}), 500
    finally:
        s.close()
        os.unlink(tmp.name)


@app.route('/api/upload/store-returns', methods=['POST'])
def upload_store_returns():
    """导入千牛退货订单CSV"""
    import tempfile
    f = request.files.get('file')
    if not f:
        return jsonify({'error': '请上传CSV文件'}), 400

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.csv')
    f.save(tmp.name)
    tmp.close()

    s = get_session()
    try:
        store_id = request.form.get('store_id')
        if not store_id:
            return jsonify({'ok': False, 'error': '请先选择店铺：退货必须归属到具体店铺，否则会污染多店统计'}), 400
        df = _read_csv_with_fallback(tmp.name)

        # 列名映射
        col_map = {
            '订单编号': 'order_no', '订单号': 'order_no',
            '宝贝标题': 'product_name', '商品名称': 'product_name',
            '退款金额': 'return_amount', '退款金额（元）': 'return_amount',
            '退货日期': 'return_date', '退款时间': 'return_date', '退款完成时间': 'return_date',
            '退货类型': 'return_type', '售后类型': 'return_type',
            '退货原因': 'reason', '退款原因': 'reason',
            '退回运费': 'return_shipping_cost',
            '原单运费': 'original_shipping_sunk',
            '退货包装费': 'return_packaging_cost', '包装翻新费': 'return_packaging_cost',
            '平台扣点返还': 'platform_fee_returned', '扣点返还': 'platform_fee_returned',
        }
        for old, new in col_map.items():
            if old in df.columns:
                df.rename(columns={old: new}, inplace=True)

        count = 0
        for _, row in df.iterrows():
            order_no = str(row.get('order_no') or '')
            product_name = str(row.get('product_name') or '')
            return_amount = float(row.get('return_amount') or 0)
            return_type = str(row.get('return_type') or '退货退款')
            reason = str(row.get('reason') or '')
            return_shipping_cost = float(row.get('return_shipping_cost') or 0)
            original_shipping_sunk = float(row.get('original_shipping_sunk') or 0)
            return_packaging_cost = float(row.get('return_packaging_cost') or 0)
            platform_fee_returned = float(row.get('platform_fee_returned') or 0)

            # 解析日期
            return_date = datetime.now()
            ds = row.get('return_date')
            if ds and pd.notna(ds):
                try:
                    return_date = pd.to_datetime(ds).to_pydatetime()
                except (ValueError, TypeError):
                    pass

            if not order_no and not product_name:
                continue

            # 自动计算损失：退款金额 + 原单运费(沉没) + 退货寄回运费 + 退货包装费 - 平台扣点返还
            loss = (
                return_amount + original_shipping_sunk + return_shipping_cost
                + return_packaging_cost - platform_fee_returned
            )

            ret = Return(
                order_no=order_no or None,
                product_name=product_name or None,
                return_type=return_type,
                reason=reason or None,
                return_amount=return_amount,
                original_shipping_sunk=original_shipping_sunk,
                return_shipping_cost=return_shipping_cost,
                return_packaging_cost=return_packaging_cost,
                platform_fee_returned=platform_fee_returned,
                loss_amount=loss,
                return_date=return_date,
                store_id=int(store_id) if store_id else None,
            )
            s.add(ret)
            count += 1

        s.commit()
        return jsonify({'ok': True, 'count': count})
    except Exception as e:
        s.rollback()
        return jsonify({'ok': False, 'error': str(e)}), 500
    finally:
        s.close()
        os.unlink(tmp.name)


def _detect_lan_ip() -> Optional[str]:
    """探测本机在局域网里的IP（跨平台，不依赖 ifconfig/ipconfig 命令）。

    用 UDP "连接"一个公网地址只是为了让操作系统选出本机用于出站的网卡IP，
    不会真的发出任何数据包。探测失败（如完全离线）时返回 None，不影响启动。
    """
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('8.8.8.8', 80))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


if __name__ == '__main__':
    lan_ip = _detect_lan_ip()
    print('🚀 渥古灯饰 Dashboard')
    print('   本机访问: http://localhost:8899')
    if lan_ip:
        print(f'   同事在公司WiFi/内网下访问: http://{lan_ip}:8899')
    else:
        print('   未探测到局域网IP（可能未联网），仅本机可访问')
    app.run(host='0.0.0.0', port=8899, debug=False)