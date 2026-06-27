"""数据模型测试"""

import os
import pytest
from datetime import datetime

from sqlalchemy import inspect

from src.db import init_db, get_session
from src.models import (
    Supplier, SupplierQuote, Product, ProductImage, ProductSpec, MatchRecord,
    ShopSku, Order, Return,
)


@pytest.fixture
def db():
    """创建测试数据库"""
    db_path = "test_models.db"
    init_db(db_path)
    session = get_session()
    yield session
    session.close()
    if os.path.exists(db_path):
        os.remove(db_path)


class TestDatabaseSchema:
    """数据库表结构测试"""

    def test_all_tables_created(self, db):
        inspector = inspect(db.bind)
        tables = inspector.get_table_names()
        expected = {
            "suppliers", "supplier_quotes", "supplier_product_images",
            "products", "product_images", "product_specs", "match_records",
            "shop_skus", "orders", "returns",
            "marketing_costs", "fixed_costs", "supplier_configs", "inventory",
            "stores", "store_cost_settings",
        }
        assert set(tables) == expected, f"表不匹配: diff={set(tables) ^ expected}"

    def test_product_columns(self, db):
        inspector = inspect(db.bind)
        cols = {c["name"] for c in inspector.get_columns("products")}
        for name in ("id", "name", "unified_name", "category", "brand", "status"):
            assert name in cols, f"缺少字段: {name}"

    def test_supplier_quote_has_product_id(self, db):
        inspector = inspect(db.bind)
        cols = {c["name"] for c in inspector.get_columns("supplier_quotes")}
        assert "product_id" in cols, "SupplierQuote 缺少 product_id 外键"
        assert "is_primary_supplier" in cols, "SupplierQuote 缺少 is_primary_supplier"

    def test_shop_sku_has_product_id(self, db):
        inspector = inspect(db.bind)
        cols = {c["name"] for c in inspector.get_columns("shop_skus")}
        assert "product_id" in cols, "ShopSku 缺少 product_id 外键"


class TestProductModel:
    """Product 模型测试"""

    def test_create_product(self, db):
        product = Product(name="北欧吊灯", category="吊灯", brand="渥古")
        db.add(product)
        db.commit()

        assert product.id is not None
        assert product.status == "active"
        assert product.name == "北欧吊灯"

    def test_product_with_specs(self, db):
        product = Product(name="测试产品", unified_name="测试产品")
        db.add(product)
        db.flush()

        spec1 = ProductSpec(product_id=product.id, spec_name="颜色", spec_value="金色")
        spec2 = ProductSpec(product_id=product.id, spec_name="材质", spec_value="全铜")
        db.add_all([spec1, spec2])
        db.commit()

        assert len(product.specs) == 2
        assert product.specs[0].spec_name == "颜色"

    def test_product_with_images(self, db):
        product = Product(name="测试产品")
        db.add(product)
        db.flush()

        img = ProductImage(
            product_id=product.id,
            image_path="/test/path.jpg",
            image_hash="abc123",
            is_main=True,
            source="supplier",
        )
        db.add(img)
        db.commit()

        assert len(product.images) == 1
        assert product.images[0].is_main


class TestSupplierQuoteModel:
    """供应商报价模型测试"""

    def test_create_quote(self, db):
        supplier = Supplier(name="测试供应商", short_code="test")
        db.add(supplier)
        db.flush()

        quote = SupplierQuote(
            supplier_id=supplier.id,
            product_name="北欧吊灯",
            unit_price=150.0,
            material="全铜",
            color="金色",
        )
        db.add(quote)
        db.commit()

        assert quote.id is not None
        assert quote.unit_price == 150.0
        assert quote.is_primary_supplier == False

    def test_quote_link_to_product(self, db):
        supplier = Supplier(name="测试供应商", short_code="test2")
        db.add(supplier)
        db.flush()

        product = Product(name="统一产品")
        db.add(product)
        db.flush()

        quote = SupplierQuote(
            supplier_id=supplier.id,
            product_name="北欧吊灯",
            unit_price=150.0,
            product_id=product.id,
        )
        db.add(quote)
        db.commit()

        assert quote.product_id == product.id
        assert quote.product is not None
        assert quote.product.name == "统一产品"


class TestShopSkuModel:
    """店铺SKU模型测试"""

    def test_create_sku(self, db):
        sku = ShopSku(
            taobao_sku_id="TB123456",
            taobao_title="北欧吊灯60cm金色",
            spec="颜色:金色;尺寸:60cm",
        )
        db.add(sku)
        db.commit()

        assert sku.id is not None
        assert sku.is_isolated == False

    def test_sku_link_to_product(self, db):
        product = Product(name="统一产品")
        db.add(product)
        db.flush()

        sku = ShopSku(
            taobao_sku_id="TB789",
            taobao_title="测试SKU",
            spec="",
            product_id=product.id,
        )
        db.add(sku)
        db.commit()

        assert sku.product_id == product.id
        assert sku.product is not None


class TestMatchRecord:
    """匹配记录测试"""

    def test_create_match_record(self, db):
        product = Product(name="测试")
        db.add(product)
        db.flush()

        record = MatchRecord(
            product_id=product.id,
            source_type="supplier_quote",
            source_id=1,
            confidence=0.85,
            match_method="hybrid",
            verified=True,
            verified_by="human",
        )
        db.add(record)
        db.commit()

        assert record.id is not None
        assert record.confidence == 0.85
        assert record.verified


class TestOrderModel:
    """订单模型测试"""

    def test_create_order(self, db):
        sku = ShopSku(taobao_sku_id="TB_ORDER", taobao_title="测试", spec="")
        db.add(sku)
        db.flush()

        order = Order(
            order_no="20260617001",
            sku_id=sku.id,
            quantity=2,
            buyer_paid=300.0,
            platform_fee=15.0,
            shipping_cost=10.0,
            order_date=datetime.now(),
        )
        db.add(order)
        db.commit()

        assert order.order_no == "20260617001"
        assert order.buyer_paid == 300.0
        assert order.is_brush_order == False

    def test_order_with_return(self, db):
        sku = ShopSku(taobao_sku_id="TB_RETURN", taobao_title="退货测试", spec="")
        db.add(sku)
        db.flush()

        order = Order(
            order_no="20260617002",
            sku_id=sku.id,
            quantity=1,
            buyer_paid=150.0,
            platform_fee=7.5,
            shipping_cost=10.0,
            order_date=datetime.now(),
        )
        db.add(order)
        db.flush()

        ret = Return(
            order_no=order.order_no,
            sku_id=sku.id,
            return_type="退货退款",
            loss_amount=150.0,
            return_date=datetime.now(),
        )
        db.add(ret)
        db.commit()

        # Order/Return 之间没有外键关系（Return.order_no 是松散字符串关联，
        # 退货可能来自CSV导入、未必有对应订单），按 order_no 查询而非走关系反查
        returns = db.query(Return).filter(Return.order_no == order.order_no).all()
        assert len(returns) >= 1