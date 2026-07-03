"""供应商报价解析器 — 支持不同格式的报价单自动识别和导入

每家的报价表格式都不一样，但核心字段相同：
产品名、图片、价格、尺寸、材质、规格、风格等。

图片来源（按优先级）：
1. Excel 内嵌图片 — 自动提取，按行匹配
2. 独立图片文件夹 — 文件名模糊匹配产品名
3. Excel 图片列 — 列中记录了图片路径

解析流程：
1. 读取文件（Excel/CSV/PDF）
2. 自动识别列名映射
3. 处理图片（Excel内嵌 / 文件夹 / 路径列）
4. 规范化输出
"""

import pandas as pd
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .column_mapper import ColumnMapper, SUPPLIER_COLUMN_PATTERNS
from .image_handler import ImageHandler
from .normalizer import clean_int, clean_price


def parse_supplier_quotes(
    file_path: str,
    supplier_name: str = None,
    image_folder: str = None,
    interactive: bool = False,
    column_override: Optional[Dict[str, str]] = None,
    sheet_name=None,
    extract_images: bool = True,
) -> Tuple[pd.DataFrame, Dict[str, str]]:
    """解析供应商报价文件，自动识别列名并规范化。

    图片处理优先级：
    1. Excel 内嵌图片 → 自动提取并按行关联
    2. 独立图片文件夹 → 文件名模糊匹配
    3. Excel 图片路径列 → 直接读取路径

    Args:
        file_path: 报价文件路径
        supplier_name: 供应商名称
        image_folder: 独立图片文件夹路径
        column_override: 人工指定的列映射 {标准字段: 原始列名}，用于自动识别不准时
            由用户在界面上手动纠正（不同供应商表格格式各异，自动猜不一定对）。
            该映射优先级高于自动识别。

    Returns:
        (规范化后的DataFrame, 列名映射字典)
    """
    # 1. 读取文件
    df = _read_file(file_path, sheet_name=sheet_name)

    if df.empty:
        raise ValueError(f"未能读取到数据: {file_path}")

    # 🆕 处理合并单元格：前向填充 NaN 值（仅 Excel，CSV 没有合并单元格概念，
    # 盲目 ffill 会把本来就是空的单元格错误填充成上一行的值）
    # 例如：产品名称合并了2行，pandas 读到第2行是 NaN，用 ffill 填充
    if Path(file_path).suffix.lower() in [".xlsx", ".xls"]:
        before_ffill = df.isna().sum().sum()
        df = df.ffill()
        after_ffill = df.isna().sum().sum()
        if before_ffill > after_ffill:
            print(f"  🔗 合并单元格填充: {before_ffill - after_ffill} 个 NaN 值已填充")

    print(f"📄 读取到 {len(df)} 行数据，{len(df.columns)} 列")
    print(f"原始列名: {list(df.columns)}")

    # 2. 自动映射列名
    mapper = ColumnMapper(patterns=SUPPLIER_COLUMN_PATTERNS)
    mapping = mapper.auto_map(df)

    # 2b. 人工指定的列映射优先生效（界面上用户确认/纠正后传入）
    if column_override:
        df_cols = set(df.columns)
        for std_field, orig_col in column_override.items():
            if orig_col not in df_cols:
                continue  # 用户指定的列在表里不存在,忽略
            # 先清掉自动识别中映射到同一标准字段的其它列,确保人工指定唯一生效
            for existing_orig in [o for o, s in mapping.items() if s == std_field]:
                del mapping[existing_orig]
            mapping[orig_col] = std_field

    # 2c. "型号"修正：很多报价表既有"名称"(产品名)又有"型号"(具体款式/规格代码)。
    # 因为"型号"也是 product_name 的别名,会和"名称"冲突被丢弃,导致同名产品的多个型号
    # 无法区分。这里：当存在真正的"名称"列时,把"型号"列让给 product_code(用于区分SKU)。
    if not (column_override and "product_code" in column_override):
        name_cols = [o for o, s in mapping.items() if s == "product_name"]
        has_real_name = any(
            ("名称" in str(o) or "品名" in str(o) or str(o).strip() in ("名", "名字"))
            for o in name_cols
        )
        if has_real_name and "product_code" not in mapping.values():
            for o in list(mapping.keys()):
                if mapping[o] == "product_name" and "型号" in str(o):
                    mapping[o] = "product_code"

    # 检查关键列
    required = ["product_name", "unit_price"]
    missing = [r for r in required if r not in mapping.values()]
    if missing:
        print(f"\n⚠️ 关键列未能自动匹配: {missing}")
        if interactive:
            print("尝试交互式映射...")
            mapping = mapper.interactive_map(df)
        else:
            print("跳过交互式映射（非交互模式），使用自动匹配结果")
            print("  提示：如需手动映射，请使用 --interactive 参数")

    print("\n列名映射结果:")
    for orig, std in mapping.items():
        print(f"  {orig} → {std}")

    # 3. 重命名列（去重：同一标准列只保留第一个映射）
    seen = set()
    dedup_mapping = {}
    for orig, std in mapping.items():
        if std not in seen:
            dedup_mapping[orig] = std
            seen.add(std)
        else:
            print(f"  ⚠️ 跳过重复映射: '{orig}' → '{std}' (已有其他列映射到此字段)")
    df_renamed = df[list(dedup_mapping.keys())].rename(columns=dedup_mapping)

    # 3a. 检测尺寸单位是否为毫米
    is_mm = False
    for orig, std in mapping.items():
        if std == "dimensions" and ("mm" in orig.lower() or "MM" in orig):
            is_mm = True
            break
    df_renamed["is_mm_dimensions"] = is_mm

    # 3b. 检测单价是否不含光源（"带光源价"/"不含光源价"都映射到unit_price，
    # 需要看原始列名才能区分）
    includes_light_source = True
    for orig, std in mapping.items():
        if std == "unit_price" and "不含光源" in orig:
            includes_light_source = False
            break
    df_renamed["includes_light_source"] = includes_light_source

    # 4. 处理图片（按优先级）
    df_renamed["image_paths"] = None

    # 4a. 尝试提取 Excel 内嵌图片（多 sheet 批量导入时跳过：跨表图片映射不可靠）
    embedded_images = _extract_excel_images(file_path) if extract_images else []
    if embedded_images:
        print(f"\n🖼️ 从Excel中提取到 {len(embedded_images)} 张内嵌图片")
        df_renamed["image_paths"] = _map_images_to_rows(
            df_renamed, embedded_images, len(df_renamed)
        )

    # 4b. 独立图片文件夹
    if image_folder:
        print(f"\n🖼️ 处理图片文件夹: {image_folder}")
        image_handler = ImageHandler()
        img_mapping = image_handler.import_from_folder(image_folder, supplier_name or "default")
        print(f"  导入 {len(img_mapping)} 张图片")

        # 合并到已有路径
        for idx, row in df_renamed.iterrows():
            folder_imgs = _match_images(row["product_name"], img_mapping)
            existing = row.get("image_paths") or []
            if isinstance(existing, list):
                existing.extend(folder_imgs)
            else:
                existing = folder_imgs
            df_renamed.at[idx, "image_paths"] = existing

    # 4c. Excel 图片路径列
    if "image" in mapping:
        img_col = mapping["image"]
        print(f"\n🖼️ 从Excel列 '{img_col}' 读取图片路径")
        for idx, row in df_renamed.iterrows():
            existing = row.get("image_paths") or []
            if isinstance(existing, list):
                img_val = row.get("image", "")
                if pd.notna(img_val) and str(img_val).strip():
                    existing.append(str(img_val))
                df_renamed.at[idx, "image_paths"] = existing
        df_renamed = df_renamed.drop(columns=["image"], errors="ignore")

    # 5. 确保 image_paths 是列表
    for idx in range(len(df_renamed)):
        val = df_renamed.at[idx, "image_paths"]
        if val is None or (isinstance(val, float) and pd.isna(val)):
            df_renamed.at[idx, "image_paths"] = []
        elif not isinstance(val, list):
            df_renamed.at[idx, "image_paths"] = [str(val)]

    # 6. 数据类型标准化
    # 用 clean_price 而不是 pd.to_numeric:"¥135元"这类带符号/单位的价格
    # to_numeric 会静默洗成 NaN,丢掉本来能救回来的数字
    if "unit_price" in df_renamed.columns:
        df_renamed["unit_price"] = df_renamed["unit_price"].map(clean_price)
    if "min_qty" in df_renamed.columns:
        df_renamed["min_qty"] = df_renamed["min_qty"].map(lambda v: clean_int(v, default=1))
    if "stock_available" in df_renamed.columns:
        df_renamed["stock_available"] = df_renamed["stock_available"].map(clean_int)
    if "lead_time_days" in df_renamed.columns:
        df_renamed["lead_time_days"] = df_renamed["lead_time_days"].map(clean_int)

    # 7. 补充缺失列
    optional_cols = [
        "product_code", "spec", "dimensions", "material", "color",
        "style", "wattage", "voltage", "weight", "stock_available",
        "lead_time_days", "notes",
    ]
    for col in optional_cols:
        if col not in df_renamed.columns:
            df_renamed[col] = None

    return df_renamed, mapping


