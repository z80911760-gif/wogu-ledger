"""多工作表导入 + 按页签名定灯型 测试。

针对华雅这类报价表:多个 sheet(年份表 + 灯型表),灯型写在页签名里。
锁死:① 所有数据表都导入;② 表名以"灯"结尾的按页签名定 category,年份表留空;
③ 同时有"名称"和"型号"时,型号进 product_code(用于按型号区分 SKU)。
"""

import os
import sys

import pytest
from openpyxl import Workbook

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.ingest.supplier_parser import parse_all_sheets  # noqa: E402


@pytest.fixture
def multi_sheet_file(tmp_path):
    """模拟华雅:一个年份表 2026(名称合并多行) + 一个灯型表 吊灯。"""
    p = tmp_path / "multi.xlsx"
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "2026"
    ws1.append(["序号", "名称", "型号", "单价"])
    ws1.append([1, "宫阙", "F2010/6+1", 868])
    ws1.append([2, None, "F2010/8+1", 1180])   # 名称合并,留空 → ffill 填 宫阙
    ws2 = wb.create_sheet("吊灯")
    ws2.append(["序号", "名称", "型号", "单价"])
    ws2.append([1, "千里江山", "F1065/4+1", 870])
    wb.save(p)
    return str(p)


def test_all_sheets_imported_with_category(multi_sheet_file):
    df, summary = parse_all_sheets(multi_sheet_file, supplier_name="华雅")
    assert len(df) == 3                      # 2026 两行 + 吊灯 一行
    cats = df["category"].fillna("(空)").value_counts().to_dict()
    assert cats.get("吊灯") == 1              # 吊灯表按页签名定灯型
    assert cats.get("(空)") == 2             # 2026 年份表不定灯型


def test_model_goes_to_product_code(multi_sheet_file):
    """同时有名称和型号时,型号必须进 product_code,且同名多型号能区分。"""
    df, _ = parse_all_sheets(multi_sheet_file, supplier_name="华雅")
    gongque = df[df["product_name"] == "宫阙"]
    assert len(gongque) == 2                                   # 宫阙 两个型号
    codes = set(gongque["product_code"].tolist())
    assert codes == {"F2010/6+1", "F2010/8+1"}                 # 按型号区分
    prices = sorted(gongque["unit_price"].tolist())
    assert prices == [868, 1180]
