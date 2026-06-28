"""列映射人工纠正测试 —— 支撑"自动猜不准时,用户手动指定列对应"。

不同供应商表格列名千差万别,自动识别一定有猜不中的时候。这里锁死:
当列名完全不被自动规则识别时,传入 column_override 能让解析正确拿到产品名和价格。
"""

import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.ingest.supplier_parser import parse_supplier_quotes  # noqa: E402


@pytest.fixture
def weird_file(tmp_path):
    """列名完全不含任何已知别名子串的报价表(自动识别一定猜不中)。

    注意:自动识别是子串匹配,只要列名里有"产品""价"等字就会被认出来,
    所以这里用"甲/乙/丙"这种纯占位名,确保自动识别确实失败。
    """
    p = tmp_path / "weird_supplier.xlsx"
    pd.DataFrame({
        "甲": ["银河吊灯", "月光吸顶灯"],
        "乙": [188, 99],
        "丙": ["x", "y"],
    }).to_excel(p, index=False)
    return str(p)


def test_without_override_columns_not_recognized(weird_file):
    """没有人工指定时,这种怪列名识别不出产品名/价格(说明确实需要人工纠正)。"""
    df, mapping = parse_supplier_quotes(weird_file, supplier_name="测试")
    assert "product_name" not in mapping.values()
    assert "unit_price" not in mapping.values()


def test_with_override_columns_recognized(weird_file):
    """传入 column_override 后,产品名和价格被正确识别并取到真实值。"""
    override = {"product_name": "甲", "unit_price": "乙"}
    df, mapping = parse_supplier_quotes(
        weird_file, supplier_name="测试", column_override=override
    )
    assert mapping.get("甲") == "product_name"
    assert mapping.get("乙") == "unit_price"
    assert df["product_name"].tolist() == ["银河吊灯", "月光吸顶灯"]
    assert df["unit_price"].tolist() == [188, 99]


def test_override_beats_autodetect(tmp_path):
    """当一张表里有两列都可能像'产品名'时,人工指定的那列优先,另一列被让出。"""
    p = tmp_path / "two_candidates.xlsx"
    pd.DataFrame({
        "名称": ["错误的名字列"],   # 自动识别会把"名称"当 product_name
        "型号": ["JM-700"],          # "型号"也是 product_name 的别名
        "单价": [100],
    }).to_excel(p, index=False)
    # 人工指定用"型号"作为产品名
    override = {"product_name": "型号"}
    df, mapping = parse_supplier_quotes(str(p), supplier_name="测试", column_override=override)
    assert mapping.get("型号") == "product_name"
    # "名称"不应再映射到 product_name
    assert mapping.get("名称") != "product_name"
    assert df["product_name"].tolist() == ["JM-700"]
