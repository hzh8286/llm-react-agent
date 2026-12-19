"""结构化日志、traceId 中间件与统一异常响应。"""
import contextvars
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger

from .config import DATA_DIR, settings

trace_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("trace_id", default="-")


def _inject_trace_id(record: dict) -> None:
    # 让所有日志（含未显式 bind 的中间件日志）都带 trace_id 字段
    record["extra"].setdefault("trace_id", trace_id_ctx.get())


def setup_logging() -> None:
    logger.remove()
    logger.configure(patcher=_inject_trace_id)
    logger.add(
        lambda msg: print(msg, end=""),
        level="INFO",
        format="<green>{time:HH:mm:ss}</green> | <level>{level:<7}</level> | "
        "{extra[trace_id]} | {message}",
    )
    logger.add(
        DATA_DIR / "logs" / "app.log",
        rotation="20 MB",
        retention="7 days",
        encoding="utf-8",
        level="DEBUG",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level} | {extra[trace_id]} | {message}",
    )


def get_trace_id() -> str:
    return trace_id_ctx.get()


def register_observability(app: FastAPI) -> None:
    setup_logging()

    @app.middleware("http")
    async def trace_middleware(request: Request, call_next):
        trace_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        token = trace_id_ctx.set(trace_id)
        start = time.perf_counter()
        try:
            response = await call_next(request)
            cost = (time.perf_counter() - start) * 1000
            response.headers["X-Request-ID"] = trace_id
            logger.info(
                f"{request.method} {request.url.path} -> {response.status_code} {cost:.0f}ms"
            )
            return response
        except Exception:
            cost = (time.perf_counter() - start) * 1000
            logger.exception(f"{request.method} {request.url.path} 未捕获异常 {cost:.0f}ms")
            raise
        finally:
            trace_id_ctx.reset(token)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "code": 422,
                "message": "参数校验失败",
                "detail": exc.errors(),
                "trace_id": get_trace_id(),
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception):
        logger.exception("服务器内部错误")
        return JSONResponse(
            status_code=500,
            content={
                "code": 500,
                "message": "服务器内部错误，请凭 trace_id 排查",
                "trace_id": get_trace_id(),
            },
        )
