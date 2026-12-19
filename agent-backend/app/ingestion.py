"""文档入库流水线：保存 -> 解析清洗 -> 分块 -> Embedding -> 写 MySQL/SQLite + 向量库。

包含：内容哈希去重、同名文档版本更替（旧版本下架）、失败状态与错误信息。
"""
import hashlib
from pathlib import Path

from loguru import logger
from sqlalchemy import delete, func, select

from .config import DATA_DIR, settings
from .db import SessionLocal
from .docproc import SUPPORTED_EXT, chunk_text, extract_text
from .llm import embed_texts
from .models import Chunk, Document, KnowledgeBase
from .retrieval import delete_document_vectors, upsert_chunks

UPLOAD_DIR = DATA_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

MAX_FILE_BYTES = 20 * 1024 * 1024  # 20MB


async def create_document(
    db, kb_id: int, filename: str, data: bytes, user_id: int | None
) -> tuple[Document, bool]:
    """创建文档记录并落盘。返回 (文档, 是否命中重复)。"""
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXT:
        raise ValueError(f"不支持的文件类型 {ext}，仅支持 {sorted(SUPPORTED_EXT)}")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("文件超过 20MB 限制")

    content_hash = hashlib.sha256(data).hexdigest()
    existing = await db.scalar(
        select(Document).where(
            Document.kb_id == kb_id, Document.content_hash == content_hash
        )
    )
    if existing:
        return existing, True

    same_name_count = await db.scalar(
        select(func.count(Document.id)).where(
            Document.kb_id == kb_id, Document.filename == filename
        )
    )
    doc = Document(
        kb_id=kb_id,
        filename=filename,
        file_type=ext.lstrip("."),
        content_hash=content_hash,
        version=(same_name_count or 0) + 1,
        status="pending",
        uploaded_by=user_id,
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)

    safe_name = f"{doc.id}_{Path(filename).name}"
    (UPLOAD_DIR / safe_name).write_bytes(data)
    return doc, False


async def _supersede_old_versions(db, kb_id: int, filename: str, current_id: int) -> None:
    old_docs = (
        await db.execute(
            select(Document).where(
                Document.kb_id == kb_id,
                Document.filename == filename,
                Document.id != current_id,
                Document.status.in_(["ready", "superseded"]),
            )
        )
    ).scalars().all()
    for old in old_docs:
        await db.execute(delete(Chunk).where(Chunk.doc_id == old.id))
        delete_document_vectors(old.id)
        old.status = "superseded"
        old.chunk_count = 0


async def ingest_document(doc_id: int) -> None:
    """后台任务实际执行体；自带数据库会话，异常落库为 failed。"""
    async with SessionLocal() as db:
        doc = await db.get(Document, doc_id)
        if doc is None:
            return
        kb = await db.get(KnowledgeBase, doc.kb_id)
        allowed_dept = kb.allowed_dept if kb else ""

        try:
            doc.status = "processing"
            doc.error = ""
            await db.commit()

            files = list(UPLOAD_DIR.glob(f"{doc.id}_*"))
            if not files:
                raise FileNotFoundError("上传文件不存在，可能已被清理")
            raw = files[0].read_bytes()

            text = extract_text(doc.filename, raw)
            pieces = chunk_text(text, settings.CHUNK_SIZE, settings.CHUNK_OVERLAP)
            if not pieces:
                raise ValueError("未能从文档中解析出有效文本（可能是纯扫描件，需要 OCR）")

            # 失败重试时先清旧分块与向量
            await db.execute(delete(Chunk).where(Chunk.doc_id == doc.id))
            await db.commit()
            delete_document_vectors(doc.id)

            chunk_rows: list[Chunk] = []
            for idx, content in enumerate(pieces):
                chunk = Chunk(
                    doc_id=doc.id,
                    kb_id=doc.kb_id,
                    chunk_index=idx,
                    content=content,
                    token_est=len(content),
                    meta={"filename": doc.filename, "allowed_dept": allowed_dept},
                )
                db.add(chunk)
                chunk_rows.append(chunk)
            await db.flush()  # 拿到自增 id 作为向量主键

            embeddings = await embed_texts(pieces)
            upsert_chunks(
                ids=[str(c.id) for c in chunk_rows],
                embeddings=embeddings,
                documents=pieces,
                metadatas=[
                    {
                        "doc_id": doc.id,
                        "kb_id": doc.kb_id,
                        "chunk_index": c.chunk_index,
                        "filename": doc.filename,
                        "allowed_dept": allowed_dept,
                    }
                    for c in chunk_rows
                ],
            )

            doc.chunk_count = len(pieces)
            doc.char_count = len(text)
            doc.status = "ready"
            doc.error = ""
            await _supersede_old_versions(db, doc.kb_id, doc.filename, doc.id)
            await db.commit()
            logger.info("文档 {} 入库完成，{} 个分块", doc.filename, len(pieces))
        except Exception as e:  # noqa: BLE001
            await db.rollback()
            doc = await db.get(Document, doc_id)
            if doc:
                doc.status = "failed"
                doc.error = str(e)[:1000]
                await db.commit()
            logger.exception("文档 {} 入库失败", doc_id)
