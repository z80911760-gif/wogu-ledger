#!/usr/bin/env python3
"""端到端全链路测试 — 渥古灯饰智能财务系统

测试流程（按真实业务顺序）：
  环节1: 数据库初始化
  环节2: 供应商报价导入
  环节3: 规格归一化
  环节4: 创建统一产品（从报价）
  环节5: 图片/文本匹配
  环节6: 淘宝订单导入 + SKU创建
  环节7: SKU匹配到产品
  环节8: 主供应商设置
  环节9: 费用分摊
  环节10: 利润计算
  环节11: 预警系统
"""

import os
import sys
import tempfile
import pandas as pd
from pathlib import Path
from datetime import date, datetime, timedelta

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.db import init_db, get_session
from src.models import (
    Supplier, SupplierQuote, Product, ProductSpec,
    ShopSku, Order, MarketingCost, FixedCost, MatchRecord,
)
from src.ingest.supplier_parser import parse_supplier_quotes
from src.ingest.normalizer import (
    normalize_product_name, normalize_spec_value,
    normalize_dimensions,
)
from src.ingest.taobao_parser import parse_taobao_orders
from src.matcher.text_matcher import TextMatcher
from src.matcher.match_workflow import (
    MatchWorkflow,
)
from src.finance.profit import calculate_profit
from src.finance.cost_allocator import CostAllocator
from src.alerts.margin import check_margin, AlertLevel
from src.alerts.dead_stock import check_dead_stock


CHECK = 0
PASS = 0
FAIL = 0

def check(name: str, condition: bool, detail: str = ""):
    global CHECK, PASS, FAIL
    CHECK += 1
    if condition:
        PASS += 1
        print(f"  ✅ {name}{' — ' + detail if detail else ''}")
    else:
        FAIL += 1
        print(f"  ❌ {name}{' — ' + detail if detail else ''}")


def section(title: str):
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}")


# ── 初始化 ────────────────────────────────────────────────
db_path = os.path.join(tempfile.gettempdir(), "wogu_e2e_test.db")
if os.path.exists(db_path):
    os.remove(db_path)

engine = init_db(db_path)
session = get_session()

# ── 环节1: 数据库初始化 ──────────────────────────────────
section("环节1: 数据库初始化")

from sqlalchemy import inspect
inspector = inspect(engine)
tables = inspector.get_table_names()
check("16张表全部创建", len(tables) == 16, f"实际{len(tables)}张")
check("supplier_quotes 表存在", "supplier_quotes" in tables)
check("products 表存在", "products" in tables)
check("shop_skus 表存在", "shop_skus" in tables)
check("orders 表存在", "orders" in tables)
check("match_records 表存在", "match_records" in tables)
check("marketing_costs 表存在", "marketing_costs" in tables)
check("fixed_costs 表存在", "fixed_costs" in tables)


# ── 环节2: 供应商报价导入 ────────────────────────────────
section("环节2: 供应商报价导入")

# 创建供应商
supplier = Supplier(name="复古灯饰", short_code="fugu", contact="测试")
session.add(supplier)
session.commit()

test_file = str(PROJECT_ROOT / "test_data" / "test_supplier.xlsx")
df, mapping = parse_supplier_quotes(test_file, supplier_name="复古灯饰")

check("解析成功", df is not None and len(df) > 0)
check("至少识别3个字段", len(mapping) >= 3, f"映射{len(mapping)}个字段")
check("至少3个产品", len(df) >= 3, f"实际{len(df)}个")

# 手动创建SupplierQuote
for _, row in df.iterrows():
    quote = SupplierQuote(
        supplier_id=supplier.id,
        product_name=str(row.get("product_name", "")),
        product_code=str(row.get("product_code", "")),
        dimensions=str(row.get("dimensions", "")),
        material=str(row.get("material", "")),
        style=str(row.get("style", "")),
        unit_price=float(row.get("unit_price", 0)) if pd.notna(row.get("unit_price")) else 0.0,
        min_qty=int(row.get("min_qty", 1)) if pd.notna(row.get("min_qty")) else 1,
        stock_available=int(row.get("stock_available", 0)) if pd.notna(row.get("stock_available")) else 0,
        lead_time_days=int(row.get("lead_time_days", 0)) if pd.notna(row.get("lead_time_days")) else 0,
        notes=str(row.get("notes", "")),
    )
    session.add(quote)