def _sheet_to_category(sheet_name: str) -> Optional[str]:
    """工作表名能否当作灯具类型：以"灯"结尾的(吊灯/吸顶灯/壁灯/小吊台灯…)就是类型，

    年份表(2026/2025)、保留表(WpsReserved…)等返回 None(不分类)。
    """
    name = str(sheet_name).strip()
    return name if name.endswith("灯") else None


def _extract_drawing_images(file_path: str) -> Dict[str, Dict[int, str]]:
    """提取 Excel 各工作表的浮动图片(WPS/标准 Excel),返回 {工作表名: {0基行号: 临时图片路径}}。

    图片通过 drawing 锚点的 from-row 关联到具体行(0基,含表头)。每张图释放到临时文件。
    解析失败时安全返回空,不影响数据导入。
    """
    import zipfile
    import tempfile
    import re
    import xml.etree.ElementTree as ET

    NS = {
        "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
        "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    }
    EMBED = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
    result: Dict[str, Dict[int, str]] = {}
    try:
        z = zipfile.ZipFile(file_path)
    except Exception:
        return result
    names = set(z.namelist())
    try:
        wb = z.read("xl/workbook.xml").decode("utf-8", "replace")
        sheet_order = re.findall(r'<sheet[^>]*name="([^"]+)"', wb)
    except Exception:
        return result

    for idx, sname in enumerate(sheet_order, start=1):
        rels_path = f"xl/worksheets/_rels/sheet{idx}.xml.rels"
        if rels_path not in names:
            continue
        rels = z.read(rels_path).decode("utf-8", "replace")
        dm = re.search(r'Target="[^"]*?(drawing\d+)\.xml"', rels)
        if not dm:
            continue
        dname = dm.group(1)
        drel_path = f"xl/drawings/_rels/{dname}.xml.rels"
        if drel_path not in names:
            continue
        drel = z.read(drel_path).decode("utf-8", "replace")
        # 逐个 Relationship 解析 Id 和 Target,与属性书写顺序无关
        # (WPS 是 Id 在前,openpyxl 是 Id 在后,不能假设顺序)
        id2media = {}
        for rel in re.findall(r"<Relationship\b[^>]*?/?>", drel):
            rid = re.search(r'Id="([^"]+)"', rel)
            tgt = re.search(r"(media/image\d+\.\w+)", rel)
            if rid and tgt:
                id2media[rid.group(1)] = tgt.group(1)
        try:
            root = ET.fromstring(z.read(f"xl/drawings/{dname}.xml"))
        except Exception:
            continue
        row2img: Dict[int, str] = {}
        for anc in root:
            frm = anc.find("xdr:from", NS)
            blip = anc.find(".//a:blip", NS)
            if frm is None or blip is None:
                continue
            row_el = frm.find("xdr:row", NS)
            if row_el is None:
                continue
            media = id2media.get(blip.get(EMBED))
            arc = f"xl/{media}" if media else None
            if not arc or arc not in names:
                continue
            row = int(row_el.text)
            if row in row2img:
                continue
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=Path(media).suffix or ".png")
            tmp.write(z.read(arc))
            tmp.close()
            row2img[row] = tmp.name
        if row2img:
            result[sname] = row2img
    return result


