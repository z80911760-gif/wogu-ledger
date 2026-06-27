"""
全链路完整性验证测试
覆盖：导入→匹配→利润→预警→数据一致性
"""
import os
import sys
import pandas as pd
from pathlib import Path
from datetime import date, datetime
from sqlalchemy import inspect

# 添加项目路径
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.db import init_db, get_session
from src.models import (
    Supplier, SupplierQuote, SupplierProductImage,
    ProductSpec, ShopSku, Order, MarketingCost, FixedCost,
)
from src.ingest.supplier_parser import parse_supplier_quotes
from src.ingest.taobao_parser import parse_taobao_orders
from src.ingest.normalizer import (
    normalize_product_name, normalize_spec_value,
    normalize_dimensions,
)
from src.finance.profit import calculate_profit, calculate_per_product_profit
from src.finance.cost_allocator import CostAllocator
from src.alerts.margin import check_margin, batch_check, AlertLevel
from src.alerts.dead_stock import check_dead_stock
from src.matcher.text_matcher import TextMatcher
from src.matcher.match_workflow import MatchWorkflow

DB_PATH = "test_integration.db"
PASS = 0
FAIL = 0

def check(name, condition, detail=""):
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ✅ {name}")
    else:
        FAIL += 1
        print(f"  ❌ {name}  {detail}")

def section(title):
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}")

# ── 初始化 ────────────────────────────────────
if os.path.exists(DB_PATH):
    os.remove(DB_PATH)

engine = init_db(DB_PATH)
session = get_session()
inspector = inspect(engine)

# ============================================================
# 1. 数据库结构验证
# ============================================================
section("1. 数据库结构验证")

tables = inspector.get_table_names()
check("16张表全部创建", len(tables) == 16, f"实际{len(tables)}张: {tables}")

# 验证新表字段
product_cols = {c["name"] for c in inspector.get_columns("products")}
for col in ["id", "name", "unified_name", "category", "brand", "status", "created_at"]:
    check(f"products 表有字段 '{col}'", col in product_cols)

quote_cols = {c["name"] for c in inspector.get_columns("supplier_quotes")}
check("supplier_quotes 有 product_id", "product_id" in quote_cols)
check("supplier_quotes 有 is_primary_supplier", "is_primary_supplier" in quote_cols)

sku_cols = {c["name"] for c in inspector.get_columns("shop_skus")}
check("shop_skus 有 product_id", "product_id" in sku_cols)

# ============================================================
# 2. 供应商报价导入验证
# ============================================================
section("2. 供应商报价导入验证")

# 导入 test_supplier.xlsx
test_file = str(PROJECT_ROOT / "test_data" / "test_supplier.xlsx")
df, mapping = parse_supplier_quotes(test_file)
check("解析 test_supplier.xlsx 成功", len(df) > 0, f"行数={len(df)}")
check("识别到5个产品", len(df) == 5, f"实际{len(df)}")
check("至少识别3个字段", len(mapping) >= 3, f"实际{len(mapping)}")

# 写入数据库
supplier = Supplier(name="测试供应商", short_code="test_sup")
session.add(supplier)
session.flush()

imported = 0
for _, row in df.iterrows():
    q = SupplierQuote(
        supplier_id=supplier.id,
        product_name=str(row.get("product_name", "")),
        product_code=str(row.get("product_code", "")) if pd.notna(row.get("product_code", "")) else None,
        dimensions=str(row.get("dimensions", "")) if pd.notna(row.get("dimensions", "")) else "",
        material=str(row.get("material", "")) if pd.notna(row.get("material", "")) else "",
        style=str(row.get("style", "")) if pd.notna(row.get("style", "")) else "",
        unit_price=float(row.get("unit_price", 0)) if pd.notna(row.get("unit_price", 0)) else 0.0,
        min_qty=int(row.get("min_qty", 1)) if pd.notna(row.get("min_qty", 1)) else 1,
        stock_available=int(row.get("stock_available", 0)) if pd.notna(row.get("stock_available", 0)) else None,
        lead_time_days=int(row.get("lead_time_days", 0)) if pd.notna(row.get("lead_time_days", 0)) else None,
        notes=str(row.get("notes", "")) if pd.notna(row.get("notes", "")) else "",
    )
    session.add(q)
    imported += 1
session.commit()
check("5个报价全部入库", imported == 5)

