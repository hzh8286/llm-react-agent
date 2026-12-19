"""离线检索评测：Hit@K、MRR、关键词覆盖、无答案拒答准确率。

用法：
    python run_eval.py
评测集：eval/golden.jsonl
说明：默认只评测“检索 + 阈值兜底”，不调用生成模型，因此无 LLM 费用；
配置硅基流动 Key 后使用真实 bge-m3 向量，指标才有参考意义。
"""
import json
import re
from pathlib import Path

from sqlalchemy import select

from .config import settings
from .db import SessionLocal
from .models import KnowledgeBase
from .retrieval import hybrid_retrieve

GOLDEN_PATH = Path(__file__).resolve().parent.parent / "eval" / "golden.jsonl"
REPORT_PATH = Path(__file__).resolve().parent.parent / "eval" / "eval_report.json"

# 评测时模拟的部门身份：财务库用“财务”，通用库用任意普通部门
DEPT_BY_KB = {"finance": "财务", "general": "研发"}


async def run_eval() -> dict:
    cases = [json.loads(line) for line in GOLDEN_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]

    async with SessionLocal() as db:
        kbs = (await db.execute(select(KnowledgeBase))).scalars().all()
        kb_by_name = {kb.name: kb for kb in kbs}
        general = next((k for k in kbs if k.allowed_dept == ""), None)
        finance = next((k for k in kbs if k.allowed_dept == "财务"), None)
        kb_map = {"general": general, "finance": finance}

        results = []
        hit_sum = 0
        rr_sum = 0.0
        kw_sum = 0.0
        answerable_n = 0
        abstain_correct = 0
        abstain_n = 0

        for case in cases:
            kb = kb_map.get(case["kb"])
            if kb is None:
                results.append({"id": case["id"], "error": f"缺少知识库 {case['kb']}"})
                continue
            dept = DEPT_BY_KB.get(case["kb"], "研发")
            chunks = await hybrid_retrieve(db, kb.id, dept, case["question"])
            files = [c.get("filename", "") for c in chunks]
            context = "\n".join(c["content"] for c in chunks)

            if case["should_answer"]:
                answerable_n += 1
                expected = case["expected_filename"]
                rank = next(
                    (i + 1 for i, name in enumerate(files) if expected in name),
                    None,
                )
                hit = rank is not None
                hit_sum += int(hit)
                rr_sum += 1.0 / rank if rank else 0.0
                keywords = case.get("keywords", [])
                # 去掉空白再匹配，避免 “3 天” 与 “3天” 不一致
                compact_context = re.sub(r"\s+", "", context)
                covered = (
                    sum(1 for kw in keywords if re.sub(r"\s+", "", kw) in compact_context)
                    / len(keywords)
                    if keywords
                    else 1.0
                )
                kw_sum += covered
                results.append(
                    {
                        "id": case["id"],
                        "question": case["question"],
                        "hit": hit,
                        "rank": rank,
                        "keyword_coverage": round(covered, 2),
                        "retrieved": files,
                    }
                )
            else:
                abstain_n += 1
                # 应拒答：阈值过滤后应无片段
                correct = len(chunks) == 0
                abstain_correct += int(correct)
                results.append(
                    {
                        "id": case["id"],
                        "question": case["question"],
                        "abstain_correct": correct,
                        "retrieved": files,
                    }
                )

    neural = bool(settings.EMBEDDING_API_KEY) and settings.EMBEDDING_PROVIDER != "hash"
    rerank_configured = bool(settings.RERANK_API_KEY or settings.EMBEDDING_API_KEY)
    summary = {
        "embedding_provider": "neural(" + settings.EMBEDDING_MODEL + ")" if neural else "hash_fallback(仅词法，非语义向量，指标不代表配置 Key 后的效果)",
        "embedding_model": settings.EMBEDDING_MODEL,
        "retrieval_mode": "hybrid+rerank" if rerank_configured else "hybrid_fused_only",
        "fused_min_score": settings.RETRIEVAL_MIN_SCORE,
        "rerank_model": settings.RERANK_MODEL if rerank_configured else None,
        "rerank_min_score": settings.RERANK_MIN_SCORE if rerank_configured else None,
        "answerable_cases": answerable_n,
        "hit_at_k": round(hit_sum / answerable_n, 3) if answerable_n else None,
        "mrr": round(rr_sum / answerable_n, 3) if answerable_n else None,
        "keyword_coverage": round(kw_sum / answerable_n, 3) if answerable_n else None,
        "abstain_cases": abstain_n,
        "abstain_accuracy": round(abstain_correct / abstain_n, 3) if abstain_n else None,
        "note": "指标由当前检索配置在示例语料上实跑得到；更换分块/阈值/模型后应重跑回归。",
    }
    report = {"summary": summary, "cases": results}
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