def _drop_raw_header_rows(df: pd.DataFrame) -> pd.DataFrame:
    """删掉表中间夹的"重复表头行"(单元格值=列名,如 名称栏里又写了"名称")。

    必须在 ffill 之前调用:否则重复表头里的"名称"会被向下填充污染下面所有真实产品。
    判据:一行里有 ≥2 个单元格的值等于它所在列的列名,就判定为重复表头行。
    保留原始索引(不 reset),方便上层按行号对齐图片。
    """
    if not len(df):
        return df
    cols = [str(c).strip() for c in df.columns]

    def _is_header(row) -> bool:
        hits = sum(1 for c, v in zip(cols, row) if str(v).strip() == c and c)
        return hits >= 2

    mask = df.apply(_is_header, axis=1)
    return df[~mask] if mask.any() else df


def parse_all_sheets(
    file_path: str,
    supplier_name: str = None,
    column_override: Optional[Dict[str, str]] = None,
) -> Tuple[pd.DataFrame, Dict[str, str]]:
    """读取 Excel 的所有数据工作表并合并成一个 DataFrame。

    - 表名以"灯"结尾的(吊灯/吸顶灯/壁灯…)，该表所有行的 category 设为表名；
      年份表(2026/2025/2024)等 category 留空。
    - 跳过非数据表(如 WpsReserved_CellImgList)和认不出产品名/价格的表。
    - 浮动图片按 drawing 锚点的行号对齐到具体产品行(仅在行未被丢弃、对齐可靠时附图)。

    Returns:
        (合并后的 DataFrame, {表名: 该表导入情况说明})
    """
    xl = pd.ExcelFile(file_path)
    drawing_images = _extract_drawing_images(file_path)  # {表名: {0基行号: 临时图路径}}
    frames = []
    summary: Dict[str, str] = {}
    for s in xl.sheet_names:
        if "WpsReserved" in str(s) or not str(s).strip():
            continue
        try:
            df, mapping = parse_supplier_quotes(
                file_path,
                supplier_name=supplier_name,
                column_override=column_override,
                sheet_name=s,
                extract_images=False,
            )
        except Exception as e:  # noqa: BLE001 - 单表失败不应中断整批
            summary[s] = f"跳过（解析失败：{e}）"
            continue
        if "product_name" not in mapping.values() or "unit_price" not in mapping.values():
            summary[s] = "跳过（认不出产品名/价格列）"
            continue
        cat = _sheet_to_category(s)
        df = df.copy()
        df["category"] = cat

        # 附图：按行对齐。parse 内部对行做了 dropna(how='all')+reset_index，
        # 这里用同样规则还原"每条记录的原始数据行号",再换算成 sheet 绝对行号查图。
        img_n = 0
        imgmap = drawing_images.get(s)
        if imgmap:
            raw = pd.read_excel(file_path, sheet_name=s, header=None)
            hdr = _find_header_row(raw)
            full = pd.read_excel(file_path, sheet_name=s, header=hdr)
            # 必须和 _read_file 走完全相同的行过滤序列(删重复表头→删空行),
            # 这样存活的原始行号才与 parse 后的 df 一一对应,图片才不会错位。
            full = _drop_raw_header_rows(full)
            orig_rows = list(full.dropna(how="all").index)
            if len(orig_rows) == len(df):
                paths = []
                for i in range(len(df)):
                    sheet_row = hdr + 1 + int(orig_rows[i])
                    p = imgmap.get(sheet_row)
                    paths.append([p] if p else [])
                    if p:
                        img_n += 1
                df["image_paths"] = paths
        frames.append(df)
        note = f"{len(df)} 条" + (f" → {cat}" if cat else "（未分类）")
        if img_n:
            note += f"，{img_n} 张图"
        summary[s] = note
    if not frames:
        raise ValueError("没有可导入的数据工作表")
    combined = pd.concat(frames, ignore_index=True)
    return combined, summary