# 查询验证
quote_count = session.query(SupplierQuote).count()
check("supplier_quotes 表有5条记录", quote_count == 5, f"实际{quote_count}")
check("所有报价 product_id 为 NULL", session.query(SupplierQuote).filter(SupplierQuote.product_id.isnot(None)).count() == 0)

# ============================================================
# 3. 规格归一化验证
# ============================================================
section("3. 规格归一化验证")

name_tests = [
    ("北欧吊灯 60cm", "北欧吊灯 60 cm"),
    ("复古 吊灯 金色", "复古 吊灯 金色"),
    ("  现代  吸顶灯  ", "现代 吸顶灯"),
]
for raw, expected in name_tests:
    result = normalize_product_name(raw)
    check(f"产品名归一化: '{raw}'", result == expected, f"got '{result}'")

spec_tests = [
    ("颜色", "金色", "金色"),
    ("颜色", "香槟金", "金色"),
    ("颜色", "钛金", "金色"),
    ("材质", "全铜", "全铜"),
    ("材质", "铁艺", "铁艺"),
]
for dim, val, expected in spec_tests:
    result = normalize_spec_value(dim, val)
    check(f"规格归一化: {dim}={val}", result == expected, f"got '{result}'")

dim_tests = [
    ("300*300*150", "300cm"),
    ("30cm", "30cm"),
    ("30*40*50cm", "30cm"),
]
for raw, expected in dim_tests:
    result = normalize_dimensions(raw)
    check(f"尺寸归一化: '{raw}'", expected in result, f"got '{result}'")

# ============================================================
# 4. 匹配工作流验证
# ============================================================
section("4. 匹配工作流验证")

workflow = MatchWorkflow(session)

# 创建产品
quotes = session.query(SupplierQuote).all()
result = workflow.create_product_from_quote(quotes[0].id)
check("create_product_from_quote 成功", result is not None)
check("创建了 Product", result is not None)

product = result if result else None
if product:
    session.refresh(quotes[0])  # 刷新过期对象
    check("Product 状态为 active", product.status == "active")
    check("Product 有统一名称", product.unified_name is not None)
    check("Product 自动关联了报价", quotes[0].product_id == product.id)

    # 检查 ProductSpec
    specs = session.query(ProductSpec).filter(ProductSpec.product_id == product.id).all()
    check("自动创建了 ProductSpec", len(specs) > 0, f"创建了{len(specs)}条规格")

# 文本匹配验证
matcher = TextMatcher()
score = matcher.similarity("北欧简约吊灯A", "北欧吊灯")
check("文本匹配器正常工作", score > 0.3, f"相似度={score:.2f}")

# ============================================================
# 5. 利润计算验证
# ============================================================
section("5. 利润计算验证")

# 场景1: 正常利润
r = calculate_profit(
    total_sales=10000, total_refunds=500,
    total_cost=4000, platform_fees=500,
    shipping_cost=300, marketing_cost=800,
    labor_cost=1000, rent_cost=500, other_fixed=200,
)
check("净销售额 = 10000 - 500", r.net_sales == 9500, f"实际{r.net_sales}")
check("纯利 = 9500 - 7300", r.net_profit == 2200, f"实际{r.net_profit}")
check("纯利率 = 2200/9500", abs(r.profit_margin - 23.16) < 0.1, f"实际{r.profit_margin:.2f}%")

# 场景2: 高利润 (≥30%)
r2 = calculate_profit(
    total_sales=1000, total_refunds=0,
    total_cost=300, platform_fees=50,
    shipping_cost=20, marketing_cost=0,
    labor_cost=0, rent_cost=0, other_fixed=0,
)
check("高利润场景纯利率≥30%", r2.profit_margin >= 30, f"实际{r2.profit_margin:.1f}%")

# 场景3: 亏损
r3 = calculate_profit(
    total_sales=100, total_refunds=0,
    total_cost=120, platform_fees=5,
    shipping_cost=15, marketing_cost=20,
    labor_cost=0, rent_cost=0, other_fixed=0,
)
check("亏损场景纯利<0", r3.net_profit < 0, f"实际{r3.net_profit:.2f}")
check("亏损场景纯利率<0", r3.profit_margin < 0, f"实际{r3.profit_margin:.1f}%")

