"""渥古灯饰智能财务系统 — CLI入口"""

import click

from src.db import init_db, get_session
from src.models import Supplier, SupplierQuote
from src.services.import_service import (
    find_or_create_supplier,
    save_supplier_quotes,
    save_taobao_orders,
)


@click.group()
def cli():
    """渥古灯饰智能财务系统"""
    pass


@cli.command()
def init():
    """初始化数据库（创建所有表）"""
    engine = init_db()
    click.echo(f"✅ 数据库初始化成功，引擎: {engine.url}")


@cli.command("import")
@click.option("--type", "source_type", required=True,
              type=click.Choice(["taobao", "supplier"]),
              help="数据来源类型")
@click.option("--file", "file_path", required=True,
              type=click.Path(exists=True),
              help="要导入的文件路径")
@click.option("--images", "image_folder", default=None,
              type=click.Path(exists=True),
              help="产品图片文件夹路径（供应商导入时使用）")
@click.option("--supplier", "supplier_name", default=None,
              help="供应商名称（供应商导入时使用）")
@click.option("--light-source-cost", "light_source_cost", default=None, type=float,
              help="不含光源的报价，补充光源单价（每件，供应商导入时使用）")
@click.option("--preview", is_flag=True, default=False,
              help="仅预览解析结果，不写入数据库")
def import_data(source_type: str, file_path: str, image_folder: str,
                supplier_name: str, light_source_cost: float, preview: bool):
    """导入数据：淘宝订单或供应商报价"""
    if source_type == "taobao":
        from src.ingest.taobao_parser import parse_taobao_orders
        df, mapping = parse_taobao_orders(file_path)
        click.echo(f"📊 解析到 {len(df)} 条淘宝订单")
    else:
        from src.ingest.supplier_parser import parse_supplier_quotes
        df, mapping = parse_supplier_quotes(
            file_path, supplier_name=supplier_name, image_folder=image_folder
        )
        click.echo(f"📊 解析到 {len(df)} 条供应商报价")

    click.echo(f"列名映射: {mapping}")
    click.echo(f"数据列: {list(df.columns)}")

    if preview:
        click.echo("\n--- 数据预览 ---")
        click.echo(df.head().to_string())
        return

    init_db()
    session = get_session()
    try:
        if source_type == "taobao":
            order_count, sku_count = save_taobao_orders(session, df)
            click.echo(f"✅ 已导入 {order_count} 条订单（新建 {sku_count} 个店铺SKU）")
        else:
            if not supplier_name:
                raise click.UsageError("供应商导入需要 --supplier 指定供应商名称")
            supplier = find_or_create_supplier(session, supplier_name)
            quote_count, image_count, missing_light_cost, skipped = save_supplier_quotes(
                session, supplier, df, light_source_cost=light_source_cost
            )
            click.echo(f"✅ 已导入 {quote_count} 条报价到「{supplier_name}」（关联图片 {image_count} 张）")
            if missing_light_cost:
                click.echo(f"⚠️ 其中 {missing_light_cost} 条报价不含光源但未指定 --light-source-cost，需到看板手动补填光源单价")
            if skipped:
                click.echo(f"⚠️ {len(skipped)} 行价格无法识别，未入库（请在表格里补上数字价格后重新导入）:")
                for s in skipped[:10]:
                    click.echo(f"   - {s['name']}: {s['reason']}")
    finally:
        session.close()


@cli.command()
@click.option("--sku-id", type=int, required=True,
              help="要匹配的SKU ID")
def match(sku_id: int):
    """对指定SKU执行图片+文本混合匹配，关联到统一产品库"""
    from src.matcher.match_workflow import MatchWorkflow

    init_db()
    session = get_session()
    try:
        click.echo(f"🔍 正在匹配 SKU {sku_id}...")
        workflow = MatchWorkflow(session)
        result = workflow.match_sku_to_product(sku_id)
        if result.target_product_id:
            click.echo(
                f"✅ 匹配到产品「{result.target_product_name}」"
                f"(置信度 {result.confidence:.2f}, 方法={result.method})"
            )
        else:
            click.echo("⚠️ 未找到匹配的产品，置信度过低，需要人工确认或等待新产品创建")
    finally:
        session.close()


@cli.command()
@click.option("--date", "date_str", type=str, default=None,
              help="报告日期，格式YYYY-MM-DD，默认今天")
