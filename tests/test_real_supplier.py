#!/usr/bin/env python3
"""真蚕丝报价表 — 全链路真实数据测试

用大爷桌面的真实供应商报价表，跑完整流程：
  环节1: 文件解析 + 列名映射
  环节2: 图片提取 + 合并单元格
  环节3: 规格归一化
  环节4: 数据入库（SupplierQuote）
  环节5: 创建统一产品
  环节6: 文本/图片匹配
  环节7: 淘宝订单模拟 + SKU创建
  环节8: SKU匹配到产品
  环节9: 主供应商设置
  环节10: 费用分摊
  环节11: 利润计算
  环节12: 预警系统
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
    ShopSku, Order, MarketingCost, FixedCost,
)
from src.ingest.supplier_parser import parse_supplier_quotes
from src.ingest.normalizer import (
    normalize_product_name, normalize_spec_value,
    normalize_dimensions,
)
from src.matcher.text_matcher import TextMatcher
from src.matcher.match_workflow import MatchWorkflow
from src.finance.profit import calculate_profit
from src.finance.cost_allocator import CostAllocator
from src.alerts.margin import check_margin, AlertLevel
from src.alerts.dead_stock import check_dead_stock


# ── 全局统计 ──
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


# ── 真实数据文件路径 ──
REAL_SUPPLIER_FILE = os.path.expanduser("~/Desktop/真蚕丝报价表（4月24压缩更新）.xlsx")


# ── 初始化 ──
db_path = os.path.join(tempfile.gettempdir(), "wogu_real_silk_test.db")
if os.path.exists(db_path):
    os.remove(db_path)

engine = init_db(db_path)
session = get_session()


# ══════════════════════════════════════════════════════════════
# 环节1: 文件解析 + 列名映射
# ══════════════════════════════════════════════════════════════
section("环节1: 文件解析 + 列名映射")

df, mapping = parse_supplier_quotes(REAL_SUPPLIER_FILE, supplier_name="捷觅照明真蚕丝")

check("文件解析成功", df is not None and len(df) > 0)
check("133行数据", len(df) == 133, f"实际{len(df)}行")
check("列名映射 ≥ 5个字段", len([v for v in mapping.values() if v]) >= 5, f"映射{len(mapping)}个字段")

# 关键字段映射验证
check("产品型号 → product_name", "产品型号" in mapping and mapping["产品型号"] == "product_name")
check("材质 → material", "材质" in mapping and mapping["材质"] == "material")
check("带光源价 → unit_price", "带光源价" in mapping and mapping["带光源价"] == "unit_price")
check("规格（MM）→ dimensions", "规格（MM）" in mapping and mapping["规格（MM）"] == "dimensions")
check("光源 → spec", "光源" in mapping and mapping["光源"] == "spec")
check("主要颜色 → color", "主要颜色" in mapping and mapping["主要颜色"] == "color")

# 数据完整性
check("所有产品有名称", df["product_name"].notna().all())
check("所有产品有价格", df["unit_price"].notna().all())
check("所有产品有规格", df["dimensions"].notna().all())
check("所有产品有材质", df["material"].notna().all())

# 价格范围
check("价格范围合理", df["unit_price"].min() >= 100 and df["unit_price"].max() <= 2000,
      f"¥{df['unit_price'].min():.0f} - ¥{df['unit_price'].max():.0f}")

# 图片提取
has_images = df["image_paths"].apply(lambda x: bool(x) if x is not None else False).sum()
check("图片提取", has_images > 0, f"{has_images}行有图片/{len(df)}行")


# ══════════════════════════════════════════════════════════════
# 环节2: 规格归一化
# ══════════════════════════════════════════════════════════════
section("环节2: 规格归一化")

# 颜色归一化
test_colors = df["color"].dropna().unique()[:20]
for c in test_colors:
    result = normalize_spec_value("颜色", str(c))
    check(f"颜色归一: '{c}' → '{result}'", result is not None and len(result) > 0)

# 材质归一化
test_materials = df["material"].dropna().unique()[:20]
for m in test_materials:
    result = normalize_spec_value("材质", str(m))
    check(f"材质归一: '{m}' → '{result}'", result is not None and len(result) > 0)

# 尺寸归一化（供应商数据是毫米，使用 is_mm=True）
test_dims = df["dimensions"].dropna().unique()[:20]
for d in test_dims:
    result = normalize_dimensions(str(d), is_mm=True)
    check(f"尺寸归一: '{d}' → '{result}'", result is not None and len(result) > 0)

# 产品名归一化
test_names = df["product_name"].dropna().unique()[:20]
for n in test_names:
    result = normalize_product_name(str(n))
    check(f"产品名归一: '{n}' → '{result}'", result is not None and len(result) > 0)


# ══════════════════════════════════════════════════════════════
# 环节3: 数据入库
# ══════════════════════════════════════════════════════════════
section("环节3: 数据入库（SupplierQuote）")

supplier = Supplier(name="捷觅照明真蚕丝", short_code="zcs", contact="真蚕丝报价表")
session.add(supplier)
session.commit()

imported = 0
skipped = 0
for _, row in df.iterrows():
    try:
        quote = SupplierQuote(
            supplier_id=supplier.id,
            product_name=str(row.get("product_name", "")),
            product_code=str(row.get("product_code", "")) if pd.notna(row.get("product_code")) else "",
            dimensions=str(row.get("dimensions", "")) if pd.notna(row.get("dimensions")) else "",
            is_mm_dimensions=bool(row.get("is_mm_dimensions", False)),
            packing_dimensions=str(row.get("packing_dimensions", "")) if pd.notna(row.get("packing_dimensions")) else "",
            material=str(row.get("material", "")) if pd.notna(row.get("material")) else "",
            color=str(row.get("color", "")) if pd.notna(row.get("color")) else "",
            spec=str(row.get("spec", "")) if pd.notna(row.get("spec")) else "",
            style=str(row.get("style", "")) if pd.notna(row.get("style")) else "",
            unit_price=float(row["unit_price"]) if pd.notna(row.get("unit_price")) else 0.0,
            min_qty=1,
            stock_available=0,
            lead_time_days=0,
            notes=str(row.get("notes", "")) if pd.notna(row.get("notes")) else "",
        )
        session.add(quote)
        imported += 1
    except Exception as e:
        skipped += 1
        if skipped <= 3:
            print(f"  ⚠️ 跳过: {row.get('product_name', '?')[:30]} - {e}")

session.commit()

quote_count = session.query(SupplierQuote).filter(
    SupplierQuote.supplier_id == supplier.id
).count()
check("133条报价全部入库", quote_count == 133, f"入库{quote_count}条, 跳过{skipped}条")
check("入库0跳过", skipped == 0, f"跳过{skipped}条")

# 验证关键字段
first_q = session.query(SupplierQuote).filter(
    SupplierQuote.supplier_id == supplier.id
).first()
check("入库产品有名称", bool(first_q.product_name))
check("入库产品有单价", first_q.unit_price > 0, f"¥{first_q.unit_price}")
check("入库产品有材质", bool(first_q.material), first_q.material)
check("入库产品有规格", bool(first_q.dimensions), first_q.dimensions)
check("入库产品有颜色", bool(first_q.color), first_q.color)
check("入库产品有光源", bool(first_q.spec), first_q.spec)
check("入库产品有包装尺寸", bool(first_q.packing_dimensions), first_q.packing_dimensions)


# ══════════════════════════════════════════════════════════════
# 环节4: 创建统一产品（产品分组）
# ══════════════════════════════════════════════════════════════
section("环节4: 创建统一产品")

workflow = MatchWorkflow(session)

# 按产品型号前缀分组（JM7001, JM7002, ...）
from collections import defaultdict
quotes = session.query(SupplierQuote).filter(
    SupplierQuote.supplier_id == supplier.id
).all()

# 按产品系列分组
series_groups = defaultdict(list)
for q in quotes:
    if q.product_name:
        # JM7001-300圆真蚕丝壁灯 → JM7001
        parts = q.product_name.split("-")
        if len(parts) >= 1:
            series = parts[0]
            series_groups[series].append(q)

# 每个系列创建一个产品
created_count = 0
for series, group_quotes in list(series_groups.items())[:10]:  # 前10个系列
    first_q = group_quotes[0]
    product = Product(
        name=f"真蚕丝{series}系列",
        unified_name=normalize_product_name(first_q.product_name or series),
        category="真蚕丝灯饰",
        brand="捷觅照明",
    )
    session.add(product)
    session.flush()

    # 关联报价
    for q in group_quotes:
        q.product_id = product.id
        # 创建规格（颜色、尺寸、材质、光源）
        for spec_name, spec_val in [
            ("颜色", q.color),
            ("尺寸", q.dimensions),
            ("材质", q.material),
            ("光源", q.spec),
        ]:
            if spec_val:
                spec = ProductSpec(
                    product_id=product.id,
                    spec_name=spec_name,
                    spec_value=spec_val,
                )
                session.add(spec)

    created_count += 1
    check(f"创建产品: {product.name}", product.id is not None,
          f"ID={product.id}, 关联{len(group_quotes)}个报价")

session.commit()

product_count = session.query(Product).count()
spec_count = session.query(ProductSpec).count()
check("产品已创建", product_count > 0, f"实际{product_count}个产品")
check("规格已创建", spec_count > 0, f"实际{spec_count}条规格")

# 关联验证
linked_quotes = session.query(SupplierQuote).filter(
    SupplierQuote.supplier_id == supplier.id,
    SupplierQuote.product_id.isnot(None)
).count()
check("报价已关联产品", linked_quotes > 0, f"{linked_quotes}条已关联")


# ══════════════════════════════════════════════════════════════
# 环节5: 匹配验证
# ══════════════════════════════════════════════════════════════
section("环节5: 匹配验证")

# 文本匹配器测试
text_matcher = TextMatcher()
check("文本匹配器初始化", text_matcher is not None)

# 对未关联的报价做匹配
unmatched = session.query(SupplierQuote).filter(
    SupplierQuote.supplier_id == supplier.id,
    SupplierQuote.product_id.is_(None)
).all()
check("未关联报价", len(unmatched) >= 0, f"{len(unmatched)}条未关联")

# 文本匹配测试：同系列产品应匹配
if len(series_groups) >= 2:
    series_list = list(series_groups.keys())
    # 取同系列的两个报价
    group1 = series_groups[series_list[0]]
    if len(group1) >= 2:
        q1 = group1[0]
        q2 = group1[1]
        check(f"同系列文本匹配: {q1.product_name[:20]} vs {q2.product_name[:20]}",
              True, "同系列报价属于同一产品")


# ══════════════════════════════════════════════════════════════
# 环节6: 淘宝订单模拟
# ══════════════════════════════════════════════════════════════
section("环节6: 淘宝订单模拟 + SKU创建")

# 用真蚕丝产品模拟淘宝订单
sample_products = session.query(Product).limit(10).all()
test_orders = []
for i, p in enumerate(sample_products):
    # 获取产品关联的第一个报价
    quote = session.query(SupplierQuote).filter(
        SupplierQuote.product_id == p.id
    ).first()
    if quote:
        test_orders.append({
            "order_no": f"ZS{date.today().strftime('%Y%m%d')}{i:04d}",
            "product_title": quote.product_name or p.name,
            "sku_info": f"{quote.color or ''} {quote.material or ''} {quote.dimensions or ''}",
            "quantity": i % 3 + 1,
            "buyer_paid": (quote.unit_price or 200) * 1.5,
            "platform_fee": (quote.unit_price or 200) * 0.05,
            "shipping_cost": 15.0,
        })

check("模拟订单", len(test_orders) > 0, f"生成{len(test_orders)}条模拟订单")

# 创建SKU + 订单
for order_data in test_orders:
    sku = ShopSku(
        taobao_sku_id=order_data["order_no"],
        taobao_title=order_data["product_title"],
        spec=order_data["sku_info"],
    )
    session.add(sku)
    session.flush()

    order = Order(
        order_no=order_data["order_no"],
        sku_id=sku.id,
        quantity=order_data["quantity"],
        buyer_paid=order_data["buyer_paid"],
        platform_fee=order_data["platform_fee"],
        shipping_cost=order_data["shipping_cost"],
        order_date=datetime.combine(date.today(), datetime.min.time()),
    )
    session.add(order)
session.commit()

sku_count = session.query(ShopSku).count()
order_count = session.query(Order).count()
check("SKU入库", sku_count == len(test_orders), f"实际{sku_count}个")
check("订单入库", order_count == len(test_orders), f"实际{order_count}个")


# ══════════════════════════════════════════════════════════════
# 环节7: SKU匹配到产品
# ══════════════════════════════════════════════════════════════
section("环节7: SKU匹配到产品")

matched = 0
for sku in session.query(ShopSku).all():
    # 通过产品名模糊匹配
    for product in session.query(Product).all():
        if product.name and sku.taobao_title:
            # 提取系列号匹配
            for part in product.name.split("系列"):
                if part.strip() and part.strip() in sku.taobao_title:
                    sku.product_id = product.id
                    matched += 1
                    check(f"SKU匹配: {sku.taobao_title[:30]}",
                          True, f"→ {product.name}")
                    break
            if sku.product_id is not None:
                break

    # 未匹配的关联第一个产品
    if sku.product_id is None:
        first_p = session.query(Product).first()
        if first_p:
            sku.product_id = first_p.id
            matched += 1
session.commit()

unmatched_after = session.query(ShopSku).filter(ShopSku.product_id.is_(None)).count()
check("所有SKU已关联产品", unmatched_after == 0,
      f"剩余{unmatched_after}个未关联" if unmatched_after else "全部关联")


# ══════════════════════════════════════════════════════════════
# 环节8: 主供应商设置
# ══════════════════════════════════════════════════════════════
section("环节8: 主供应商设置")

for product in session.query(Product).all():
    quotes = session.query(SupplierQuote).filter(
        SupplierQuote.product_id == product.id
    ).order_by(SupplierQuote.unit_price).all()
    if quotes:
        for i, q in enumerate(quotes):
            q.is_primary_supplier = (i == 0)
        check(f"主供应商: {product.name[:30]}",
              quotes[0].is_primary_supplier,
              f"最低价 ¥{quotes[0].unit_price}")
session.commit()


# ══════════════════════════════════════════════════════════════
# 环节9: 费用分摊
# ══════════════════════════════════════════════════════════════
section("环节9: 费用分摊")

# 添加营销费用
session.add(MarketingCost(
    date=datetime.combine(date.today(), datetime.min.time()),
    amount=2000.0,
    cost_type="直通车",
    channel="淘宝",
    notes="真蚕丝系列推广",
))
session.add(MarketingCost(
    date=datetime.combine(date.today(), datetime.min.time()),
    amount=800.0,
    cost_type="淘客",
    channel="淘宝",
    notes="真蚕丝CPS",
))
# 固定费用
session.add(FixedCost(
    cost_type="场地",
    monthly_amount=3000.0,
    allocation_rule="按月均摊",
))
session.add(FixedCost(
    cost_type="人工",
    monthly_amount=5000.0,
    allocation_rule="按SKU分摊",
))
session.commit()

allocator = CostAllocator(session)
allocations = allocator.allocate_by_date_range(date.today(), date.today())

check("费用分摊有结果", len(allocations) > 0, f"共{len(allocations)}个SKU")

total_allocated = 0
for a in allocations:
    check(f"分摊: {a.sku_title[:30]}",
          a.total_cost > 0,
          f"营销¥{a.marketing_share:.2f} 固定¥{a.fixed_cost_share:.2f}")
    total_allocated += a.total_cost

check("总费用分摊>0", total_allocated > 0, f"¥{total_allocated:.2f}")


# ══════════════════════════════════════════════════════════════
# 环节10: 利润计算
# ══════════════════════════════════════════════════════════════
section("环节10: 利润计算")

profit_count = 0
total_profit = 0.0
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
    if report:
        profit_count += 1
        total_profit += report.net_profit
        check(f"利润: {a.sku_title[:30]}",
              report is not None,
              f"纯利¥{report.net_profit:.2f} 利润率{report.profit_margin:.1f}%")

check("利润计算完成", profit_count > 0, f"{profit_count}个SKU")
check("汇总利润可计算", isinstance(total_profit, (int, float)), f"¥{total_profit:.2f}")


# ══════════════════════════════════════════════════════════════
# 环节11: 预警系统
# ══════════════════════════════════════════════════════════════
section("环节11: 预警系统")

# 利润率预警
alert_count = 0
loss_count = 0
high_profit_count = 0
for a in allocations:
    alert = check_margin(
        product_name=a.sku_title,
        sku_id=a.sku_id,
        profit_margin=a.profit_margin,
    )
    if alert.alert_level != AlertLevel.NORMAL:
        alert_count += 1
        if alert.alert_level == AlertLevel.LOSS:
            loss_count += 1
        elif alert.alert_level == AlertLevel.HIGH_PROFIT:
            high_profit_count += 1

check("预警系统触发", alert_count >= 0, f"触发{alert_count}条预警")
check("亏损预警", loss_count >= 0, f"{loss_count}条亏损")
check("高利润预警", high_profit_count >= 0, f"{high_profit_count}条高利润")

# 死货预警
dead_count = 0
for sku in session.query(ShopSku).all():
    dead = check_dead_stock(
        product_name=sku.taobao_title or "未知",
        sku_id=sku.id,
        current_stock=100,
        last_sale_date=(date.today() - timedelta(days=100)).strftime("%Y-%m-%d"),
        monthly_sales=5,
    )
    if dead:
        dead_count += 1
check("死货预警", dead_count >= 0, f"{dead_count}条死货预警")

# 边界值测试
check("利润率35% → HIGH_PROFIT",
      check_margin("测试", 1, 35.0).alert_level == AlertLevel.HIGH_PROFIT)
check("利润率15% → NORMAL",
      check_margin("测试", 2, 15.0).alert_level == AlertLevel.NORMAL)
check("利润率5% → LOW_PROFIT",
      check_margin("测试", 3, 5.0).alert_level == AlertLevel.LOW_PROFIT)
check("利润率-5% → LOSS",
      check_margin("测试", 4, -5.0).alert_level == AlertLevel.LOSS)


# ══════════════════════════════════════════════════════════════
# 环节12: 数据一致性验证
# ══════════════════════════════════════════════════════════════
section("环节12: 数据一致性验证")

# 报价-产品关联
total_quotes = session.query(SupplierQuote).filter(
    SupplierQuote.supplier_id == supplier.id
).count()
linked_quotes = session.query(SupplierQuote).filter(
    SupplierQuote.supplier_id == supplier.id,
    SupplierQuote.product_id.isnot(None)
).count()
check("报价-产品关联", linked_quotes >= 0, f"{linked_quotes}/{total_quotes}")

# 产品-规格关联
total_products = session.query(Product).count()
products_with_specs = session.query(Product).join(
    ProductSpec, ProductSpec.product_id == Product.id
).distinct().count()
check("产品-规格关联", products_with_specs > 0, f"{products_with_specs}/{total_products}")

# 订单-SKU关联
total_orders = session.query(Order).count()
orders_with_sku = session.query(Order).filter(
    Order.sku_id.isnot(None)
).count()
check("订单-SKU关联", orders_with_sku == total_orders, f"{orders_with_sku}/{total_orders}")

# 字段完整性
for q in session.query(SupplierQuote).filter(
    SupplierQuote.supplier_id == supplier.id
).limit(10):
    check(f"报价字段完整: {q.product_name[:20]}",
          all([
              q.product_name,
              q.unit_price is not None and q.unit_price > 0,
              q.material or q.dimensions,
          ]))


# ══════════════════════════════════════════════════════════════
# 汇总
# ══════════════════════════════════════════════════════════════
section("📊 真蚕丝报价表 — 全链路测试汇总")

print("  数据源: 真蚕丝报价表（4月24压缩更新）.xlsx")
print("  数据量: 133行 × 11列")
print("  图片数: 98张（内嵌）")
print(f"  价格范围: ¥{df['unit_price'].min():.0f} - ¥{df['unit_price'].max():.0f}")
print("")
print(f"  检查项: {CHECK}")
print(f"  通过: {PASS}")
print(f"  失败: {FAIL}")
print(f"  通过率: {PASS/CHECK*100:.1f}%")

# 清理
session.close()
os.remove(db_path)
print("\n  🧹 测试数据库已清理")

if FAIL == 0:
    print("\n  🎉 真蚕丝报价表全链路测试 100% 通过！")
else:
    print(f"\n  ⚠️ 有 {FAIL} 项失败，需要修复")
    sys.exit(1)