"""首次启动种子数据：管理员/普通员工、示例知识库、Prompt 模板。"""
from loguru import logger
from sqlalchemy import select

from .config import settings
from .db import SessionLocal
from .models import KnowledgeBase, PromptTemplate, User
from .prompts import DEFAULT_PROMPTS
from .security import hash_password


async def seed_all() -> None:
    async with SessionLocal() as db:
        # 用户
        if not await db.scalar(select(User).where(User.username == settings.SEED_ADMIN_USERNAME)):
            db.add(
                User(
                    username=settings.SEED_ADMIN_USERNAME,
                    password_hash=hash_password(settings.SEED_ADMIN_PASSWORD),
                    display_name="系统管理员",
                    dept="管理",
                    role="admin",
                )
            )
        if not await db.scalar(select(User).where(User.username == settings.SEED_USER_USERNAME)):
            db.add(
                User(
                    username=settings.SEED_USER_USERNAME,
                    password_hash=hash_password(settings.SEED_USER_PASSWORD),
                    display_name="研发员工",
                    dept="研发",
                    role="user",
                )
            )

        # Prompt 模板（版本化）
        for code, (name, template) in DEFAULT_PROMPTS.items():
            exists = await db.scalar(
                select(PromptTemplate).where(PromptTemplate.code == code)
            )
            if not exists:
                db.add(
                    PromptTemplate(
                        code=code, version=1, name=name, template=template, is_active=True
                    )
                )

        # 知识库：一个全员可见，一个仅财务部门可见，用于演示文档级/部门级权限隔离
        if not await db.scalar(select(KnowledgeBase).limit(1)):
            db.add(
                KnowledgeBase(
                    name="公司通用制度库",
                    description="考勤、请假、信息安全、入职离职等全员制度（示例模拟数据）",
                    allowed_dept="",
                )
            )
            db.add(
                KnowledgeBase(
                    name="财务制度库",
                    description="差旅、报销、预算等财务制度（仅财务部门与管理员可见）",
                    allowed_dept="财务",
                )
            )

        await db.commit()
        logger.info("种子数据检查完成")
