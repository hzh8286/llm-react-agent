"""评测入口：python run_eval.py"""
import asyncio
import json

from app.eval_runner import run_eval


async def main():
    report = await run_eval()
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"\n详细结果已写入 eval/eval_report.json")


if __name__ == "__main__":
    asyncio.run(main())
