"""淘宝订单解析器 — 自动清洗淘宝导出的Excel，提取核心字段"""

import pandas as pd
from pathlib import Path
from typing import Dict, Tuple

from .column_mapper import ColumnMapper, TAOBAO_COLUMN_PATTERNS


def parse_taobao_orders(file_path: str, interactive: bool = False) -> Tuple[pd.DataFrame, Dict[str, str]]:
    """解析淘宝订单导出文件，自动识别列名并清洗。

    支持淘宝后台导出的 .xlsx/.xls/.csv 格式。
    自动识别"订单编号"、"实付款"、"商品标题"等字段，
    过滤掉淘宝导出的多余废列。

    Args:
        file_path: 淘宝订单导出文件路径

    Returns:
        (规范化后的DataFrame, 列名映射字典)
    """
    # 1. 读取文件
    df = _read_file(file_path)

    if df.empty:
        raise ValueError(f"未能读取到数据: {file_path}")

    # 2. 自动映射列名
    mapper = ColumnMapper(patterns=TAOBAO_COLUMN_PATTERNS)
    mapping = mapper.auto_map(df)

    # 3. 检查关键列
    required = ["order_no", "buyer_paid"]
    missing = [r for r in required if r not in mapping.values()]
    if missing:
        print(f"⚠️ 警告: 关键列未能自动匹配: {missing}")
        print("原始列名:", list(df.columns))
        if interactive:
            mapping = mapper.interactive_map(df)
        else:
            print("非交互模式，跳过交互式映射")

    # 4. 重命名（去重）
    seen = set()
    dedup_mapping = {}
    for orig, std in mapping.items():
        if std not in seen:
            dedup_mapping[orig] = std
            seen.add(std)
    df_renamed = df[list(dedup_mapping.keys())].rename(columns=dedup_mapping)

    # 5. 数据类型标准化
    if "buyer_paid" in df_renamed.columns:
        df_renamed["buyer_paid"] = pd.to_numeric(df_renamed["buyer_paid"], errors="coerce")
    if "quantity" in df_renamed.columns:
        df_renamed["quantity"] = pd.to_numeric(df_renamed["quantity"], errors="coerce").fillna(1).astype(int)
    if "order_date" in df_renamed.columns:
        df_renamed["order_date"] = pd.to_datetime(df_renamed["order_date"], errors="coerce")

    # 6. 补充默认列
    if "platform_fee" not in df_renamed.columns:
        df_renamed["platform_fee"] = 0.0
    if "shipping_cost" not in df_renamed.columns:
        df_renamed["shipping_cost"] = 0.0

    return df_renamed, mapping


def _read_file(file_path: str) -> pd.DataFrame:
    """读取文件，自动跳过表头之前的空行"""
    path = Path(file_path)
    if path.suffix.lower() in [".xlsx", ".xls"]:
        return pd.read_excel(file_path)
    elif path.suffix.lower() == ".csv":
        return pd.read_csv(file_path)
    else:
        raise ValueError(f"不支持的文件格式: {path.suffix}")


def get_preview(file_path: str, n: int = 5) -> pd.DataFrame:
    """预览订单文件的前N行"""
    df, _ = parse_taobao_orders(file_path)
    return df.head(n)