def _extract_excel_images(file_path: str) -> Dict[int, List[str]]:
    """从 Excel 文件中提取内嵌图片，按数据行号分组。

    🆕 合并单元格处理：
    - 自动检测 Excel 中的合并单元格
    - 同一合并组内的所有行共享图片
    - 例如：产品名称合并了行2-4，行2有图片，则行3、行4也得到该图片

    支持所有 anchor 类型:
    - OneCellAnchor: 图片锚定到一个单元格
    - TwoCellAnchor: 图片锚定在起始和结束单元格之间
    - AbsoluteAnchor: 绝对位置（根据 Y 坐标估算行号）

    行号映射:
    1. 先用 pandas 读取，获取实际数据行数
    2. 根据图片锚点行号，映射到数据行（0-based）
    3. 自动检测表头行数

    如果 openpyxl 提取的图片数量不足，自动回退到 ZIP 解析方式。

    Args:
        file_path: Excel 文件路径

    Returns:
        {数据行号(0-based): [图片保存路径列表]}
    """
    path = Path(file_path)
    if path.suffix.lower() not in [".xlsx", ".xls"]:
        return {}

    try:
        from openpyxl import load_workbook
    except ImportError:
        print("⚠️ openpyxl 未安装，跳过Excel内嵌图片提取")
        return {}

    try:
        # 1. 先用 pandas 读取，确定表头行和数据起始行
        import pandas as pd
        df_raw = pd.read_excel(file_path, header=None)
        # 尝试找表头行：第一行包含常见列名
        header_row = 0
        for r in range(min(3, len(df_raw))):
            row_vals = [str(v).lower() for v in df_raw.iloc[r].values if pd.notna(v)]
            row_text = " ".join(row_vals)
            # 常见列名关键词
            key_terms = ["产品", "型号", "价格", "单价", "尺寸", "材质", "规格",
                        "product", "price", "size", "material", "color", "货号"]
            matches = sum(1 for t in key_terms if t in row_text)
            if matches >= 2:
                header_row = r
                break

        data_start_row = header_row + 2  # 数据从表头下一行开始（Excel行号，1-based）
        print(f"  📍 检测到表头行: {header_row+1}, 数据起始行: {data_start_row}")
        estimated_data_rows = len(df_raw) - data_start_row

        # 2. 用 openpyxl 打开文件，检测合并单元格
        wb = load_workbook(file_path, data_only=True)
        ws = wb.active

        # 检测合并单元格组
        merged_groups = _detect_merged_cell_groups(ws, data_start_row)
        if merged_groups:
            unique_groups = len(set(merged_groups.values()))
            print(f"  🔗 检测到 {len(ws.merged_cells.ranges)} 个合并区域，"
                  f"{unique_groups} 个产品组（含合并行）")

        # 图片保存目录
        img_dir = path.parent / f"{path.stem}_images"
        img_dir.mkdir(exist_ok=True)

        row_images: Dict[int, List[str]] = {}
        total_extracted = 0
        total_skipped = 0

        # 3. 遍历所有图片
        images = list(ws._images)
        print(f"  🖼️ Excel 中检测到 {len(images)} 张图片")

        for i, image in enumerate(images):
            try:
                excel_rows = _get_image_rows(image)

                if not excel_rows:
                    total_skipped += 1
                    continue

                # 保存图片
                img_data = image._data()
                img_ext = image.format.lower() if hasattr(image, 'format') and image.format else 'png'
                img_filename = f"row{excel_rows[0]}_{i}.{img_ext}"
                img_save_path = img_dir / img_filename

                with open(img_save_path, 'wb') as f:
                    f.write(img_data)

                # 将图片分配给所有覆盖的行（处理 TwoCellAnchor 跨行）
                for excel_row in excel_rows:
                    data_row = excel_row - data_start_row
                    if data_row < 0:
                        continue
                    if data_row not in row_images:
                        row_images[data_row] = []
                    row_images[data_row].append(str(img_save_path))
                total_extracted += 1

            except Exception as e:
                total_skipped += 1
                if i < 3:
                    print(f"  ⚠️ 提取图片 {i} 失败: {e}")
                continue

        wb.close()

        # 4. 同时尝试 ZIP 方式，取结果更多的
        print("  🔄 同时尝试 ZIP 解析方式...")
        zip_result = _extract_excel_images_via_zip(file_path, data_start_row, img_dir)
        if zip_result:
            zip_total = sum(len(v) for v in zip_result.values())
            zip_rows = len(zip_result)
            print(f"  📦 ZIP 方式提取: {zip_total} 张图片, {zip_rows} 行")
            if zip_rows > len(row_images) or zip_total > total_extracted:
                print("  ✅ ZIP 方式结果更优，采用 ZIP 结果")
                row_images = zip_result
                total_extracted = zip_total

        # 5. 🆕 合并单元格处理：同一产品组的行共享图片
        if merged_groups:
            row_images = _share_images_across_merged_groups(
                row_images, merged_groups, data_start_row, len(df_raw)
            )
            shared_rows = len(row_images)
            print(f"  🔗 合并单元格共享后: {shared_rows} 行有图片")

        # 6. 🆕 DISPIMG 单元格图片：解析 =DISPIMG("ID_xxx", 1) 公式
        #    WPS/新版Excel 的单元格内嵌图片，openpyxl 不解析
        dispimg_result = _extract_dispimg_images(file_path, data_start_row, img_dir)
        if dispimg_result:
            dispimg_total = sum(len(v) for v in dispimg_result.values())
            dispimg_rows = len(dispimg_result)
            print(f"  📎 DISPIMG 单元格图片: {dispimg_total} 张, {dispimg_rows} 行")
            # 合并到 row_images
            for data_row, img_paths in dispimg_result.items():
                if data_row not in row_images:
                    row_images[data_row] = []
                for p in img_paths:
                    if p not in row_images[data_row]:
                        row_images[data_row].append(p)
            total_extracted += dispimg_total

            # DISPIMG 图片也需要合并单元格共享（如 B37:B38 合并）
            if merged_groups:
                row_images = _share_images_across_merged_groups(
                    row_images, merged_groups, data_start_row, len(df_raw)
                )

        print(f"  ✅ 提取成功: {total_extracted} 张, 跳过: {total_skipped} 张")
        print(f"  覆盖数据行: {len(row_images)} 行 / 共 {estimated_data_rows} 行数据")
        return row_images

    except Exception as e:
        print(f"⚠️ 提取Excel内嵌图片失败: {e}")
        import traceback
        traceback.print_exc()
        return {}


