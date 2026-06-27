import os
from src.db import init_db


def test_db_init():
    """测试数据库初始化"""
    db_path = 'test_init.db'
    try:
        engine = init_db(db_path)
        from sqlalchemy import inspect
        inspector = inspect(engine)
        tables = inspector.get_table_names()
        # 16 张表：suppliers, supplier_quotes, supplier_product_images,
        # products, product_images, product_specs, match_records,
        # shop_skus, orders, returns, marketing_costs, fixed_costs,
        # supplier_configs, inventory, stores, store_cost_settings
        assert len(tables) == 16, f"期望16张表，实际{len(tables)}张: {tables}"
        assert "products" in tables, "缺少 products 表"
        assert "product_images" in tables, "缺少 product_images 表"
        assert "product_specs" in tables, "缺少 product_specs 表"
        assert "match_records" in tables, "缺少 match_records 表"
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)