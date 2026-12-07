import os
import time
import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(dotenv_path=Path(__file__).parent / ".env")

app = FastAPI(title="LLM Chat Backend Stream", version="1.0")

from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    #allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


BASE_URL = os.getenv("BASE_URL")
API_KEY = os.getenv("API_KEY")
MODEL_NAME = os.getenv("MODEL_NAME")

headers = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json"
}

class ChatRequest(BaseModel):
    messages: list

# def stream_generator(messages):
#     payload = {
#         "model": MODEL_NAME,
#         "messages": messages,
#         "stream": True
#     }
#     resp = requests.post(BASE_URL, headers=headers, json=payload, stream=True)
#     if resp.status_code != 200:
#         raise HTTPException(status_code=resp.status_code, detail=resp.text)
#     for line in resp.iter_lines(decode_unicode=True):
#         if line.startswith("data: "):
#             chunk = line[6:]
#             if chunk == "[DONE]":
#                 break
#             yield f"data: {chunk}\n\n"

import json

def stream_generator(messages):
    payload = {"model": MODEL_NAME, "messages": messages, "stream": True}
    resp = requests.post(BASE_URL, headers=headers, json=payload, stream=True)
    if resp.status_code != 200:
        raise HTTPException(status_code=resp.status_code, detail=resp.text)
    for line in resp.iter_lines(decode_unicode=True):
        if line.startswith("data: "):
            chunk = line[6:]
            if chunk == "[DONE]":
                break
            obj = json.loads(chunk)
            delta = obj["choices"][0]["delta"]
            if delta.get("content"):
                yield f"data: {json.dumps({'t': delta['content']}, ensure_ascii=False)}\n\n"


@app.post("/chat/stream")
def chat_stream(req: ChatRequest):
    return StreamingResponse(
        stream_generator(req.messages),
        media_type="text/event-stream"
    )

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8001)