def _get_image_row(image) -> Optional[int]:
    """获取图片所在的 Excel 行号（1-based）"""
    anchor = image.anchor

    if hasattr(anchor, '_from'):
        return anchor._from.row + 1
    if hasattr(anchor, 'row'):
        return anchor.row + 1
    if hasattr(anchor, '_from_cell'):
        return anchor._from_cell.row + 1
    if hasattr(anchor, 'pos'):
        y = anchor.pos.y if hasattr(anchor.pos, 'y') else 0
        return max(1, int(y / (20 * 12700)) + 1)

    return None


def _get_image_end_row(image) -> Optional[int]:
    """获取图片结束的 Excel 行号（1-based），用于 TwoCellAnchor 跨行图片。
    
    如果图片锚点是 TwoCellAnchor（有 to 锚点），返回结束行号；
    否则返回 None（表示不跨行）。
    """
    anchor = image.anchor
    if not hasattr(anchor, 'to') or anchor.to is None:
        return None
    if hasattr(anchor.to, 'row'):
        return anchor.to.row + 1
    return None


def _get_image_rows(image) -> List[int]:
    """获取图片覆盖的所有 Excel 行号（1-based），处理 TwoCellAnchor 跨行。
    
    Returns:
        图片覆盖的行号列表，例如 [107, 108]
    """
    start_row = _get_image_row(image)
    if start_row is None:
        return []
    end_row = _get_image_end_row(image)
    if end_row is None or end_row <= start_row:
        return [start_row]
    return list(range(start_row, end_row + 1))


def _detect_merged_cell_groups(ws, data_start_row: int) -> Dict[int, str]:
    """检测合并单元格，返回 Excel行号 → 产品组ID 的映射。

    原理：
    1. 遍历 Sheet 中所有合并单元格区域
    2. 对于垂直合并（多行合并），将同一区域内的所有行归为同一产品组
    3. 未合并的行单独成组

    例如：
        行2-4 合并（产品A） → 行2,3,4 都属于 "group_2"
        行5-6 合并（产品B） → 行5,6 都属于 "group_5"
        行7 未合并          → 行7 属于 "group_7"

    Args:
        ws: openpyxl worksheet
        data_start_row: 数据起始行（1-based Excel行号）

    Returns:
        {Excel行号: 产品组ID}
    """
    groups: Dict[int, str] = {}

    # 收集所有垂直合并区域
    vertical_merges: List[Tuple[int, int]] = []  # (min_row, max_row)
    for mr in ws.merged_cells.ranges:
        if mr.max_row > mr.min_row and mr.min_row >= data_start_row:
            vertical_merges.append((mr.min_row, mr.max_row))

    # 按起始行排序
    vertical_merges.sort()

    # 为每个合并区域分配组ID
    for min_row, max_row in vertical_merges:
        group_id = f"group_{min_row}"
        for row in range(min_row, max_row + 1):
            if row not in groups:
                groups[row] = group_id

    # 为未合并的行分配独立组ID
    max_row = ws.max_row
    for row in range(data_start_row, max_row + 1):
        if row not in groups:
            groups[row] = f"group_{row}"

    return groups


def _share_images_across_merged_groups(
    row_images: Dict[int, List[str]],
    merged_groups: Dict[int, str],
    data_start_row: int,
    total_rows: int,
) -> Dict[int, List[str]]:
    """将图片在合并单元格组内共享。

    同一产品组内的所有行（data_row）得到相同的图片列表。
    例如：产品A合并了行2-4（data_row 0-2），行2有图片，则行3、行4也得到该图片。

    Args:
        row_images: {data_row: [图片路径]}（0-based）
        merged_groups: {Excel行号: 产品组ID}（1-based）
        data_start_row: 数据起始行（1-based Excel行号）
        total_rows: 总行数

    Returns:
        {data_row: [图片路径]}（0-based），图片已在合并组内共享
    """
    # 收集每个产品组的图片
    group_images: Dict[str, List[str]] = {}
    for data_row, images in row_images.items():
        excel_row = data_row + data_start_row  # 转回 Excel 行号
        group_id = merged_groups.get(excel_row)
        if group_id:
            if group_id not in group_images:
                group_images[group_id] = []
            for img_path in images:
                if img_path not in group_images[group_id]:
                    group_images[group_id].append(img_path)

    # 将组图片分发到组内所有行
    result: Dict[int, List[str]] = {}
    for excel_row in range(data_start_row, total_rows + 1):
        group_id = merged_groups.get(excel_row)
        if group_id and group_id in group_images:
            data_row = excel_row - data_start_row
            result[data_row] = list(group_images[group_id])

    return result


