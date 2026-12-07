# LLM ReAct 智能体

一个前后端分离的全栈 AI 对话应用：FastAPI 提供流式接口，React + Vite 负责界面，基于大模型 Function Calling 实现 ReAct 工具调用循环。

输入「现在几点钟」，模型会自己决定调用时间工具，而不是凭空回答。

![演示截图](docs/demo.png)

## 功能演示

| 用户输入 | 模型动作 | 实际返回 |
| --- | --- | --- |
| 现在几点钟 | 调用 `get_current_time` | 现在是 2026 年 12 月 7 日（星期一）17:17:36。 |
| 123\*45+6 等于多少 | 调用 `calculator` | 123×45+6 = 5541 |

## 功能特性

- **ReAct 工具调用**：按「思考 → 行动 → 观察 → 回答」循环执行，模型自主判断是否需要调用工具，最多 5 轮，防止死循环
- **流式输出**：后端用 SSE 逐字推送，前端用 `fetch` + `ReadableStream` 逐块渲染，实现打字机效果
- **内置工具**：当前时间查询、数学表达式计算（基于 `ast` 解析，只允许数字与四则运算，不执行任意代码）
- **多轮上下文**：前端维护完整消息列表并回传，模型能看到历史对话
- **工程化**：密钥存 `.env`，`.gitignore` 隔离敏感文件，提供 `/health` 健康检查接口

## 项目结构

```
llm-react-chat/
├── agent-backend/          # 后端 FastAPI
│   ├── main.py             # 接口、工具定义、ReAct 循环
│   ├── .env                # 模型配置（不纳入版本管理）
│   └── .venv/              # 虚拟环境（不纳入版本管理）
├── chat-front/             # 前端 React + Vite
│   └── src/App.jsx         # 对话界面与流式解析
├── docs/demo.png           # 运行效果截图
├── .gitignore
└── README.md
```

## 快速开始

### 1. 后端

```bash
cd agent-backend
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install fastapi uvicorn requests python-dotenv
```

在 `agent-backend/` 下新建 `.env`，填入自己的模型配置：

```
API_KEY=你的密钥
BASE_URL=https://api.deepseek.com/chat/completions
MODEL_NAME=deepseek-chat
```

启动服务：

```bash
python main.py
```

服务地址：`http://127.0.0.1:8001`，接口文档：`http://127.0.0.1:8001/docs`

### 2. 前端

```bash
cd chat-front
npm install
npm run dev
```

访问 `http://localhost:5173`。前端请求地址写在 `src/App.jsx` 的 `API_URL` 常量里，后端换端口时记得同步修改。

## 接口说明

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/chat/stream` | 传入消息列表，返回 SSE 流；文本块格式为 `data: {"t": "增量"}`，工具调用事件为 `data: {"tool": "工具名"}` |
| GET | `/health` | 返回服务状态、当前模型名与已注册工具列表 |

请求示例：

```json
{
  "messages": [
    { "role": "user", "content": "现在几点了？" }
  ]
}
```

## 技术栈

Python | FastAPI | Pydantic | SSE | Function Calling / ReAct | React | Vite | JavaScript

## 注意事项

- `.env`、`.venv`、`node_modules` 均已在 `.gitignore` 中排除，密钥不会上传
- 克隆项目后需要自行创建 `.env` 并填入密钥，否则模型调用会失败并返回 401 / 402
- 后端 CORS 仅放行 `http://localhost:5173` 与 `http://127.0.0.1:5173`，前端换端口时需同步调整
- 依赖要求：Python 3.10+、Node.js 18+
