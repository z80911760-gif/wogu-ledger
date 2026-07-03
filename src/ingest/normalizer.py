"""规格标准化引擎

将不同供应商的规格描述统一为标准化格式，
解决"红"vs"红色"vs"RED"等命名不一致问题。
"""

import re
from typing import Dict, Optional

import pandas as pd


# ── 价格/数字清洗 ──────────────────────────────────────
def clean_price(value) -> Optional[float]:
    """把各种写法的价格清洗成数字，洗不出来返回 None。

    供应商报价表里价格列经常不是干净数字："¥135"、"135元"、"1,280"、
    "135元/个"，甚至"电议"、"面议"。直接 float()/to_numeric 要么崩溃、
    要么静默变 NaN 后被存成 0 元导致利润虚高。

    Examples:
        135 → 135.0 | "¥135元" → 135.0 | "1,280.50" → 1280.5
        "电议" → None | "" → None | NaN → None
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace(",", "").replace("，", "")
    if not s or s.lower() == "nan":
        return None
    m = re.search(r"\d+(?:\.\d+)?", s)
    return float(m.group()) if m else None


def clean_int(value, default: Optional[int] = None) -> Optional[int]:
    """把各种写法的整数字段(起订量/库存/货期)清洗成 int，洗不出来返回 default。"""
    f = clean_price(value)
    return int(f) if f is not None else default


# ── 颜色映射表 ──────────────────────────────────────
COLOR_MAP: Dict[str, str] = {
    # 基础色
    "红": "红色",
    "红色": "红色",
    "red": "红色",
    "RED": "红色",
    "蓝": "蓝色",
    "蓝色": "蓝色",
    "blue": "蓝色",
    "绿": "绿色",
    "绿色": "绿色",
    "green": "绿色",
    "黄": "黄色",
    "黄色": "黄色",
    "yellow": "黄色",
    "白": "白色",
    "白色": "白色",
    "white": "白色",
    "黑": "黑色",
    "黑色": "黑色",
    "black": "黑色",
    "灰": "灰色",
    "灰色": "灰色",
    "gray": "灰色",
    "grey": "灰色",
    "橙": "橙色",
    "橙色": "橙色",
    "orange": "橙色",
    "紫": "紫色",
    "紫色": "紫色",
    "purple": "紫色",
    "粉": "粉色",
    "粉色": "粉色",
    "pink": "粉色",
    "棕": "棕色",
    "棕色": "棕色",
    "brown": "棕色",
    "银": "银色",
    "银色": "银色",
    "silver": "银色",
    # 灯饰专属色
    "金": "金色",
    "金色": "金色",
    "gold": "金色",
    "古铜": "古铜色",
    "古铜色": "古铜色",
    "玫瑰金": "玫瑰金",
    "玫瑰金色": "玫瑰金",
    "枪黑": "枪黑色",
    "枪黑色": "枪黑色",
    "拉丝": "拉丝色",
    "拉丝色": "拉丝色",
    "哑光黑": "哑光黑",
    "哑光黑色": "哑光黑",
    "亮光": "亮光色",
    "亮光色": "亮光色",
    "烤漆白": "烤漆白",
    "烤漆白色": "烤漆白",
    "电镀": "电镀色",
    "电镀色": "电镀色",
    # 多色
    "红金": "红金",
    "蓝金": "蓝金",
    "黑白": "黑白",
    "黑金": "黑金",
}


# ── 材质映射表 ──────────────────────────────────────
MATERIAL_MAP: Dict[str, str] = {
    "全铜": "全铜",
    "铜": "全铜",
    "纯铜": "全铜",
    "黄铜": "全铜",
    "铁艺": "铁艺",
    "铁": "铁艺",
    "锻铁": "铁艺",
    "水晶": "水晶",
    "水晶玻璃": "水晶",
    "k9水晶": "水晶",
    "实木": "实木",
    "木": "实木",
    "橡木": "实木",
    "胡桃木": "实木",
    "亚克力": "亚克力",
    "有机玻璃": "亚克力",
    "铝": "铝合金",
    "铝合金": "铝合金",
    "铸铝": "铝合金",
    "不锈钢": "不锈钢",
    "304不锈钢": "不锈钢",
    "布艺": "布艺",
    "麻布": "布艺",
    "棉麻": "布艺",
    "玻璃": "玻璃",
    "磨砂玻璃": "玻璃",
    "陶瓷": "陶瓷",
    "大理石": "大理石",
    "竹": "竹木",
    "藤": "藤编",
    "藤编": "藤编",
    "树脂": "树脂",
    "云石": "云石",
    # 灯饰行业常见材质（撞单推荐按材质吻合加分，词典越全推荐越准）
    "真蚕丝": "真蚕丝",
    "蚕丝": "真蚕丝",
    "羊皮": "羊皮",
    "珐琅": "珐琅",
    "玉石": "玉石",
    "石膏": "石膏",
}


# ── 尺寸标准化 ──────────────────────────────────────
def normalize_dimensions(raw: str, is_mm: bool = False) -> str:
    """标准化尺寸描述

    将各种尺寸格式统一为 "直径Xcm*高Ycm" 格式

    Args:
        raw: 原始尺寸字符串
        is_mm: 原始数据单位是否为毫米，为 True 时自动除以10转为厘米

    Examples:
        "60cm" → "直径60cm"
        "直径60*高40" → "直径60cm*高40cm"
        "600mm" → "直径60cm"
        "60*40*30" → "长60cm*宽40cm*高30cm"
        "Φ300*H187" (is_mm=True) → "φ30cm*h19cm"
    """
    if not raw or not raw.strip():
        return ""

    raw = raw.strip().lower().replace("（", "(").replace("）", ")")

    # 统一单位 mm → cm
    def mm_to_cm(match):
        val = float(match.group(1))
        formatted = f"{val / 10:g}"
        return f"{formatted}cm"

    raw = re.sub(r"(\d+(?:\.\d+)?)\s*mm", mm_to_cm, raw)

    # 移除多余空格
    raw = re.sub(r"\s*[*×xX]\s*", "*", raw)
    raw = re.sub(r"\s+", "", raw)

    # 如果原始数据是毫米，给无单位数字除以10再加cm
    if is_mm:

        def bare_mm_to_cm(match):
            val = float(match.group(1))
            formatted = f"{val / 10:g}"
            return f"{formatted}cm"

        # 只匹配无单位的数字（后面不跟 cm, m, mm, 数字）
        raw = re.sub(r"(\d+(?:\.\d+)?)(?!\d|cm|m)", bare_mm_to_cm, raw)
    else:
        # 添加单位 (给无单位数字加cm后缀)
        raw = re.sub(r"(?<!\d)(\d+(?:\.\d+)?)(?!\d|cm|m)", r"\1cm", raw)

    return raw


# ── 产品名称标准化 ──────────────────────────────────
def normalize_product_name(name: str) -> str:
    """标准化产品名称

    去除多余空格、统一标点、规范分隔符。
    用于生成 unified_name 字段。

    Examples:
        "北欧 吊灯 60cm" → "北欧吊灯 60cm"
        "现代简约-吸顶灯" → "现代简约吸顶灯"
        "北欧吊灯 （金色）" → "北欧吊灯(金色)"
    """
    if not name:
        return ""

    name = name.strip()
    # 统一全角括号
    name = name.replace("（", "(").replace("）", ")")
    # 统一标点
    name = name.replace("，", ",").replace("；", ";")
    # 移除多余空格
    name = re.sub(r"\s+", " ", name)
    # 括号前不加空格
    name = re.sub(r"\s*\(\s*", "(", name)
    name = re.sub(r"\s*\)\s*", ")", name)
    # 数字和中文之间加空格
    name = re.sub(r"(\d)([^\d\s])", r"\1 \2", name)
    name = re.sub(r"([^\d\s])(\d)", r"\1 \2", name)
    # 最终清理
    name = re.sub(r"\s+", " ", name).strip()

    return name


# ── 规格值标准化 ──────────────────────────────────────
def normalize_spec_value(spec_name: str, raw_value: str, is_mm: bool = False) -> str:
    """根据规格名称，标准化规格值

    Args:
        spec_name: 规格名称，如 "颜色" / "材质" / "尺寸"
        raw_value: 原始规格值

    Returns:
        标准化后的规格值
    """
    if not raw_value or not raw_value.strip():
        return ""

    raw_value = raw_value.strip().lower()

    if spec_name in ("颜色", "色温", "配色"):
        # 查找颜色映射
        for key, val in COLOR_MAP.items():
            if key.lower() in raw_value:
                return val
        return raw_value

    if spec_name in ("材质", "材料"):
        for key, val in MATERIAL_MAP.items():
            if key.lower() in raw_value:
                return val
        return raw_value

    if spec_name in ("尺寸", "规格", "直径"):
        return normalize_dimensions(raw_value, is_mm=is_mm)

    return raw_value


# ── 批量标准化 ──────────────────────────────────────
def normalize_product_specs(
    product_name: str,
    color: Optional[str] = None,
    material: Optional[str] = None,
    dimensions: Optional[str] = None,
    style: Optional[str] = None,
    is_mm: bool = False,
) -> Dict[str, str]:
    """批量标准化一个产品的所有规格

    Returns:
        {
            "unified_name": str,
            "color": str,
            "material": str,
            "dimensions": str,
            "style": str,
        }
    """
    result: Dict[str, str] = {}

    result["unified_name"] = normalize_product_name(product_name)
    result["category"] = classify_product(product_name)

    if color:
        result["color"] = normalize_spec_value("颜色", color)
    if material:
        result["material"] = normalize_spec_value("材质", material)
    if dimensions:
        result["dimensions"] = normalize_spec_value("尺寸", dimensions, is_mm=is_mm)
    if style:
        result["style"] = style.strip()

    return result


# ── 产品分类 ──────────────────────────────────────────
# 分类关键词优先级：长匹配优先（如"楼梯灯"必须在"吊灯"之前匹配）
PRODUCT_CATEGORY_PATTERNS = [
    ("楼梯灯", "楼梯灯"),
    ("吸顶灯", "吸顶灯"),
    ("落地灯", "落地灯"),
    ("吊灯", "吊灯"),
    ("台灯", "台灯"),
    ("壁灯", "壁灯"),
    ("床头灯", "床头灯"),
    ("餐厅灯", "餐厅灯"),
    # 兜底：含"吊"但未匹配"吊灯"（如"吊-暖光"）
    ("吊灯", "吊"),
]


def classify_product(product_name: str) -> str:
    """从产品名称中提取分类

    Examples:
        "JM7001-300圆真蚕丝壁灯" → "壁灯"
        "JM7018-600竖真蚕丝吊-暖光" → "吊灯"

    Returns:
        分类名称，如"吊灯"、"落地灯"等，无法分类返回"其他"
    """
    if not product_name:
        return "其他"

    name = str(product_name)

    for category, keyword in PRODUCT_CATEGORY_PATTERNS:
        if keyword in name:
            return category

    return "其他"