def _extract_dispimg_images(
    file_path: str, data_start_row: int, img_dir: Path
) -> Optional[Dict[int, List[str]]]:
    """提取 WPS/新版Excel 的 DISPIMG 单元格图片。

    DISPIMG 公式格式: =_xlfn.DISPIMG("ID_XXX", 1)
    图片存储在 xl/cellimages.xml 中，通过 ID 匹配。

    Args:
        file_path: Excel 文件路径
        data_start_row: 数据起始行号（1-based）
        img_dir: 图片保存目录

    Returns:
        {数据行号(0-based): [图片路径列表]}
    """
    import zipfile
    import xml.etree.ElementTree as ET
    import re

    try:
        result: Dict[int, List[str]] = {}

        with zipfile.ZipFile(file_path, 'r') as z:
            # 1. 解析 cellimages.xml，建立 ID → 媒体文件 映射
            if 'xl/cellimages.xml' not in z.namelist():
                return None

            cellimages_xml = z.read('xl/cellimages.xml')
            ci_root = ET.fromstring(cellimages_xml)

            # 解析 cellimages.xml.rels
            id_to_media: Dict[str, str] = {}
            if 'xl/_rels/cellimages.xml.rels' in z.namelist():
                rels_xml = z.read('xl/_rels/cellimages.xml.rels')
                rels_root = ET.fromstring(rels_xml)
                for rel in rels_root:
                    rid = rel.get('Id')
                    target = rel.get('Target')
                    if rid and target:
                        media_name = target.split('/')[-1]
                        id_to_media[rid] = media_name

            # 建立 image_name → media_file 映射
            name_to_media: Dict[str, str] = {}
            img_name = None
            for elem in ci_root.iter():
                ctag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag
                if ctag == 'cNvPr':
                    img_name = elem.get('name')
                elif ctag == 'blip':
                    for k, v in elem.attrib.items():
                        if 'embed' in k:
                            rid = v
                            if rid in id_to_media and img_name:
                                name_to_media[img_name] = id_to_media[rid]
                            break

            if not name_to_media:
                return None

            # 2. 用 openpyxl 扫描所有 DISPIMG 公式
            import openpyxl
            wb = openpyxl.load_workbook(file_path)
            ws = wb['产品']

            dispimg_pattern = re.compile(r'DISPIMG\("([^"]+)"')
            img_dir.mkdir(parents=True, exist_ok=True)

            for row in range(data_start_row, ws.max_row + 1):
                for col in range(1, ws.max_column + 1):
                    cell = ws.cell(row, col)
                    if cell.value and isinstance(cell.value, str) and 'DISPIMG' in cell.value:
                        match = dispimg_pattern.search(cell.value)
                        if match:
                            img_id = match.group(1)
                            if img_id in name_to_media:
                                media_name = name_to_media[img_id]
                                media_path = f'xl/media/{media_name}'

                                if media_path in z.namelist():
                                    img_data = z.read(media_path)
                                    safe_name = f'dispimg_row{row}_{img_id}.jpeg'
                                    save_path = img_dir / safe_name
                                    with open(save_path, 'wb') as f:
                                        f.write(img_data)

                                    data_row = row - data_start_row
                                    result[data_row] = [str(save_path)]

            wb.close()

        return result if result else None

    except Exception as e:
        print(f"  ⚠️ DISPIMG 提取失败: {e}")
        return None


def _extract_excel_images_via_zip(
    file_path: str, data_start_row: int, img_dir: Path
) -> Optional[Dict[int, List[str]]]:
    """通过解析 .xlsx ZIP 包来提取图片和行号映射。

    .xlsx 文件本质是 ZIP 包，图片在 xl/media/ 目录，
    图片位置信息在 xl/drawings/drawing*.xml 中。

    Args:
        file_path: Excel 文件路径
        data_start_row: 数据起始行号（1-based）
        img_dir: 图片保存目录

    Returns:
        {数据行号(0-based): [图片路径列表]}
    """
    import zipfile
    import xml.etree.ElementTree as ET

    try:
        with zipfile.ZipFile(file_path, 'r') as z:
            # 列出所有文件
            names = z.namelist()

            # 找 drawing XML 文件
            drawing_files = [n for n in names if n.startswith('xl/drawings/drawing') and n.endswith('.xml')]
            if not drawing_files:
                print("  ℹ️ ZIP 中未找到 drawing XML 文件")
                return None

            # 解析命名空间
            ns = {
                'xdr': 'http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing',
                'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
            }

            row_images: Dict[int, List[str]] = {}
            img_count = 0

            for drawing_file in drawing_files:
                try:
                    xml_content = z.read(drawing_file)
                    root = ET.fromstring(xml_content)

                    # 解析所有图片锚点
                    for anchor_elem in root.iter():
                        tag = anchor_elem.tag.split('}')[-1] if '}' in anchor_elem.tag else anchor_elem.tag

                        if tag in ('oneCellAnchor', 'twoCellAnchor'):
                            # 获取行号
                            from_elem = anchor_elem.find('.//xdr:from', ns)
                            if from_elem is not None:
                                row_elem = from_elem.find('xdr:row', ns)
                                if row_elem is not None and row_elem.text:
                                    excel_row = int(row_elem.text) + 1  # 1-based
                                    data_row = excel_row - data_start_row

                                    if data_row >= 0:
                                        # 获取图片引用
                                        pic = anchor_elem.find('.//xdr:pic', ns)
                                        if pic is not None:
                                            blip = pic.find('.//a:blip', ns)
                                            if blip is not None:
                                                embed = blip.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed')
                                                if embed:
                                                    # 从关系文件中获取图片路径
                                                    rels_file = drawing_file.replace('.xml', '.xml.rels').replace('xl/drawings/', 'xl/drawings/_rels/')
                                                    if rels_file in names:
                                                        rels_xml = z.read(rels_file)
                                                        rels_root = ET.fromstring(rels_xml)
                                                        for rel in rels_root:
                                                            if rel.get('Id') == embed:
                                                                target = rel.get('Target')
                                                                if target:
                                                                    # 构建图片在 ZIP 中的路径
                                                                    media_path = f"xl/drawings/{target}"
                                                                    if media_path in names:
                                                                        img_data = z.read(media_path)
                                                                        ext = Path(target).suffix or '.png'
                                                                        img_filename = f"row{excel_row}_{img_count}{ext}"
                                                                        img_save_path = img_dir / img_filename
                                                                        with open(img_save_path, 'wb') as f:
                                                                            f.write(img_data)
                                                                        if data_row not in row_images:
                                                                            row_images[data_row] = []
                                                                        row_images[data_row].append(str(img_save_path))
                                                                        img_count += 1
                except Exception as e:
                    print(f"  ⚠️ 解析 {drawing_file} 失败: {e}")
                    continue

            print(f"  📦 ZIP 方式提取: {img_count} 张图片, {len(row_images)} 行")
            return row_images if row_images else None

    except Exception as e:
        print(f"  ⚠️ ZIP 提取失败: {e}")
        return None


