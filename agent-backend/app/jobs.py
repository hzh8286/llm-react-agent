"""入库任务调度。

- TASK_BACKEND=background：FastAPI BackgroundTasks / asyncio 进程内执行（本地默认）。
- TASK_BACKEND=celery：投递到 Celery + Redis（docker-compose 中的 worker）。

模块级 ``celery_app`` 供 ``celery -A app.jobs.celery_app worker`` 加载。
"""
import asyncio

from fastapi import BackgroundTasks

from .config import settings
from .ingestion import ingest_document


def _run_ingest_sync(doc_id: int) -> None:
    asyncio.run(ingest_document(doc_id))


try:
    from celery import Celery

    celery_app = Celery("rag_worker", broker=settings.CELERY_BROKER_URL)
    celery_app.conf.update(task_track_started=True, task_acks_late=True)

    @celery_app.task(name="ingest_document", bind=True, max_retries=2)
    def ingest_task(self, doc_id: int):
        try:
            _run_ingest_sync(doc_id)
        except Exception as exc:  # noqa: BLE001
            raise self.retry(exc=exc, countdown=5 * (self.request.retries + 1))

except Exception:  # noqa: BLE001  未安装/不需要 Celery 时不影响本地运行
    celery_app = None


def schedule_ingestion(doc_id: int, background_tasks: BackgroundTasks | None = None) -> str:
    if settings.TASK_BACKEND == "celery" and celery_app is not None:
        try:
            ingest_task.delay(doc_id)
            return "celery"
        except Exception:  # noqa: BLE001  Redis/Broker 不可用时退回进程内任务
            pass

    if background_tasks is not None:
        background_tasks.add_task(_run_ingest_sync, doc_id)
    else:
        asyncio.create_task(ingest_document(doc_id))
    return "background"