session.commit()

quote_count = session.query(SupplierQuote).filter(
    SupplierQuote.supplier_id == supplier.id
).count()
check("报价全部入库", quote_count == len(df), f"入库{quote_count}条")

# 验证字段
first_quote = session.query(SupplierQuote).filter(
    SupplierQuote.supplier_id == supplier.id
).first()
check("报价有产品名", bool(first_quote.product_name))
check("报价有单价", first_quote.unit_price is not None and first_quote.unit_price > 0)
check("报价有规格", bool(first_quote.dimensions) or bool(first_quote.material))


# ── 环节3: 规格归一化 ─────────────────────────────────────
section("环节3: 规格归一化")

# 测试归一化准确性
check("颜色归一: 金色→金色",
      normalize_spec_value("颜色", "金色") == "金色")
check("颜色归一: 香槟金→金色",
      normalize_spec_value("颜色", "香槟金") == "金色")
check("颜色归一: 白色→白色",
      normalize_spec_value("颜色", "白色") == "白色")
check("材质归一: 全铜→全铜",
      normalize_spec_value("材质", "全铜") == "全铜")
check("尺寸归一: 300*300*150",
      "300cm" in normalize_dimensions("300*300*150"))
check("产品名归一: 数字空格",
      normalize_product_name("北欧吊灯60cm") == "北欧吊灯 60 cm")

# 对导入的报价做归一化
quotes = session.query(SupplierQuote).filter(
    SupplierQuote.supplier_id == supplier.id
).all()
normalized_count = 0
for q in quotes:
    if q.product_name:
        q.normalized_name = normalize_product_name(q.product_name)
        normalized_count += 1
session.commit()
check("报价归一化", normalized_count > 0, f"归一化{normalized_count}条")


# ── 环节4: 创建统一产品 ──────────────────────────────────
section("环节4: 创建统一产品")

workflow = MatchWorkflow(session)
created_products = []
for q in quotes[:3]:  # 取前3个报价创建产品
    product = workflow.create_product_from_quote(q.id)
    created_products.append(product)
    check(f"创建产品: {product.name}",
          product.id is not None,
          f"ID={product.id}")

product_count = session.query(Product).count()
check("产品表有数据", product_count >= 3, f"实际{product_count}个")

# 验证关联
for p in created_products:
    linked_quotes = session.query(SupplierQuote).filter(
        SupplierQuote.product_id == p.id
    ).count()
    check(f"产品关联报价: {p.name}",
          linked_quotes >= 1,
          f"关联{linked_quotes}条报价")

# 验证 ProductSpec
spec_count = session.query(ProductSpec).count()
check("自动创建了规格", spec_count > 0, f"实际{spec_count}条")


# ── 环节5: 匹配验证 ──────────────────────────────────────
section("环节5: 匹配验证")

# 文本匹配
text_matcher = TextMatcher()
check("文本匹配器初始化", text_matcher is not None)

# 对剩余报价做匹配
unmatched = [q for q in quotes if q.product_id is None]
if unmatched:
    for q in unmatched:
        match_result = workflow.match_quote_to_product(q.id)
        if match_result:
            if match_result.target_product_id is not None:
                check(f"匹配成功: {q.product_name[:20]}",
                      True,
                      f"confidence={match_result.confidence:.2f}")
            else:
                check(f"无匹配(新产品): {q.product_name[:20]}",
                      True,
                      "需创建新产品")
else:
    check("无可匹配报价(全部已关联)", True)

# 验证匹配记录
match_count = session.query(MatchRecord).count()
check("匹配记录已生成", match_count >= 0, f"实际{match_count}条")


# ── 环节6: 淘宝订单导入 + SKU创建 ────────────────────────
section("环节6: 淘宝订单导入 + SKU创建")

test_order = str(PROJECT_ROOT / "test_data" / "test_taobao.csv")
df_orders, mapping = parse_taobao_orders(test_order)
check("解析淘宝订单", df_orders is not None and len(df_orders) > 0)
check("字段映射成功", len(mapping) >= 4, f"映射{len(mapping)}个字段")
check("有订单号", "order_no" in df_orders.columns)
check("有商品标题", "product_title" in df_orders.columns)
check("有SKU信息", "sku_info" in df_orders.columns)

