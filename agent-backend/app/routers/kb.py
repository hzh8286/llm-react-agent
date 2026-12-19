"""知识库与文档管理：列表/建库、上传解析、状态查询、失败重试。"""
from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Response, UploadFile
from sqlalchemy import delete as sa_delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..ingestion import UPLOAD_DIR, create_document
from ..jobs import schedule_ingestion
from ..models import Chunk, Document, KnowledgeBase, User
from ..retrieval import delete_document_vectors
from ..schemas import DocumentOut, KBCreate, KBOut, UploadResponse
from ..security import can_access_kb, get_current_user, require_admin

router = APIRouter(prefix="/api", tags=["知识库与文档"])


async def _load_accessible_kb(db: AsyncSession, kb_id: int, user: User) -> KnowledgeBase:
    kb = await db.get(KnowledgeBase, kb_id)
    if kb is None:
        raise HTTPException(status_code=404, detail="知识库不存在")
    if not can_access_kb(user, kb.allowed_dept):
        raise HTTPException(status_code=403, detail="无权访问该部门知识库")
    return kb


@router.get("/kbs", response_model=list[KBOut])
async def list_kbs(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    rows = (await db.execute(select(KnowledgeBase).order_by(KnowledgeBase.id))).scalars().all()
    return [kb for kb in rows if can_access_kb(user, kb.allowed_dept)]


@router.post("/kbs", response_model=KBOut, status_code=201)
async def create_kb(
    body: KBCreate, db: AsyncSession = Depends(get_db), admin: User = Depends(require_admin)
):
    kb = KnowledgeBase(
        name=body.name,
        description=body.description,
        allowed_dept=body.allowed_dept.strip(),
        owner_id=admin.id,
    )
    db.add(kb)
    await db.commit()
    await db.refresh(kb)
    return kb


@router.get("/kbs/{kb_id}", response_model=KBOut)
async def get_kb(kb_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await _load_accessible_kb(db, kb_id, user)


@router.get("/kbs/{kb_id}/documents", response_model=list[DocumentOut])
async def list_documents(
    kb_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
):
    await _load_accessible_kb(db, kb_id, user)
    rows = (
        await db.execute(
            select(Document).where(Document.kb_id == kb_id).order_by(Document.id.desc())
        )
    ).scalars().all()
    return rows


@router.post("/kbs/{kb_id}/documents", response_model=UploadResponse, status_code=201)
async def upload_document(
    kb_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    await _load_accessible_kb(db, kb_id, admin)
    data = await file.read()
    try:
        doc, duplicated = await create_document(db, kb_id, file.filename, data, admin.id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if duplicated:
        return UploadResponse(
            document_id=doc.id,
            status=doc.status,
            duplicated=True,
            message="相同内容文档已存在，跳过重复入库",
        )

    backend = schedule_ingestion(doc.id, background_tasks)
    return UploadResponse(
        document_id=doc.id,
        status="pending",
        message=f"已上传，入库任务已通过 {backend} 调度",
    )


@router.get("/documents/{doc_id}", response_model=DocumentOut)
async def get_document(
    doc_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
):
    doc = await db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    await _load_accessible_kb(db, doc.kb_id, user)
    return doc


@router.post("/documents/{doc_id}/retry", response_model=UploadResponse)
async def retry_document(
    doc_id: int,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    doc = await db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    await _load_accessible_kb(db, doc.kb_id, admin)
    if doc.status not in ("failed", "pending"):
        raise HTTPException(status_code=400, detail="仅失败或等待中的文档可以重试")
    doc.status = "pending"
    doc.error = ""
    await db.commit()
    schedule_ingestion(doc.id, background_tasks)
    return UploadResponse(document_id=doc.id, status="pending", message="已重新加入入库队列")


@router.delete("/documents/{doc_id}", status_code=204)
async def delete_document(
    doc_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """管理员删除文档：同时清理分块、向量与上传原件。处理中的文档请先等待完成。"""
    doc = await db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    if doc.status in ("pending", "processing"):
        raise HTTPException(status_code=409, detail="文档正在解析中，请等待完成后再删除")

    # 向量库（内部已吞掉“集合不存在”等异常）
    delete_document_vectors(doc_id)
    # 关系库分块
    await db.execute(sa_delete(Chunk).where(Chunk.doc_id == doc_id))
    await db.delete(doc)
    await db.commit()

    # 上传原件按 {doc_id}_ 前缀命名，尝试一并清理；失败不影响数据库结果
    for path in UPLOAD_DIR.glob(f"{doc_id}_*"):
        try:
            path.unlink()
        except OSError:
            pass

    return Response(status_code=204)