# 场景4: 零销售额（边界）
r4 = calculate_profit(total_sales=0)
check("零销售额纯利率=0", r4.profit_margin == 0.0)

# 场景5: 100%退款
r5 = calculate_profit(total_sales=1000, total_refunds=1000, total_cost=500)
check("100%退款纯利= -500", r5.net_profit == -500, f"实际{r5.net_profit}")

# 单品利润
r6 = calculate_per_product_profit(
    "测试产品", sales_amount=500, cost_price=80,
    quantity=3, platform_rate=0.05, shipping_per_unit=10,
    marketing_ratio=0.08,
)
check("单品利润计算正确", r6.net_profit == 500 - 80*3 - 25 - 30 - 40, f"实际{r6.net_profit}")

# ============================================================
# 6. 预警系统验证
# ============================================================
section("6. 预警系统验证")

# 高利润
a1 = check_margin("产品A", 1, 35.0)
check("利润率35% → HIGH_PROFIT", a1.alert_level == AlertLevel.HIGH_PROFIT)
check("建议包含'加大推广'", "加大推广" in a1.suggestion)

# 正常
a2 = check_margin("产品B", 2, 15.0)
check("利润率15% → NORMAL", a2.alert_level == AlertLevel.NORMAL)

# 低利润
a3 = check_margin("产品C", 3, 5.0)
check("利润率5% → LOW_PROFIT", a3.alert_level == AlertLevel.LOW_PROFIT)

# 亏损
a4 = check_margin("产品D", 4, -10.0)
check("利润率-10% → LOSS", a4.alert_level == AlertLevel.LOSS)

# 边界: 刚好30%
a5 = check_margin("产品E", 5, 30.0)
check("利润率30% → HIGH_PROFIT", a5.alert_level == AlertLevel.HIGH_PROFIT)

# 边界: 刚好10%
a6 = check_margin("产品F", 6, 10.0)
check("利润率10% → LOW_PROFIT (≤10%算低)", a6.alert_level == AlertLevel.LOW_PROFIT)

# 批量检测
alerts = batch_check([
    ("高利润品", 1, 40.0),
    ("低利润品", 2, 5.0),
    ("亏损品", 3, -5.0),
    ("正常品", 4, 15.0),
])
check("批量检测返回4条", len(alerts) == 4)
check("排序: 亏损排第一", alerts[0].alert_level == AlertLevel.LOSS)

# 死货预警
d1 = check_dead_stock("积压品", 1, 100, "2026-03-01", 5)
check("90天无销售+库存100 → 死货预警", d1 is not None)
if d1:
    check("建议包含'天无销售'", "天无销售" in d1.suggestion)

d2 = check_dead_stock("健康品", 2, 5, "2026-06-18", 10)
check("2天前有销售 → 非死货", d2 is None)

d3 = check_dead_stock("积压品", 3, 100, "2026-06-10", 5)
check("库存100 > 月销5*3 → 积压预警", d3 is not None)

d4 = check_dead_stock("无库存", 4, 0, "2026-01-01", 0)
check("无库存 → 非死货", d4 is None)

# ============================================================
# 7. 数据一致性验证
# ============================================================
section("7. 数据一致性验证")

# Product 的 quotes 关系
if product:
    check("product.quotes 可访问", hasattr(product, 'quotes'))
    check("product.quotes 非空", len(product.quotes) > 0)

# 级联: 删除 SupplierQuote 后 SupplierProductImage 应该被清理
# (SQLAlchemy cascade 设置)
img_count_before = session.query(SupplierProductImage).count()
check("当前无图片(测试数据无图)", img_count_before == 0, f"实际{img_count_before}")

# is_primary_supplier 默认值
primary_count = session.query(SupplierQuote).filter(SupplierQuote.is_primary_supplier == True).count()
check("默认 is_primary_supplier = False", primary_count == 0, f"实际{primary_count}")

# 设置主供应商后验证
quotes[0].is_primary_supplier = True
session.commit()
check("设置主供应商后查询正确", session.query(SupplierQuote).filter(SupplierQuote.is_primary_supplier == True).count() == 1)

# 同一产品只有一个主供应商
quotes[1].product_id = quotes[0].product_id
quotes[0].is_primary_supplier = True
quotes[1].is_primary_supplier = False
session.commit()
primary_for_product = session.query(SupplierQuote).filter(
    SupplierQuote.product_id == quotes[0].product_id,
    SupplierQuote.is_primary_supplier == True,
).count()
check("同一产品只有一个主供应商", primary_for_product == 1, f"实际{primary_for_product}")