def report(date_str: str):
    """生成财务日报：自动匹配 + 费用分摊 + 利润计算 + 预警"""
    from datetime import date as dt_date
    from src.orchestrator.daily_job import format_report, run_daily_job

    report_date = dt_date.fromisoformat(date_str) if date_str else dt_date.today()
    click.echo(f"📊 生成 {report_date} 财务报告...")
    daily_report = run_daily_job(db_path="wogu_ledger.db", target_date=report_date)
    click.echo(format_report(daily_report))


@cli.command("add-image")
@click.option("--supplier", "supplier_name", required=True,
              help="供应商名称")
@click.option("--image", "image_path", required=True,
              type=click.Path(exists=True),
              help="产品图片路径")
@click.option("--product", "product_name", required=True,
              help="产品名称")
def add_image(supplier_name: str, image_path: str, product_name: str):
    """为供应商产品添加图片"""
    from src.ingest.image_handler import ImageHandler
    handler = ImageHandler()
    dest = handler.add_image(image_path, supplier_name, product_name)
    click.echo(f"✅ 图片已保存: {dest}")


# ── 供应商管理 ────────────────────────────────────────
@cli.group()
def supplier():
    """供应商管理"""
    pass


@supplier.command("add")
@click.option("--name", "company_name", required=True, help="供应商公司全称")
@click.option("--code", "short_code", required=True, help="供应商简称（唯一标识）")
@click.option("--contact", default=None, help="联系人")
@click.option("--phone", default=None, help="联系电话")
@click.option("--address", default=None, help="地址")
@click.option("--notes", default=None, help="备注")
def supplier_add(company_name, short_code, contact, phone, address, notes):
    """添加供应商"""
    init_db()
    session = get_session()

    try:
        new_supplier = Supplier(
            name=company_name,
            short_code=short_code,
            contact=contact,
            phone=phone,
            address=address,
            notes=notes,
        )
        session.add(new_supplier)
        session.commit()
        click.echo(f"✅ 供应商已添加: {company_name} ({short_code})")
    except Exception as e:
        session.rollback()
        click.echo(f"❌ 添加失败: {e}")
        raise
    finally:
        session.close()


@supplier.command("list")
def supplier_list():
    """列出所有供应商"""
    init_db()
    session = get_session()

    try:
        from sqlalchemy import func

        suppliers = session.query(
            Supplier,
            func.count(SupplierQuote.id).label("quote_count")
        ).outerjoin(SupplierQuote).group_by(Supplier.id).all()

        if not suppliers:
            click.echo("暂无供应商")
            return

        click.echo(f"\n{'简称':<12} {'公司全称':<30} {'报价数':<8} {'联系人':<10}")
        click.echo("-" * 70)
        for s, count in suppliers:
            click.echo(f"{s.short_code:<12} {s.name:<30} {count:<8} {s.contact or '-':<10}")
    finally:
        session.close()


@supplier.command("import")
@click.option("--code", "short_code", required=True, help="供应商简称")
@click.option("--file", "file_path", required=True, type=click.Path(exists=True), help="报价表路径")
@click.option("--images", "image_folder", default=None, type=click.Path(exists=True), help="产品图片文件夹路径")
@click.option("--light-source-cost", "light_source_cost", default=None, type=float,
              help="不含光源的报价，补充光源单价（每件）")
def supplier_import(short_code, file_path, image_folder, light_source_cost):
    """导入供应商报价表"""
    from src.ingest.supplier_parser import parse_supplier_quotes

    init_db()
    session = get_session()

    try:
        existing_supplier = session.query(Supplier).filter_by(short_code=short_code).first()
        if not existing_supplier:
            click.echo(f"❌ 供应商 '{short_code}' 不存在，请先 add")
            return

        df, mapping = parse_supplier_quotes(
            file_path, supplier_name=existing_supplier.name, image_folder=image_folder
        )
        quote_count, image_count, missing_light_cost, skipped = save_supplier_quotes(
            session, existing_supplier, df, light_source_cost=light_source_cost
        )
        click.echo(f"✅ 已导入 {quote_count} 条报价到 {existing_supplier.name}（关联图片 {image_count} 张）")
        if missing_light_cost:
            click.echo(f"⚠️ 其中 {missing_light_cost} 条报价不含光源但未指定 --light-source-cost，需到看板手动补填光源单价")
        if skipped:
            click.echo(f"⚠️ {len(skipped)} 行价格无法识别，未入库（请在表格里补上数字价格后重新导入）:")
            for s in skipped[:10]:
                click.echo(f"   - {s['name']}: {s['reason']}")
    except Exception as e:
        session.rollback()
        click.echo(f"❌ 导入失败: {e}")
        raise
    finally:
        session.close()


if __name__ == "__main__":
    cli()