def _map_images_to_rows(
    df: pd.DataFrame, row_images: Dict[int, List[str]], total_rows: int
) -> List[List[str]]:
    """将按行号分组的图片映射到 DataFrame 的每一行。

    Args:
        df: 数据DataFrame
        row_images: {行号: [图片路径列表]}
        total_rows: 总行数

    Returns:
        [[图片路径列表], ...] 与 DataFrame 行一一对应
    """
    result = []
    for i in range(total_rows):
        result.append(row_images.get(i, []))
    return result


def _score_header_row(values) -> int:
    """给一行单元格打"像表头"的分（精确命中别名记2分，子串命中记1分）。

    精确匹配必须比子串匹配权重高：报价表常见"两行表头"——第一行是
    "产品信息/价格信息"这类分组大标题（只能靠子串沾边），第二行才是
    "名称/规格/单价"真表头（精确命中别名）。若两种匹配同分，先出现的
    分组标题行会被误选为表头，把真表头挤成脏数据行。
    """
    exact_fields = set()
    fuzzy_fields = set()
    for cell in values:
        s = str(cell).strip()
        if not s or s.lower() == "nan":
            continue
        # 先在全部字段里找精确命中(否则"带光源价"会被 spec 的"光源"子串截胡,
        # 永远轮不到 unit_price 的精确别名"带光源价")
        exact_hit = None
        for std, aliases in SUPPLIER_COLUMN_PATTERNS.items():
            if any(a == s for a in aliases):
                exact_hit = std
                break
        if exact_hit:
            exact_fields.add(exact_hit)
            continue
        for std, aliases in SUPPLIER_COLUMN_PATTERNS.items():
            if any(a in s or s in a for a in aliases):
                fuzzy_fields.add(std)
                break
    return len(exact_fields) * 2 + len(fuzzy_fields - exact_fields)


def _find_header_row(raw_df: pd.DataFrame, max_scan: int = 15, min_score: int = 2) -> int:
    """扫描前若干行，找出最像表头的那一行的行号。

    很多供应商报价表第一行是公司抬头/地址/声明等说明文字，真正的列标题在下面几行。
    这里按"一行能匹配到多少个已知字段"打分，取分最高的行作为表头；都很低则回退到第0行。
    """
    best_idx, best_score = 0, 0
    for i in range(min(max_scan, len(raw_df))):
        score = _score_header_row(raw_df.iloc[i].tolist())
        if score > best_score:
            best_score, best_idx = score, i
    return best_idx if best_score >= min_score else 0


def _read_file(file_path: str, sheet_name=None) -> pd.DataFrame:
    """读取 Excel / CSV / PDF 文件，自动处理表头（含"表头不在第一行"的情况）

    sheet_name=None 时读第一个工作表；指定工作表名则读该表（用于多 sheet 批量导入）。
    """
    path = Path(file_path)
    suffix = path.suffix.lower()
    sheet = 0 if sheet_name is None else sheet_name

    if suffix in [".xlsx", ".xls"]:
        raw = pd.read_excel(file_path, sheet_name=sheet, header=None)
        hdr = _find_header_row(raw)
        if hdr > 0:
            print(f"  📍 检测到真正的表头在第 {hdr + 1} 行（上方 {hdr} 行是抬头/说明，已跳过）")
        df = pd.read_excel(file_path, sheet_name=sheet, header=hdr)
        df = _drop_raw_header_rows(df)  # 删表中间夹的重复表头(必须在 ffill 前)
        df = df.dropna(how="all").dropna(axis=1, how="all")
        # 删行后索引会出现空缺，下游有按行号取值的逻辑(图片列)，必须重置成连续索引
        return df.reset_index(drop=True)
    elif suffix == ".csv":
        # 编码级联:老版Excel/WPS另存的CSV基本都是GBK,直接utf-8读会崩
        encoding = None
        for enc in ("utf-8-sig", "gbk", "gb18030"):
            try:
                raw = pd.read_csv(file_path, header=None, encoding=enc)
                encoding = enc
                break
            except (UnicodeDecodeError, UnicodeError):
                continue
        if encoding is None:
            raise ValueError(f"无法识别CSV文件编码(尝试过utf-8/gbk/gb18030): {file_path}")
        hdr = _find_header_row(raw)
        if hdr > 0:
            print(f"  📍 检测到真正的表头在第 {hdr + 1} 行（上方 {hdr} 行是抬头/说明，已跳过）")
        df = pd.read_csv(file_path, header=hdr, encoding=encoding)
        return _drop_raw_header_rows(df).reset_index(drop=True)
    elif suffix == ".pdf":
        return _read_pdf(file_path)
    else:
        raise ValueError(f"不支持的文件格式: {suffix}，请使用 .xlsx/.xls/.csv/.pdf")


