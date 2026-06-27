"""订单导入列名映射回归测试

锁死一个真实踩过的坑:千牛/淘宝导出 CSV 的"买家实付""SKU"列,
曾因 _QIANNIU_ORDER_COLUMN_MAP 缺别名而映射不上,导致 buyer_paid=0、
营收恒为 0、利润核算失真。这里用最贴近真实导出的列名锁住映射行为。
"""

import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from src.db import Base  # noqa: E402
from src.models import Store, Order  # noqa: E402
from src.services.import_service import save_taobao_orders  # noqa: E402
from api_server import _QIANNIU_ORDER_COLUMN_MAP  # noqa: E402


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _qianniu_like_df():
    """模拟千牛后台导出的真实列名(买家实付 / SKU 等)。"""
    return pd.DataFrame([
        {
            "订单编号": "TB001", "商品标题": "北欧吊灯", "SKU": "三头",
            "数量": 1, "买家实付": 125.0, "平台扣点": 6.25,
            "运费": 8.0, "下单时间": "2026-06-01 10:00:00",
        },
        {
            "订单编号": "TB002", "商品标题": "吸顶灯", "SKU": "白光",
            "数量": 2, "买家实付": 178.0, "平台扣点": 8.9,
            "运费": 0.0, "下单时间": "2026-06-02 11:00:00",
        },
    ])


def test_qianniu_columns_map_to_standard_fields():
    """关键列名必须能映射到标准字段(尤其是 买家实付→buyer_paid、SKU→sku_info)。"""
    df = _qianniu_like_df()
    renamed = df.rename(columns={
        k: v for k, v in _QIANNIU_ORDER_COLUMN_MAP.items() if k in df.columns
    })
    assert "buyer_paid" in renamed.columns, "买家实付 必须映射到 buyer_paid"
    assert "sku_info" in renamed.columns, "SKU 必须映射到 sku_info"
    assert "order_no" in renamed.columns
    assert "product_title" in renamed.columns


def test_buyer_paid_actually_saved_nonzero(db):
    """端到端:导入后订单的 buyer_paid 必须是真实金额,不能是 0。"""
    store = Store(name="店铺A", code="A")
    db.add(store)
    db.commit()

    df = _qianniu_like_df()
    df = df.rename(columns={
        k: v for k, v in _QIANNIU_ORDER_COLUMN_MAP.items() if k in df.columns
    })
    df["order_date"] = pd.to_datetime(df["order_date"], errors="coerce")

    order_count, _ = save_taobao_orders(db, df, store_id=store.id)
    assert order_count == 2

    orders = db.query(Order).order_by(Order.order_no).all()
    assert [o.buyer_paid for o in orders] == [125.0, 178.0]
    assert sum(o.buyer_paid for o in orders) == 303.0
