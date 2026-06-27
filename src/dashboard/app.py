"""渥古灯饰智能财务系统 — 主入口"""

import streamlit as st
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.db import init_db, get_session
from src.models import Supplier, SupplierQuote, ShopSku, Order, Product
from src.dashboard.pages import (
    render_home,
    render_import,
    render_products,
    render_matching,
    render_shop_sku,
    render_price_comparison,
    render_profit,
    render_alerts,
    render_daily_report,
)

# ── 页面配置 ─────────────────────────────────────
st.set_page_config(
    page_title="渥古灯饰 · 智能财务系统",
    page_icon="💡",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── 全局 CSS ─────────────────────────────────────
st.markdown("""
<style>
/* ── 字体和基础 ── */
html, body, [class*="css"] {
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB",
                 "Microsoft YaHei", "Helvetica Neue", Helvetica, Arial, sans-serif;
}
/* ── 隐藏 Streamlit 自动从 pages/ 目录生成的多页面导航
       (因为侧边栏底部已经有我们自己的中文导航,自动那套是英文文件名,会重复且难看) ── */
[data-testid="stSidebarNav"] { display: none !important; }
section[data-testid="stSidebar"] div.st-emotion-cache-79elbk { display: none !important; }
/* 顶部部署/汉堡菜单按钮也隐藏,内部使用不需要 */
[data-testid="stToolbar"] { display: none !important; }
header[data-testid="stHeader"] { background: transparent; height: 0; }
#MainMenu { visibility: hidden; }
footer { visibility: hidden; }
/* ── 侧边栏 ── */
[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #1a1a2e 0%, #16213e 100%);
}
[data-testid="stSidebar"] .stRadio label {
    color: #e0e0e0 !important;
    padding: 8px 12px;
    border-radius: 8px;
    transition: all 0.2s;
}
[data-testid="stSidebar"] .stRadio label:hover {
    background: rgba(255,255,255,0.08);
}
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p {
    color: #a0a0a0 !important;
}
/* ── 指标卡片 ── */
.metric-card {
    background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
    border-radius: 16px;
    padding: 20px;
    color: white;
    margin-bottom: 12px;
}
.metric-card.green { background: linear-gradient(135deg, #11998e 0%, #38ef7d 100%); }
.metric-card.orange { background: linear-gradient(135deg, #f2994a 0%, #f2c94c 100%); }
.metric-card.red { background: linear-gradient(135deg, #eb5757 0%, #f2994a 100%); }
.metric-card .value { font-size: 28px; font-weight: 700; }
.metric-card .label { font-size: 13px; opacity: 0.85; margin-top: 4px; }
/* ── 卡片 ── */
.card {
    background: white;
    border-radius: 12px;
    padding: 20px;
    box-shadow: 0 2px 12px rgba(0,0,0,0.06);
    margin-bottom: 16px;
    border: 1px solid #f0f0f0;
}
.card-title {
    font-size: 16px;
    font-weight: 600;
    color: #1a1a2e;
    margin-bottom: 12px;
}
/* ── 产品卡片 ── */
.product-card {
    border: 1px solid #e8e8e8;
    border-radius: 12px;
    overflow: hidden;
    margin-bottom: 16px;
    background: #fff;
    box-shadow: 0 2px 8px rgba(0,0,0,0.06);
    transition: all 0.2s;
}
.product-card:hover {
    box-shadow: 0 8px 24px rgba(0,0,0,0.12);
    transform: translateY(-2px);
}
.product-card .img-box {
    width: 100%;
    height: 220px;
    overflow: hidden;
    background: #f7f7f8;
    display: flex;
    align-items: center;
    justify-content: center;
}
.product-card .img-box img {
    width: 100%;
    height: 100%;
    object-fit: cover;
}
.product-card .info { padding: 14px 16px; }
.product-card .info .name {
    font-weight: 600;
    font-size: 14px;
    color: #1a1a2e;
    line-height: 1.4;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    margin-bottom: 8px;
}
.product-card .info .meta {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
    margin-bottom: 8px;
}
.product-card .info .meta .tag {
    background: #f0f0f5;
    padding: 3px 10px;
    border-radius: 6px;
    font-size: 11px;
    color: #666;
}
.product-card .info .price {
    color: #e53e3e;
    font-weight: 700;
    font-size: 22px;
}
.product-card .info .price .unit {
    font-size: 13px;
    font-weight: 400;
    color: #999;
}
/* ── 按钮 ── */
.stButton > button {
    border-radius: 8px;
    font-weight: 500;
}
/* ── 指标项 ── */
[data-testid="stMetric"] {
    background: white;
    border-radius: 12px;
    padding: 16px;
    box-shadow: 0 1px 4px rgba(0,0,0,0.04);
    border: 1px solid #f0f0f0;
}
/* ── 表格 ── */
[data-testid="stDataFrame"] {
    border-radius: 8px;
    overflow: hidden;
}
/* ── 进度条 ── */
.stProgress > div > div {
    background: linear-gradient(90deg, #667eea, #764ba2);
}
/* ── 标题 ── */
h1 { color: #1a1a2e; font-weight: 700; }
h2 { color: #1a1a2e; font-weight: 600; }
h3 { color: #333; font-weight: 600; }
</style>
""", unsafe_allow_html=True)

# ── 初始化数据库 ─────────────────────────────────
init_db()
session = get_session()


# ── 侧边栏 ───────────────────────────────────────
def refresh_counts():
    return {
        "suppliers": session.query(Supplier).count(),
        "quotes": session.query(SupplierQuote).count(),
        "products": session.query(Product).count(),
        "skus": session.query(ShopSku).count(),
        "orders": session.query(Order).count(),
    }

counts = refresh_counts()

with st.sidebar:
    st.markdown("""
    <div style="padding: 10px 0 20px 0;">
        <div style="font-size: 28px; font-weight: 700; color: white; margin-bottom: 4px;">💡 渥古灯饰</div>
        <div style="font-size: 13px; color: #8899aa;">智能财务系统 v2.0</div>
    </div>
    """, unsafe_allow_html=True)

    page = st.radio(
        "",
        [
            "🏠 首页概览",
            "📤 数据导入",
            "📦 产品总库",
            "🔄 智能匹配",
            "🛒 店铺SKU",
            "💰 比价分析",
            "📊 利润核算",
            "⚠️ 预警中心",
            "📋 每日报告",
        ],
        label_visibility="collapsed",
    )

    st.divider()

    # 数据统计
    st.markdown(f"""
    <div class="metric-card">
        <div class="value">{counts['products']}</div>
        <div class="label">📦 统一产品</div>
    </div>
    """, unsafe_allow_html=True)
    st.markdown(f"""
    <div class="metric-card green">
        <div class="value">{counts['quotes']}</div>
        <div class="label">🏭 供应商报价</div>
    </div>
    """, unsafe_allow_html=True)
    st.markdown(f"""
    <div class="metric-card orange">
        <div class="value">{counts['skus']}</div>
        <div class="label">🛒 店铺SKU</div>
    </div>
    """, unsafe_allow_html=True)
    st.markdown(f"""
    <div class="metric-card red">
        <div class="value">{counts['orders']}</div>
        <div class="label">📋 订单</div>
    </div>
    """, unsafe_allow_html=True)


# ── 页面路由 ─────────────────────────────────────

page_map = {
    "🏠 首页概览": render_home,
    "📤 数据导入": render_import,
    "📦 产品总库": render_products,
    "🔄 智能匹配": render_matching,
    "🛒 店铺SKU": render_shop_sku,
    "💰 比价分析": render_price_comparison,
    "📊 利润核算": render_profit,
    "⚠️ 预警中心": render_alerts,
    "📋 每日报告": render_daily_report,
}

render_fn = page_map.get(page)
if render_fn:
    render_fn(session)

session.close()