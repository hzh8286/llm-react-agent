"""Pydantic 请求/响应模型，把参数校验前置到入口。"""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


# ---------- 鉴权 ----------
class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=6, max_length=64)
    display_name: str = ""
    dept: str = "通用"


class LoginRequest(BaseModel):
    username: str
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    display_name: str
    dept: str
    role: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---------- 知识库 ----------
class KBCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = ""
    allowed_dept: str = ""  # 空=全员可见


class KBOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    description: str
    allowed_dept: str
    created_at: datetime


# ---------- 文档 ----------
class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    kb_id: int
    filename: str
    file_type: str
    version: int
    status: str
    error: str
    chunk_count: int
    char_count: int
    created_at: datetime


class UploadResponse(BaseModel):
    document_id: int
    status: str
    duplicated: bool = False
    message: str = ""


# ---------- 对话 ----------
class ChatRequest(BaseModel):
    kb_id: int
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: int | None = None


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    kb_id: int
    title: str
    created_at: datetime


class Citation(BaseModel):
    document_id: int
    filename: str
    chunk_index: int
    score: float
    snippet: str


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    role: str
    content: str
    citations: list = []
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    created_at: datetime


# ---------- 管理/统计 ----------
class StatsOut(BaseModel):
    user_count: int
    kb_count: int
    document_count: int
    chunk_count: int
    message_count: int
    total_tokens: int
    failed_documents: int