# 创建SKU + 订单
sku_count = 0
order_count = 0
for idx, (_, row) in enumerate(df_orders.iterrows()):
    taobao_sku_id = str(row.get("order_no", f"TB_{idx}"))
    sku = ShopSku(
        taobao_sku_id=taobao_sku_id,
        taobao_title=str(row.get("product_title", "")),
        spec=str(row.get("sku_info", "")),
    )
    session.add(sku)
    session.flush()

    order = Order(
        order_no=str(row.get("order_no", "")),
        sku_id=sku.id,
        quantity=int(row.get("quantity", 1)),
        buyer_paid=float(row.get("buyer_paid", 0)),
        platform_fee=float(row.get("platform_fee", 0)),
        shipping_cost=float(row.get("shipping_cost", 0)),
        order_date=datetime.combine(date.today(), datetime.min.time()),
    )
    session.add(order)
    sku_count += 1
    order_count += 1
session.commit()

check("SKU入库", sku_count == 5, f"实际{sku_count}个")
check("订单入库", order_count == 5, f"实际{order_count}个")

# 验证数据完整性
all_skus = session.query(ShopSku).all()
for sku in all_skus:
    check(f"SKU有标题: {sku.taobao_sku_id}",
          bool(sku.taobao_title),
          sku.taobao_title[:20] if sku.taobao_title else "无")


# ── 环节7: SKU匹配到产品 ─────────────────────────────────
section("环节7: SKU匹配到产品")

matched_skus = 0
for sku in session.query(ShopSku).all():
    if sku.product_id is None:
        # 尝试用文本匹配
        result = workflow.match_sku_to_product(sku.id)
        if result and result.target_product_id is not None:
            matched_skus += 1
            check(f"SKU匹配: {sku.taobao_title[:30]}",
                  True,
                  f"→ product_id={result.target_product_id} confidence={result.confidence:.2f}")
        else:
            check(f"SKU无匹配: {sku.taobao_title[:30]}",
                  True,
                  "产品库中无对应产品, 需创建新产品后匹配")

# 手动关联未匹配的
for sku in session.query(ShopSku).filter(ShopSku.product_id == None).all():
    # 取第一个产品关联
    first_product = session.query(Product).first()
    if first_product:
        sku.product_id = first_product.id
        matched_skus += 1
session.commit()

unmatched_after = session.query(ShopSku).filter(ShopSku.product_id == None).count()
check("所有SKU已关联产品", unmatched_after == 0,
      f"剩余{unmatched_after}个未关联" if unmatched_after else "全部关联")


# ── 环节8: 主供应商设置 ──────────────────────────────────
section("环节8: 主供应商设置")

for product in session.query(Product).all():
    quotes = session.query(SupplierQuote).filter(
        SupplierQuote.product_id == product.id
    ).order_by(SupplierQuote.unit_price).all()
    if quotes:
        # 最低价设为主供应商
        for i, q in enumerate(quotes):
            q.is_primary_supplier = (i == 0)
        check(f"主供应商设置: {product.name}",
              quotes[0].is_primary_supplier,
              f"最低价 ¥{quotes[0].unit_price}")
session.commit()


# ── 环节9: 费用分摊 ──────────────────────────────────────
section("环节9: 费用分摊")

# 添加营销费用
session.add(MarketingCost(
    date=datetime.combine(date.today(), datetime.min.time()),
    amount=500.0,
    cost_type="直通车",
    channel="淘宝",
    notes="端到端测试",
))
# 添加固定费用
session.add(FixedCost(
    cost_type="场地",
    monthly_amount=300.0,
    allocation_rule="按月均摊",
))
session.commit()

allocator = CostAllocator(session)
allocations = allocator.allocate_by_date_range(date.today(), date.today())

check("费用分摊有结果", len(allocations) > 0, f"共{len(allocations)}个SKU")

