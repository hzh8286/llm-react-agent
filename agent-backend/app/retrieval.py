"""混合检索：Chroma 向量召回 + BM25 关键词召回，加权融合，可选 Rerank。

权限：Chroma 元数据中带 allowed_dept，检索时按 知识库 + 部门 过滤；
知识库访问权限在路由层先用 security.can_access_kb 校验。
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import DATA_DIR, settings
from .docproc import tokenize_for_bm25
from .llm import embed_texts, rerank
from .models import Chunk

_chroma_client = None
_collection = None


def get_collection():
    global _chroma_client, _collection
    if _collection is None:
        import chromadb

        _chroma_client = chromadb.PersistentClient(path=str(DATA_DIR / "chroma"))
        _collection = _chroma_client.get_or_create_collection(
            name="kb_chunks", metadata={"hnsw:space": "cosine"}
        )
    return _collection


def upsert_chunks(ids: list[str], embeddings: list[list[float]], documents: list[str], metadatas: list[dict]):
    col = get_collection()
    col.upsert(ids=ids, embeddings=embeddings, documents=documents, metadatas=metadatas)


def delete_document_vectors(doc_id: int):
    try:
        get_collection().delete(where={"doc_id": doc_id})
    except Exception:  # noqa: BLE001  首次删除时集合可能为空
        pass


def _vector_search(kb_id: int, dept: str, query_embedding: list[float], top_k: int) -> dict[int, dict]:
    col = get_collection()
    where = {
        "$and": [
            {"kb_id": kb_id},
            {"$or": [{"allowed_dept": ""}, {"allowed_dept": dept}]},
        ]
    }
    res = col.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        where=where,
        include=["documents", "metadatas", "distances"],
    )
    out: dict[int, dict] = {}
    ids = (res.get("ids") or [[]])[0]
    docs = (res.get("documents") or [[]])[0]
    metas = (res.get("metadatas") or [[]])[0]
    dists = (res.get("distances") or [[]])[0]
    for cid, content, meta, dist in zip(ids, docs, metas, dists):
        try:
            chunk_id = int(cid)
        except ValueError:
            continue
        # cosine distance -> similarity
        vec_sim = max(0.0, 1.0 - float(dist))
        out[chunk_id] = {
            "chunk_id": chunk_id,
            "content": content,
            "doc_id": (meta or {}).get("doc_id"),
            "filename": (meta or {}).get("filename", ""),
            "chunk_index": (meta or {}).get("chunk_index", 0),
            "allowed_dept": (meta or {}).get("allowed_dept", ""),
            "vec_sim": vec_sim,
            "bm25": 0.0,
        }
    return out


async def _bm25_search(db: AsyncSession, kb_id: int, query: str) -> dict[int, float]:
    rows = (await db.execute(select(Chunk).where(Chunk.kb_id == kb_id))).scalars().all()
    if not rows:
        return {}
    from rank_bm25 import BM25Okapi

    corpus_tokens = [tokenize_for_bm25(c.content) for c in rows]
    bm25 = BM25Okapi(corpus_tokens)
    scores = bm25.get_scores(tokenize_for_bm25(query))
    return {c.id: float(s) for c, s in zip(rows, scores) if s > 0}


async def hybrid_retrieve(
    db: AsyncSession, kb_id: int, dept: str, query: str, top_k: int | None = None
) -> list[dict]:
    """返回按融合分排序的片段；低于阈值返回空列表（调用方走兜底）。"""
    k = top_k or settings.RETRIEVAL_TOP_K
    query_emb = (await embed_texts([query]))[0]

    # 向量召回放大候选池，再与 BM25 融合
    candidates = _vector_search(kb_id, dept, query_emb, k * 2)
    bm25_scores = await _bm25_search(db, kb_id, query)

    # BM25 分数无界，用饱和函数压到 0~1，避免长文档/多词主导
    def bm25_norm(s: float) -> float:
        return s / (s + 5.0)

    for cid, score in bm25_scores.items():
        if cid in candidates:
            candidates[cid]["bm25"] = score
        else:
            # 仅关键词命中、未进向量候选的片段，从 DB 补内容
            chunk = await db.get(Chunk, cid)
            if chunk is None or chunk.kb_id != kb_id:
                continue
            meta = chunk.meta or {}
            candidates[cid] = {
                "chunk_id": cid,
                "content": chunk.content,
                "doc_id": chunk.doc_id,
                "filename": meta.get("filename", ""),
                "chunk_index": chunk.chunk_index,
                "allowed_dept": meta.get("allowed_dept", ""),
                "vec_sim": 0.0,
                "bm25": score,
            }

    ranked = []
    for item in candidates.values():
        bm25_component = bm25_norm(item["bm25"])
        fused = 0.6 * item["vec_sim"] + 0.4 * bm25_component
        item["score"] = round(fused, 4)
        if fused >= settings.RETRIEVAL_MIN_SCORE:
            ranked.append(item)

    ranked.sort(key=lambda x: x["score"], reverse=True)
    ranked = ranked[: k * 2]

    if not ranked:
        return []

    # 可选 Rerank：交叉编码器相关性分数同时用于排序和“是否够相关”的门槛。
    # 让全部候选都打分（候选已截断到 k*2，数量很小），避免漏项没有分数。
    rr = await rerank(query, [c["content"] for c in ranked], len(ranked))
    if rr:
        score_by_pos = {idx: sc for idx, sc in rr}
        for pos, item in enumerate(ranked):
            if pos in score_by_pos:
                item["rerank_score"] = round(score_by_pos[pos], 4)
        ranked = [
            item
            for item in ranked
            if item.get("rerank_score", 0.0) >= settings.RERANK_MIN_SCORE
        ]
        ranked.sort(key=lambda x: x["rerank_score"], reverse=True)
    else:
        # Rerank 不可用（未配置或调用失败）：沿用融合分排序，阈值已在上面过滤
        ranked.sort(key=lambda x: x["score"], reverse=True)

    return ranked[:k]
