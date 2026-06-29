"""浮动图片提取 + 按行对齐 测试。

锁死:Excel 里锚定到某数据行的浮动图片,导入后能正确挂到对应产品行上。
(华雅报价表的图就是这种浮动图,通过 drawing 锚点的行号关联。)
"""

import os
import sys

import pytest
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from PIL import Image as PILImage

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.ingest.supplier_parser import parse_all_sheets  # noqa: E402


@pytest.fixture
def xlsx_with_image(tmp_path):
    """一个"吊灯"表:表头 + 两行数据,第一行数据(A2)锚一张图。"""
    img = tmp_path / "p.png"
    PILImage.new("RGB", (12, 12), "red").save(img)
    p = tmp_path / "withimg.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "吊灯"
    ws.append(["名称", "型号", "单价"])
    ws.append(["北欧灯", "M-1", 100])     # 第2行(A2)
    ws.append(["现代灯", "M-2", 200])     # 第3行(A3),无图
    ws.add_image(XLImage(str(img)), "A2")
    wb.save(p)
    return str(p)


def test_image_attached_to_correct_row(xlsx_with_image):
    df, summary = parse_all_sheets(xlsx_with_image, supplier_name="测试")
    assert len(df) == 2
    # 第一行有图且文件真实存在
    paths0 = df.iloc[0]["image_paths"]
    assert isinstance(paths0, list) and paths0 and os.path.exists(paths0[0])
    # 第二行无图
    paths1 = df.iloc[1]["image_paths"]
    assert not paths1 or not paths1[0]
    # 灯型表的 category 来自页签名
    assert df.iloc[0]["category"] == "吊灯"