def _read_pdf(file_path: str) -> pd.DataFrame:
    """读取PDF中的表格数据 — 4种策略级联尝试

    策略：
    1. pdfplumber 提取表格
    2. pdfplumber 提取纯文本 → 智能解析
    3. PyPDF2 提取文本
    4. OCR 识别
    """
    errors = []

    # 策略1: pdfplumber 表格提取
    try:
        import pdfplumber
        all_tables = []
        with pdfplumber.open(file_path) as pdf:
            for page in pdf.pages:
                tables = page.extract_tables()
                for table in tables:
                    if table and len(table) > 1:
                        df = pd.DataFrame(table[1:], columns=table[0])
                        all_tables.append(df)
        if all_tables:
            if len(all_tables) == 1:
                print(f"📄 pdfplumber表格提取: {len(all_tables[0])}行")
                return all_tables[0]
            all_tables.sort(key=lambda df: len(df), reverse=True)
            print(f"📄 pdfplumber表格提取: {len(all_tables[0])}行 (共{len(all_tables)}个表格)")
            return all_tables[0]
    except Exception as e:
        errors.append(f"表格提取: {e}")

    # 策略2: pdfplumber 纯文本提取
    try:
        import pdfplumber
        all_text = ""
        with pdfplumber.open(file_path) as pdf:
            for page in pdf.pages:
                text = page.extract_text()
                if text:
                    all_text += text + "\n"
        if all_text.strip():
            df = _text_to_dataframe(all_text.strip())
            if df is not None and len(df) > 0:
                print(f"📄 pdfplumber文本解析: {len(df)}行")
                return df
    except Exception as e:
        errors.append(f"文本提取: {e}")

    # 策略3: PyPDF2 文本提取
    try:
        from PyPDF2 import PdfReader
        reader = PdfReader(file_path)
        all_text = ""
        for page in reader.pages:
            text = page.extract_text()
            if text:
                all_text += text + "\n"
        if all_text.strip():
            df = _text_to_dataframe(all_text.strip())
            if df is not None and len(df) > 0:
                print(f"📄 PyPDF2文本解析: {len(df)}行")
                return df
    except Exception as e:
        errors.append(f"PyPDF2: {e}")

    # 策略4: OCR 识别
    try:
        from pdf2image import convert_from_path
        import pytesseract
        images = convert_from_path(file_path, dpi=200)
        all_text = ""
        for img in images:
            text = pytesseract.image_to_string(img, lang="chi_sim+eng")
            if text:
                all_text += text + "\n"
        if all_text.strip():
            df = _text_to_dataframe(all_text.strip())
            if df is not None and len(df) > 0:
                print(f"📄 OCR识别: {len(df)}行")
                return df
    except Exception as e:
        errors.append(f"OCR: {e}")

    # 全部失败
    error_detail = " | ".join(errors) if errors else "未知错误"
    raise ValueError(
        f"PDF解析失败，4种方法均未成功：\n"
        f"{error_detail}\n\n"
        f"💡 建议：\n"
        f"1. 确认PDF含文字而非扫描图\n"
        f"2. 扫描件需安装: brew install tesseract tesseract-lang\n"
        f"3. 或转成 Excel 格式后上传"
    )


def _text_to_dataframe(text: str) -> Optional[pd.DataFrame]:
    """将文本解析为DataFrame，支持tab/逗号/空格分隔"""
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    if len(lines) < 2:
        return None

    first = lines[0]
    if "\t" in first:
        sep = "\t"
    elif "," in first:
        sep = ","
    elif "|" in first:
        sep = "|"
    else:
        sep = r"\s{2,}"

    rows = []
    for line in lines:
        if sep == r"\s{2,}":
            parts = [p.strip() for p in line.split("  ") if p.strip()]
        else:
            parts = [p.strip() for p in line.split(sep)]
        if parts:
            rows.append(parts)

    if len(rows) < 2:
        return None

    header = rows[0]
    max_cols = len(header)
    aligned = []
    for row in rows[1:]:
        if len(row) < max_cols:
            row = row + [""] * (max_cols - len(row))
        elif len(row) > max_cols:
            row = row[:max_cols]
        aligned.append(row)

    return pd.DataFrame(aligned, columns=header)


def _match_images(product_name: str, img_mapping: Dict[str, str]) -> List[str]:
    """模糊匹配图片文件名到产品名"""
    if not product_name or pd.isna(product_name):
        return []
    name = str(product_name).lower().strip()
    matched = []
    for img_key, img_path in img_mapping.items():
        if name in img_key.lower() or img_key.lower() in name:
            matched.append(img_path)
    return matched


def get_preview(file_path: str, n: int = 5) -> pd.DataFrame:
    """预览报价文件的前N行"""
    df, _ = parse_supplier_quotes(file_path)
    preview_cols = [c for c in [
        "product_name", "product_code", "dimensions", "material",
        "style", "unit_price", "includes_light_source", "min_qty", "image_paths",
    ] if c in df.columns]
    return df[preview_cols].head(n)