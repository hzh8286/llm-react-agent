"""FastAPI 应用入口。

启动：uvicorn app.main:app --reload --port 8001
接口文档：http://127.0.0.1:8001/docs
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .db import init_models
from .observability import register_observability
from .routers import admin, auth, chat, health, kb
from .seed import seed_all


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_models()
    await seed_all()
    yield


app = FastAPI(title=settings.APP_NAME, version="3.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

register_observability(app)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(kb.router)
app.include_router(chat.router)
app.include_router(admin.router)


@app.get("/")
async def root():
    return {"name": settings.APP_NAME, "docs": "/docs", "health": "/health"}
