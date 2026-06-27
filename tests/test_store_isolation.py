"""多店铺数据隔离测试 —— 锁死"店铺之间数据不串"的核心行为

这是整个多店系统最关键的保证:A店和B店即使卖一模一样的产品(相同标题、
相同规格、甚至相同的平台商品ID/货号),两边的SKU、订单、销量、成本、利润
都必须完全独立,绝不能互相覆盖或串账。

按 TDD 原则编写:先用这些测试锁死正确行为,再去改模型和入库逻辑让它们通过。
"""

import os

import pandas as pd
import pytest

from src.db import init_db, get_session
from src.models import ShopSku, Order, Store
from src.services.import_service import save_taobao_orders


@pytest.fixture
def db():
    """每个测试用独立的数据库文件，跑完即删，互不干扰"""
    db_path = "test_store_isolation.db"
    if os.path.exists(db_path):
        os.remove(db_path)
    init_db(db_path)
    session = get_session()
    yield session
    session.close()
    if os.path.exists(db_path):
        os.remove(db_path)


def _make_stores(session):
    """建两个店铺 A店 / B店"""
    a = Store(name="A店", code="A")
    b = Store(name="B店", code="B")
    session.add_all([a, b])
    session.commit()
    return a.id, b.id


# 一份"完全相同"的订单明细:两个店铺会各自导入这份内容,
# 模拟"A店和B店都在卖同一款北欧吊灯"的真实场景。
def _identical_order_df(order_no_prefix):
    return pd.DataFrame([
        {
            "order_no": f"{order_no_prefix}-001",
            "product_title": "北欧简约吊灯A",
            "sku_info": "30cm 金色",
            "quantity": 1,
            "buyer_paid": 125.0,
            "platform_fee": 6.25,
            "shipping_cost": 8.0,
            "order_date": "2026-06-01 10:00:00",
        },
        {
            "order_no": f"{order_no_prefix}-002",
            "product_title": "北欧简约吊灯A",
            "sku_info": "30cm 金色",
            "quantity": 2,
            "buyer_paid": 250.0,
            "platform_fee": 12.5,
            "shipping_cost": 8.0,
            "order_date": "2026-06-02 10:00:00",
        },
    ])


class TestStoreIsolation:
    """店铺隔离核心行为"""

    def test_two_stores_same_product_create_separate_skus(self, db):
        """A店和B店导入同标题同规格的产品，必须各自生成独立的SKU，不能共用一条"""
        a_id, b_id = _make_stores(db)

        save_taobao_orders(db, _identical_order_df("A"), store_id=a_id)
        save_taobao_orders(db, _identical_order_df("B"), store_id=b_id)

        a_skus = db.query(ShopSku).filter(ShopSku.store_id == a_id).all()
        b_skus = db.query(ShopSku).filter(ShopSku.store_id == b_id).all()

        # 两个店铺各自应该有自己的SKU（同一款产品，但分属不同店铺）
        assert len(a_skus) == 1, f"A店应有1个SKU，实际{len(a_skus)}"
        assert len(b_skus) == 1, f"B店应有1个SKU，实际{len(b_skus)}"
        # 关键:两个SKU必须是不同的记录(不同id),不能是同一条被两店共用
        assert a_skus[0].id != b_skus[0].id, "A店B店的SKU串成了同一条 —— 数据隔离失败!"

    def test_orders_attached_to_correct_store_sku(self, db):
        """每个店铺的订单必须挂到本店铺的SKU上，不能挂到另一个店铺的SKU"""
        a_id, b_id = _make_stores(db)

        save_taobao_orders(db, _identical_order_df("A"), store_id=a_id)
        save_taobao_orders(db, _identical_order_df("B"), store_id=b_id)

        a_skus = db.query(ShopSku).filter(ShopSku.store_id == a_id).all()
        a_sku_ids = {s.id for s in a_skus}
        b_skus = db.query(ShopSku).filter(ShopSku.store_id == b_id).all()
        b_sku_ids = {s.id for s in b_skus}

        a_orders = db.query(Order).filter(Order.store_id == a_id).all()
        b_orders = db.query(Order).filter(Order.store_id == b_id).all()

        assert len(a_orders) == 2 and len(b_orders) == 2

        # A店的订单只能挂在A店的SKU上
        for o in a_orders:
            assert o.sku_id in a_sku_ids, "A店订单挂到了非A店的SKU —— 串账!"
        # B店的订单只能挂在B店的SKU上
        for o in b_orders:
            assert o.sku_id in b_sku_ids, "B店订单挂到了非B店的SKU —— 串账!"

    def test_per_store_sales_volume_independent(self, db):
        """两店各自销量独立统计:A店卖了3件,B店也卖了3件,不能合并或互相覆盖"""
        a_id, b_id = _make_stores(db)

        save_taobao_orders(db, _identical_order_df("A"), store_id=a_id)
        save_taobao_orders(db, _identical_order_df("B"), store_id=b_id)

        a_qty = sum(
            o.quantity for o in db.query(Order).filter(Order.store_id == a_id).all()
        )
        b_qty = sum(
            o.quantity for o in db.query(Order).filter(Order.store_id == b_id).all()
        )
        assert a_qty == 3, f"A店销量应为3,实际{a_qty}"
        assert b_qty == 3, f"B店销量应为3,实际{b_qty}"

    def test_same_outer_sku_id_allowed_across_stores(self, db):
        """不同店铺允许使用相同的平台商品ID/货号(各平台ID体系独立),
        系统不能因为taobao_sku_id全局唯一约束而拒绝第二个店铺的同ID商品"""
        a_id, b_id = _make_stores(db)

        # 手动构造两条"相同 taobao_sku_id"但分属不同店铺的SKU
        db.add(ShopSku(taobao_sku_id="SHARED_ID_123", taobao_title="灯A", spec="", store_id=a_id))
        db.commit()
        # 第二个店铺用相同的 taobao_sku_id —— 当前全局unique约束下这一步会抛异常
        db.add(ShopSku(taobao_sku_id="SHARED_ID_123", taobao_title="灯A", spec="", store_id=b_id))
        db.commit()

        skus = db.query(ShopSku).filter(ShopSku.taobao_sku_id == "SHARED_ID_123").all()
        assert len(skus) == 2, "相同平台ID在不同店铺应能各自独立存在"
        assert {s.store_id for s in skus} == {a_id, b_id}
