```
# LLM React chat 流式对话项目
> 全栈 AI 对话应用，适合实习简历展示

## 项目介绍
基于 ReAct 智能体思路，实现大模型工具调用 + 流式输出对话。
- 后端：FastAPI，对接 DeepSeek LLM，内置工具：获取当前时间、计算器
- 前端：React + Vite，流式接收 SSE 消息，实时展示回答
- 功能：大模型自主判断是否调用工具，思考后返回结果

## 项目结构
llm-react-chat/
├── agent-backend/      # 后端 FastAPI
│   ├── main.py
│   └── .env            # 存放 LLM_KEY、LLM_URL
├── chat-front/         # React 前端
├── .gitignore
└── README.md

## 环境依赖
后端：Python 3.10+
前端：Node.js 18+

## 启动步骤
### 1. 后端
bash
cd agent-backend
pip install fastapi uvicorn requests python-dotenv
# 配置 .env
uvicorn main:app --reload --port 8000

## 注意事项
- 密钥写在 `.env`，已经配置 `.gitignore`，不会上传敏感 key
- 后端配置 CORS，支持前端跨域流式 SSE 对话
- 依赖版本有要求，Python ≥3.10，Node.js ≥18

LLM_API_KEY="***"
LLM_URL=https://api.deepseek.com/chat/completions

### 2. 前端

cd chat-front
npm install
npm run dev

前端默认地址：`http://localhost:5173`

## 技术栈

Python | FastAPI | React | Vite | SSE | ReAct Agent
```