# ============================================================
# 8. 逐模块编译验证
# ============================================================
section("8. 逐模块编译验证")

import py_compile
modules = [
    "src/models.py", "src/db.py",
    "src/ingest/supplier_parser.py", "src/ingest/taobao_parser.py",
    "src/ingest/column_mapper.py", "src/ingest/image_handler.py",
    "src/ingest/normalizer.py", "src/ingest/shop_product.py",
    "src/matcher/text_matcher.py", "src/matcher/match_workflow.py",
    "src/finance/profit.py", "src/finance/cost_allocator.py",
    "src/alerts/margin.py", "src/alerts/dead_stock.py",
    "src/orchestrator/daily_job.py",
    "src/dashboard/pages/__init__.py",
    "src/dashboard/pages/home.py", "src/dashboard/pages/import_page.py",
    "src/dashboard/pages/products.py", "src/dashboard/pages/matching.py",
    "src/dashboard/pages/shop_sku.py", "src/dashboard/pages/price_comparison.py",
    "src/dashboard/pages/profit.py", "src/dashboard/pages/alerts.py",
    "src/dashboard/pages/daily_report.py", "src/dashboard/app.py",
]
for mod in modules:
    path = os.path.join(PROJECT_ROOT, mod)
    try:
        py_compile.compile(path, doraise=True)
        check(f"编译通过: {mod}", True)
    except py_compile.PyCompileError as e:
        check(f"编译通过: {mod}", False, str(e))

# ============================================================
# 9. 淘宝订单解析验证
# ============================================================
section("9. 淘宝订单解析验证")

test_order = str(PROJECT_ROOT / "test_data" / "test_taobao.csv")
df_orders, mapping_orders = parse_taobao_orders(test_order)
check("解析淘宝订单成功", len(df_orders) > 0, f"行数={len(df_orders)}")
check("识别到5条订单", len(df_orders) == 5, f"实际{len(df_orders)}")
check("至少识别4个字段", len(mapping_orders) >= 4, f"实际{len(mapping_orders)}")

# 写入订单到数据库
for idx, (_, row) in enumerate(df_orders.iterrows()):
    sku = ShopSku(
        taobao_sku_id=f"test_{idx}_{row.get('sku_info', '')}",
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
session.commit()

order_count = session.query(Order).count()
check("5条订单入库", order_count == 5, f"实际{order_count}")

# ============================================================
# 10. 费用分摊验证
# ============================================================
section("10. 费用分摊验证")

# 添加营销费用和固定费用
session.add(MarketingCost(
    date=datetime.combine(date.today(), datetime.min.time()),
    amount=500.0,
    cost_type="直通车",
    channel="淘宝",
    notes="测试推广费",
))
session.add(FixedCost(
    cost_type="场地",
    monthly_amount=300.0,
    allocation_rule="按月均摊",
))
session.commit()

allocator = CostAllocator(session)
allocations = allocator.allocate_by_date_range(date.today(), date.today())
check("费用分摊生成结果", len(allocations) > 0, f"共{len(allocations)}个SKU")

if allocations:
    total_allocated = sum(a.total_cost for a in allocations)
    check("分摊总额 > 0", total_allocated > 0, f"总额={total_allocated:.2f}")

# 验证每个 SkuCostAllocation 字段完整
a = allocations[0]
for field in ["sku_id", "sku_title", "total_sales", "total_refunds",
              "net_sales", "purchase_cost", "platform_fee", "marketing_share",
              "fixed_cost_share", "total_cost", "net_profit", "profit_margin"]:
    check(f"SkuCostAllocation 有字段 '{field}'", hasattr(a, field))

# ============================================================
# 结果汇总
# ============================================================
section("📊 测试结果汇总")

total = PASS + FAIL
print(f"  通过: {PASS}/{total}")
print(f"  失败: {FAIL}/{total}")
print(f"  通过率: {PASS/total*100:.1f}%")

# 清理
session.close()
os.remove(DB_PATH)
print(f"\n  🧹 测试数据库已清理: {DB_PATH}")

if FAIL > 0:
    sys.exit(1)
else:
    print("\n  🎉 全部测试通过！")