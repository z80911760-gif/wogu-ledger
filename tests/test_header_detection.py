"""表头行自动识别测试 —— 针对"报价表第一行是公司抬头/说明文字"的真实场景。

华雅报价表的真实结构:第1行是"江门市高新区华雅灯饰厂",接着是地址、联系人、声明,
真正的列标题(产品名称/型号/价格/规格)在更下面。锁死:解析器要能跳过抬头、找到真表头。
"""

import os
import sys

import pandas as pd
import pytest
from openpyxl import Workbook

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.ingest.supplier_parser import parse_supplier_quotes, _find_header_row  # noqa: E402


@pytest.fixture
def huaya_like_file(tmp_path):
    """模拟华雅表:前4行是抬头/地址/声明,第5行才是真正的列标题。"""
    p = tmp_path / "huaya_like.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["江门市高新区华雅灯饰厂", None, None, None])
    ws.append(["公司地址：广东省江门市高新区东宁路100号", None, None, None])
    ws.append(["联系人：宋生 13532098738", None, None, None])
    ws.append(["声明：所有报价都不含光源、木架费、安装费", None, None, None])
    ws.append(["产品名称", "型号", "价格", "规格"])          # ← 真正的表头(第5行)
    ws.append(["宫阙", "F2010/6+1", 868, "进口北美黑胡桃木"])
    ws.append(["千里江山", "F1070/A款450", 270, "整灯L450"])
    wb.save(p)
    return str(p)


def test_find_header_row_skips_title_rows(huaya_like_file):
    """_find_header_row 应定位到第5行(索引4),而不是第0行抬头。"""
    raw = pd.read_excel(huaya_like_file, header=None)
    assert _find_header_row(raw) == 4


def test_parse_skips_title_and_reads_real_columns(huaya_like_file):
    """跳过抬头后,产品名称/价格应被正确识别并取到真实值。"""
    df, mapping = parse_supplier_quotes(huaya_like_file, supplier_name="华雅")
    assert "product_name" in mapping.values()
    assert "unit_price" in mapping.values()
    assert df["product_name"].tolist() == ["宫阙", "千里江山"]
    assert df["unit_price"].tolist() == [868, 270]


def test_normal_header_on_row0_unchanged(tmp_path):
    """表头本就在第一行的正常文件,不应被误判(回退到第0行)。"""
    p = tmp_path / "normal.xlsx"
    pd.DataFrame({
        "产品名称": ["灯A"], "单价": [100], "规格": ["三头"],
    }).to_excel(p, index=False)
    raw = pd.read_excel(p, header=None)
    assert _find_header_row(raw) == 0
