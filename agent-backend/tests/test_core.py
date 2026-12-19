"""不依赖数据库、网络和向量库的纯逻辑单元测试。"""
from app.docproc import chunk_text, clean_text, token_estimate, tokenize_for_bm25
from app.llm import _hash_embed
from app.security import hash_password, verify_password


def test_clean_removes_page_number_and_blank_lines():
    raw = "第一条 内容。\n\n\n\n第 3 页\n第二条 更多内容。"
    cleaned = clean_text(raw)
    assert "第 3 页" not in cleaned
    assert "\n\n\n" not in cleaned
    assert "第一条" in cleaned and "第二条" in cleaned


def test_chunk_produces_non_empty_pieces():
    text = "# 标题\n\n" + "这是一段用于测试分块的制度正文。" * 80
    chunks = chunk_text(text, size=300, overlap=50)
    assert len(chunks) >= 2
    assert all(len(c) >= 15 for c in chunks)
    # 标题应被带入分块上下文
    assert any("【标题】" in c for c in chunks)


def test_tokenize_contains_chinese_bigrams():
    tokens = tokenize_for_bm25("年休假天数")
    assert "年" in tokens
    assert "年休" in tokens  # 中文 bigram


def test_hash_embedding_normalized_and_stable():
    v1 = _hash_embed("出差住宿报销标准", 256)
    v2 = _hash_embed("出差住宿报销标准", 256)
    v3 = _hash_embed("完全不同的内容期权股票", 256)
    assert len(v1) == 256
    assert abs(sum(x * x for x in v1) - 1.0) < 1e-6
    assert v1 == v2
    # 词面相似文本的余弦应高于无关文本
    def cos(a, b):
        return sum(x * y for x, y in zip(a, b))

    assert cos(v1, v2) > cos(v1, v3)


def test_password_hash_roundtrip():
    h = hash_password("secret123")
    assert h != "secret123"
    assert verify_password("secret123", h)
    assert not verify_password("wrong", h)


def test_token_estimate_positive():
    assert token_estimate("年假5天") >= 3