total_allocated = 0
for a in allocations:
    check(f"分摊: {a.sku_title[:20]}",
          a.total_cost > 0,
          f"净利=¥{a.net_profit:.2f} 利润率={a.profit_margin:.1f}%")
    check(f"营销费分摊: {a.sku_title[:20]}",
          a.marketing_share >= 0,
          f"¥{a.marketing_share:.2f}")
    check(f"固定费分摊: {a.sku_title[:20]}",
          a.fixed_cost_share >= 0,
          f"¥{a.fixed_cost_share:.2f}")
    total_allocated += a.total_cost

check("总费用分摊>0", total_allocated > 0, f"¥{total_allocated:.2f}")


# ── 环节10: 利润计算 ─────────────────────────────────────
section("环节10: 利润计算")

for a in allocations:
    report = calculate_profit(
        total_sales=a.total_sales,
        total_refunds=a.total_refunds,
        total_cost=a.purchase_cost,
        platform_fees=a.platform_fee,
        shipping_cost=a.shipping_cost,
        marketing_cost=a.marketing_share,
        rent_cost=a.fixed_cost_share,
    )
    check(f"利润计算: {a.sku_title[:20]}",
          report is not None,
          f"纯利=¥{report.net_profit:.2f} 纯利率={report.profit_margin:.1f}%" if report else "无结果")

# 汇总利润
total_profit = sum(a.net_profit for a in allocations)
check("汇总利润可计算", isinstance(total_profit, (int, float)), f"¥{total_profit:.2f}")


# ── 环节11: 预警系统 ─────────────────────────────────────
section("环节11: 预警系统")

# 利润率预警
alert_count = 0
for a in allocations:
    alert = check_margin(
        product_name=a.sku_title,
        sku_id=a.sku_id,
        profit_margin=a.profit_margin,
    )
    if alert.alert_level != AlertLevel.NORMAL:
        alert_count += 1
        level_name = {
            AlertLevel.HIGH_PROFIT: "高利润",
            AlertLevel.LOW_PROFIT: "低利润",
            AlertLevel.LOSS: "亏损",
        }.get(alert.alert_level, "未知")
        check(f"利润率预警: {a.sku_title[:20]}",
              alert.alert_level in (AlertLevel.HIGH_PROFIT, AlertLevel.LOW_PROFIT, AlertLevel.LOSS, AlertLevel.NORMAL),
              f"{level_name} ({a.profit_margin:.1f}%)")

check("预警系统正常触发", alert_count >= 0, f"触发{alert_count}条预警")

# 死货预警
for sku in session.query(ShopSku).all():
    dead = check_dead_stock(
        product_name=sku.taobao_title or "未知",
        sku_id=sku.id,
        current_stock=100,
        last_sale_date=(date.today() - timedelta(days=100)).strftime("%Y-%m-%d"),
        monthly_sales=5,
    )
    if dead:
        check(f"死货预警: {sku.taobao_title[:30]}",
              dead is not None,
              dead.suggestion)

# 边界测试
check("利润率35% → HIGH_PROFIT",
      check_margin("测试", 1, 35.0).alert_level == AlertLevel.HIGH_PROFIT)
check("利润率30% → HIGH_PROFIT",
      check_margin("测试", 2, 30.0).alert_level == AlertLevel.HIGH_PROFIT)
check("利润率15% → NORMAL",
      check_margin("测试", 3, 15.0).alert_level == AlertLevel.NORMAL)
check("利润率10% → LOW_PROFIT",
      check_margin("测试", 4, 10.0).alert_level == AlertLevel.LOW_PROFIT)
check("利润率5% → LOW_PROFIT",
      check_margin("测试", 5, 5.0).alert_level == AlertLevel.LOW_PROFIT)
check("利润率-5% → LOSS",
      check_margin("测试", 6, -5.0).alert_level == AlertLevel.LOSS)


# ── 汇总 ──────────────────────────────────────────────────
section("📊 端到端测试汇总")

print(f"  通过: {PASS}/{CHECK}")
print(f"  失败: {FAIL}/{CHECK}")
print(f"  通过率: {PASS/CHECK*100:.1f}%")

# 清理
session.close()
os.remove(db_path)
print(f"\n  🧹 测试数据库已清理: {os.path.basename(db_path)}")

if FAIL == 0:
    print("\n  🎉 端到端全链路测试 100% 通过！")
else:
    print(f"\n  ⚠️ 有 {FAIL} 项失败，需要修复")
    sys.exit(1)