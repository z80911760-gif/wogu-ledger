"""测试匹配器"""

from src.matcher.text_matcher import TextMatcher


def test_text_matcher_similarity():
    """测试文本相似度"""
    matcher = TextMatcher()

    # 完全匹配
    assert matcher.similarity("北欧吊灯", "北欧吊灯") == 1.0

    # 部分匹配
    score = matcher.similarity("北欧吊灯60cm", "北欧吊灯")
    assert score > 0.5

    # 不相关
    score = matcher.similarity("北欧吊灯", "工业风壁灯")
    assert score < 0.5

    # 空文本
    assert matcher.similarity("", "测试") == 0.0


def test_text_matcher_best():
    """测试最佳匹配"""
    matcher = TextMatcher()

    candidates = ["北欧吊灯60cm", "工业风壁灯", "现代吸顶灯"]
    idx, score = matcher.match_best("北欧吊灯", candidates)
    assert idx == 0
    assert score > 0.5


def test_image_matcher_import():
    """测试图片匹配器导入"""
    import importlib
    try:
        importlib.import_module('src.matcher.image_matcher')
    except ImportError:
        import pytest
        pytest.skip("sentence-transformers 或 faiss 未安装")


def test_image_matcher_real_usage():
    """实际加载模型并跑一次完整流程（建索引+搜索）

    只测 import 测不出问题：faiss 和 sentence-transformers 各自绑定的
    OpenMP 运行时如果加载顺序不对，会在模型加载这一步直接段错误崩掉整个
    进程（不是 Python 异常，try/except 拦不住，之前这个 bug 一直没被发现
    正是因为这里只测了 import）。这个测试比较慢（要加载CLIP模型），
    但这是图片匹配能不能用的唯一真实信号。
    """
    import pytest
    try:
        from src.matcher.image_matcher import ImageMatcher
    except ImportError:
        pytest.skip("sentence-transformers 或 faiss 未安装")

    matcher = ImageMatcher()
    images = ["test_data/image54.jpeg", "test_data/image62.jpeg"]
    count = matcher.add_images(images)
    assert count == 2

    results = matcher.search(images[0], top_k=1)
    assert results, "搜索应返回结果"
    assert results[0][0] == images[0]
    assert results[0][1] > 0.99, "自己搜自己，相似度应接近1.0"