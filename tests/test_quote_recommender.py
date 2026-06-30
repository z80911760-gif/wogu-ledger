"""店铺SKU→供应商报价 推荐排序 测试

锁死：① 标题/规格明显相似的候选应该排在前面；② 完全不相关的候选打分很低、不进推荐列表；
③ 品类吻合能加分；④ 只是排序建议，不做任何写入（不修改 sku.matched_quote_id）。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from src.db import Base  # noqa: E402
from src.models import ShopSku, Supplier, SupplierQuote  # noqa: E402
from src.matcher.quote_recommender import (  # noqa: E402
    score_sku_quote,
    suggest_quotes_for_sku,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _make_supplier(db):
    sup = Supplier(name="华雅灯饰", short_code="HY")
    db.add(sup)
    db.flush()
    return sup


def test_exact_title_match_scores_high(db):
    sup = _make_supplier(db)
    sku = ShopSku(taobao_sku_id="S1", taobao_title="宫阙吊灯六头进口黑胡桃木", spec="φ700*H350")
    quote = SupplierQuote(
        supplier_id=sup.id, product_name="宫阙吊灯六头进口黑胡桃木",
        spec="整灯尺寸φ700*H350", unit_price=868, category="吊灯",
    )
    db.add_all([sku, quote])
    db.flush()
    score = score_sku_quote(sku, quote)
    assert score > 0.6, f"标题几乎一样，打分应该很高，实际={score}"


def test_unrelated_text_scores_low(db):
    sup = _make_supplier(db)
    sku = ShopSku(taobao_sku_id="S2", taobao_title="北欧简约书桌", spec="木质 1.2米")
    quote = SupplierQuote(
        supplier_id=sup.id, product_name="千里江山壁灯",
        spec="整灯尺寸L450*W140", unit_price=270, category="壁灯",
    )
    db.add_all([sku, quote])
    db.flush()
    score = score_sku_quote(sku, quote)
    assert score < 0.3, f"完全不相关的产品，打分应该很低，实际={score}"


def test_category_keyword_gives_bonus(db):
    """品类词出现在店铺标题里，应该比同样文字相似度但没品类词的候选打分高。"""
    sup = _make_supplier(db)
    sku = ShopSku(taobao_sku_id="S3", taobao_title="千里江山吊灯", spec="")
    with_cat = SupplierQuote(
        supplier_id=sup.id, product_name="千里江山", spec="", unit_price=870, category="吊灯",
    )
    db.add_all([with_cat])
    db.flush()
    score_with_cat = score_sku_quote(sku, with_cat)

    no_cat = SupplierQuote(
        supplier_id=sup.id, product_name="千里江山", spec="", unit_price=870, category=None,
    )
    db.add(no_cat)
    db.flush()
    score_no_cat = score_sku_quote(sku, no_cat)

    assert score_with_cat > score_no_cat, "品类词命中应该有加分"


def test_suggest_quotes_sorted_and_filtered(db):
    sup = _make_supplier(db)
    sku = ShopSku(taobao_sku_id="S4", taobao_title="宫阙吊灯六头", spec="φ700")
    db.add(sku)

    good = SupplierQuote(
        supplier_id=sup.id, product_name="宫阙吊灯六头", spec="φ700", unit_price=868, category="吊灯",
    )
    bad = SupplierQuote(
        supplier_id=sup.id, product_name="完全无关的台灯产品", spec="", unit_price=50,
    )
    db.add_all([good, bad])
    db.flush()
    db.commit()

    results = suggest_quotes_for_sku(db, sku.id, top_n=5)
    assert len(results) >= 1
    assert results[0].quote_id == good.id, "最像的应该排第一"
    assert all(r.score >= 0.15 for r in results), "低于阈值的不应该出现在推荐里"
    # 验证不会有任何自动写入
    db.refresh(sku)
    assert sku.matched_quote_id is None, "推荐函数不应该修改任何数据"


def test_suggest_quotes_unknown_sku_returns_empty(db):
    assert suggest_quotes_for_sku(db, 99999) == []
