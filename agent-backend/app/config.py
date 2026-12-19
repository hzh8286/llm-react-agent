"""全局配置：优先读 agent-backend/.env，缺失时使用本地开发默认值。"""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    APP_NAME: str = "企业制度知识库 RAG 平台"
    DEBUG: bool = True

    # 对话模型（沿用原项目变量名）
    API_KEY: str = ""
    BASE_URL: str = "https://api.deepseek.com/chat/completions"
    MODEL_NAME: str = "deepseek-chat"
    LLM_TIMEOUT: float = 60.0
    LLM_MAX_RETRIES: int = 3

    # Embedding
    EMBEDDING_PROVIDER: str = "auto"  # auto / siliconflow / hash
    EMBEDDING_BASE_URL: str = "https://api.siliconflow.cn/v1/embeddings"
    EMBEDDING_API_KEY: str = ""
    EMBEDDING_MODEL: str = "BAAI/bge-m3"
    EMBEDDING_DIM: int = 1024

    # Rerank（可选）
    RERANK_BASE_URL: str = "https://api.siliconflow.cn/v1/rerank"
    RERANK_API_KEY: str = ""
    RERANK_MODEL: str = "BAAI/bge-reranker-v2-m3"

    # 数据库 / 缓存 / 任务
    DATABASE_URL: str = f"sqlite+aiosqlite:///{(DATA_DIR / 'app.db').as_posix()}"
    REDIS_URL: str = ""
    TASK_BACKEND: str = "background"  # background / celery
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"

    # 检索与上下文
    RETRIEVAL_TOP_K: int = 5
    # 混合融合分阈值（仅在 Rerank 不可用时作为相关性门槛）。
    # 注意：阈值与 Embedding 模型/分块大小相关，更换模型后应跑 run_eval 重新标定。
    RETRIEVAL_MIN_SCORE: float = 0.2
    # Rerank 可用时，以交叉编码器相关性分作为门槛；低于该值视为资料不足。
    # 该值基于当前小评测集（2 条负例）标定，扩充评测集后应复核，勿当作通用常数。
    RERANK_MIN_SCORE: float = 0.1
    CHUNK_SIZE: int = 500
    CHUNK_OVERLAP: int = 80
    HISTORY_TURNS: int = 6
    HISTORY_TOKEN_BUDGET: int = 3000
    RATE_LIMIT_PER_MINUTE: int = 20

    # 鉴权
    JWT_SECRET: str = "dev-secret-please-change-in-production-0123456789"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 720

    # 种子账号
    SEED_ADMIN_USERNAME: str = "admin"
    SEED_ADMIN_PASSWORD: str = "admin123"
    SEED_USER_USERNAME: str = "employee"
    SEED_USER_PASSWORD: str = "employee123"

    @property
    def embedding_ready(self) -> bool:
        return bool(self.EMBEDDING_API_KEY) or self.EMBEDDING_PROVIDER == "hash"


settings = Settings()
