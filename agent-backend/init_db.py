"""一键初始化：建表 + 种子账号/知识库/Prompt + 导入 sample_docs 示例制度。

用法（在 agent-backend 目录、已激活 .venv）：
    python init_db.py            # 建表并导入示例文档
    python init_db.py --no-docs  # 只建表和账号
"""
import asyncio
import sys
from pathlib import Path

from sqlalchemy import select

from app.db import SessionLocal, init_models
from app.ingestion import create_document, ingest_document
from app.models import Document, KnowledgeBase
from app.seed import seed_all

SAMPLE_DIR = Path(__file__).resolve().parent / "sample_docs"


async def main(import_docs: bool = True) -> None:
    await init_models()
    await seed_all()

    if not import_docs:
        print("数据库与种子账号已初始化（未导入示例文档）。")
        return

    async with SessionLocal() as db:
        kbs = (await db.execute(select(KnowledgeBase))).scalars().all()
        general = next((k for k in kbs if k.allowed_dept == ""), kbs[0] if kbs else None)
        finance = next((k for k in kbs if k.allowed_dept == "财务"), None)
        if general is None:
            print("未找到知识库，跳过示例导入。")
            return

        files = sorted(SAMPLE_DIR.glob("*.md"))
        if not files:
            print("sample_docs 为空，跳过。")
            return

        for path in files:
            kb = finance if ("报销" in path.name or "差旅" in path.name) and finance else general
            data = path.read_bytes()
            doc, duplicated = await create_document(db, kb.id, path.name, data, None)
            if duplicated and doc.status == "ready":
                print(f"= 跳过已存在：{path.name}")
                continue
            print(f"-> 解析入库：{path.name}")
            await ingest_document(doc.id)

    print("\n初始化完成。")
    print("管理员：admin / admin123    普通员工：employee / employee123")
    print("启动接口：uvicorn app.main:app --reload --port 8001")


if __name__ == "__main__":
    asyncio.run(main("--no-docs" not in sys.argv))
