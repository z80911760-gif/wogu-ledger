"""利润核算"已知答案"测试 —— 算钱系统的命根子。

每个场景的输入和**手工算出的期望纯利**都写在注释里,锁死 CostAllocator 的核心公式:
    净销售 = 实付款 − 退货损失
    精确模式: 店铺开支 = 平台扣点 + 运费 + 税务成本(净销售×税率)
    速算模式: 店铺开支 = 净销售 × 速算比例(此时税务成本不另计)
    总成本   = 采购成本(单价×数量) + 光源成本 + 店铺开支 + 营销分摊 + 固定费分摊
    纯利     = 净销售 − 总成本

任何改动如果让这些数字对不上,测试立刻变红。
"""

import os
import sys
from datetime import date, datetime

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from src.db import Base  # noqa: E402
from src.models import (  # noqa: E402
    Supplier, Product, SupplierQuote, ShopSku, Order, StoreCostSettings,
)
from src.finance.cost_allocator import CostAllocator  # noqa: E402


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _make_quote(db, unit_price, includes_light=True, light_cost=None):
    """建一个产品 + 主供应商报价,返回 product_id。"""
    sup = Supplier(name="供应商X", short_code="SX")
    db.add(sup)
    db.flush()
    prod = Product(name="测试灯具")
    db.add(prod)
    db.flush()
    db.add(SupplierQuote(
        supplier_id=sup.id, product_name="测试灯具", unit_price=unit_price,
        includes_light_source=includes_light, light_source_cost=light_cost,
        product_id=prod.id, is_primary_supplier=True,
    ))
    db.flush()
    return prod.id


def _make_sku_order(db, product_id, buyer_paid, quantity, platform_fee, shipping):
    sku = ShopSku(taobao_sku_id="SK1", taobao_title="店铺灯A", spec="", product_id=product_id)
    db.add(sku)
    db.flush()
    db.add(Order(
        order_no="O1", sku_id=sku.id, buyer_paid=buyer_paid, quantity=quantity,
        platform_fee=platform_fee, shipping_cost=shipping,
        order_date=datetime(2026, 6, 15, 10, 0, 0), is_brush_order=False,
    ))
    db.commit()
    return sku.id


def _profit_for(db, sku_id, store_id=None):
    allocs = CostAllocator(db).allocate_by_date_range(
        date(2026, 6, 1), date(2026, 6, 30), store_id=store_id
    )
    match = [a for a in allocs if a.sku_id == sku_id]
    assert match, "未找到该SKU的利润分摊结果"
    return match[0]


def test_precise_mode_simple(db):
    """精确模式、默认税率0、无光源/营销/固定费/退货。

    实付125 数量1 扣点6.25 运费8 采购单价50:
      净销售=125  采购=50  税=0  店铺开支=6.25+8+0=14.25
      总成本=50+14.25=64.25  纯利=125-64.25=60.75  利润率=48.6%
    """
    pid = _make_quote(db, unit_price=50)
    sku_id = _make_sku_order(db, pid, buyer_paid=125, quantity=1, platform_fee=6.25, shipping=8)

    a = _profit_for(db, sku_id)
    assert a.net_sales == 125.0
    assert a.purchase_cost == 50.0
    assert a.store_overhead == pytest.approx(14.25)
    assert a.net_profit == pytest.approx(60.75)
    assert a.profit_margin == pytest.approx(48.6)


def test_precise_mode_with_tax_and_light_and_qty(db):
    """精确模式 + 税率5% + 不含光源(补5/件) + 数量2。

    实付300 数量2 扣点15 运费10 采购单价40 光源5/件:
      净销售=300  采购=40*2=80  光源=5*2=10  税=300*0.05=15
      店铺开支=15+10+15=40  总成本=80+10+40=130
      纯利=300-130=170  利润率≈56.67%
    """
    db.add(StoreCostSettings(store_id=None, tax_rate=0.05, use_estimate_mode=False))
    pid = _make_quote(db, unit_price=40, includes_light=False, light_cost=5)
    sku_id = _make_sku_order(db, pid, buyer_paid=300, quantity=2, platform_fee=15, shipping=10)

    a = _profit_for(db, sku_id)
    assert a.net_sales == 300.0
    assert a.purchase_cost == 80.0
    assert a.light_source_cost == 10.0
    assert a.tax_cost == pytest.approx(15.0)
    assert a.store_overhead == pytest.approx(40.0)
    assert a.net_profit == pytest.approx(170.0)
    assert a.profit_margin == pytest.approx(56.6666, abs=1e-3)


def test_estimate_mode(db):
    """速算模式:店铺开支=净销售×20%,此时税务成本不另计入总成本。

    实付200 数量1 扣点10 运费5 采购单价50,速算比例20%:
      净销售=200  采购=50  店铺开支=200*0.20=40
      总成本=50+40=90  纯利=200-90=110  利润率=55%
    """
    db.add(StoreCostSettings(
        store_id=None, tax_rate=0.05, use_estimate_mode=True, estimate_overhead_rate=0.20
    ))
    pid = _make_quote(db, unit_price=50)
    sku_id = _make_sku_order(db, pid, buyer_paid=200, quantity=1, platform_fee=10, shipping=5)

    a = _profit_for(db, sku_id)
    assert a.net_sales == 200.0
    assert a.store_overhead == pytest.approx(40.0)
    assert a.net_profit == pytest.approx(110.0)
    assert a.profit_margin == pytest.approx(55.0)
