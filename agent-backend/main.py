import os
import json
import time
import ast
import operator
import requests
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).parent / ".env")

app = FastAPI(title="ReAct Agent Backend", version="2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_URL = os.getenv("BASE_URL")
API_KEY = os.getenv("API_KEY")
MODEL_NAME = os.getenv("MODEL_NAME")

headers = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
}

SYSTEM_PROMPT = (
    "你是一个可以调用工具的智能体。"
    "用户问现在几点、今天几号、星期几时，调用 get_current_time。"
    "用户需要做算术、数值计算时，调用 calculator，表达式只能包含数字和 + - * / ** % ( ) 。"
    "拿到工具结果后，用中文直接回答，不要复述工具调用过程。"
)

WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"]

OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
}


class ChatRequest(BaseModel):
    messages: list


def get_current_time() -> str:
    now = time.localtime()
    return time.strftime("%Y年%m月%d日 %H:%M:%S", now) + f" 星期{WEEKDAYS[now.tm_wday]}"


def _eval_node(node):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
        return OPERATORS[type(node.op)](_eval_node(node.left), _eval_node(node.right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_eval_node(node.operand)
    raise ValueError("unsupported expression")


def calculator(expression: str) -> str:
    try:
        result = _eval_node(ast.parse(expression, mode="eval"))
    except Exception:
        return "计算失败，请给出只包含数字与运算符的合法表达式"
    if isinstance(result, float) and result.is_integer():
        result = int(result)
    return str(result)


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_current_time",
            "description": "获取当前的日期、时间与星期",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "计算数学表达式，例如 123*45+6",
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "只包含数字与 + - * / ** % ( ) 的表达式",
                    }
                },
                "required": ["expression"],
            },
        },
    },
]


def run_tool(name, args):
    if name == "get_current_time":
        return get_current_time()
    if name == "calculator":
        return calculator(str(args.get("expression", "")))
    return "未知工具"


def call_model(messages):
    payload = {
        "model": MODEL_NAME,
        "messages": messages,
        "stream": True,
        "tools": TOOLS,
    }
    resp = requests.post(BASE_URL, headers=headers, json=payload, stream=True, timeout=120)
    if resp.status_code != 200:
        raise HTTPException(status_code=resp.status_code, detail=resp.text)
    return resp


def stream_agent(messages):
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}] + messages
    try:
        for _ in range(5):
            resp = call_model(msgs)
            content = ""
            calls = {}
            for line in resp.iter_lines(decode_unicode=True):
                if not line or not line.startswith("data: "):
                    continue
                chunk = line[6:]
                if chunk == "[DONE]":
                    break
                obj = json.loads(chunk)
                delta = obj["choices"][0]["delta"]
                piece = delta.get("content")
                if piece:
                    content += piece
                    yield f"data: {json.dumps({'t': piece}, ensure_ascii=False)}\n\n"
                for item in delta.get("tool_calls") or []:
                    idx = item.get("index", 0)
                    slot = calls.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                    if item.get("id"):
                        slot["id"] = item["id"]
                    fn = item.get("function") or {}
                    if fn.get("name"):
                        slot["name"] = fn["name"]
                    if fn.get("arguments"):
                        slot["arguments"] += fn["arguments"]

            if not calls:
                return

            ordered = [calls[i] for i in sorted(calls)]
            tool_calls_msg = []
            for i, c in enumerate(ordered):
                c["id"] = c["id"] or f"call_{i}"
                tool_calls_msg.append(
                    {
                        "id": c["id"],
                        "type": "function",
                        "function": {
                            "name": c["name"],
                            "arguments": c["arguments"] or "{}",
                        },
                    }
                )
            msgs.append(
                {
                    "role": "assistant",
                    "content": content or None,
                    "tool_calls": tool_calls_msg,
                }
            )

            for c in ordered:
                try:
                    args = json.loads(c["arguments"] or "{}")
                except json.JSONDecodeError:
                    args = {}
                result = run_tool(c["name"], args)
                yield f"data: {json.dumps({'tool': c['name']}, ensure_ascii=False)}\n\n"
                msgs.append({"role": "tool", "tool_call_id": c["id"], "content": result})

        yield f"data: {json.dumps({'t': '（工具调用次数过多，已停止）'}, ensure_ascii=False)}\n\n"
    except HTTPException:
        raise
    except Exception as e:
        yield f"data: {json.dumps({'t': f'服务异常：{e}'}, ensure_ascii=False)}\n\n"


@app.post("/chat/stream")
def chat_stream(req: ChatRequest):
    return StreamingResponse(stream_agent(req.messages), media_type="text/event-stream")


@app.get("/health")
def health():
    return {"status": "ok", "model": MODEL_NAME, "tools": [t["function"]["name"] for t in TOOLS]}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8001)
