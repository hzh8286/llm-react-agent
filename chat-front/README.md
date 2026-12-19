# 前端 · 企业制度知识库 RAG 问答平台（React + Vite）

RAG 平台的管理台前端，对接后端 FastAPI（默认 `http://127.0.0.1:8001`）。

## 功能

- **登录 / 注册**：JWT 鉴权，token 与用户信息存 localStorage，401 自动清除。
- **智能问答**：SSE 流式渲染，支持 Markdown 排版与引用来源（文件名 / 段落 / 相关度）展示。
- **文档管理**：文档列表、解析状态、分块数；上传 / 重试 / 删除按钮仅管理员可见（后端鉴权，非前端隐藏）。
- **知识库权限**：按部门可见性展示知识库，管理员可新建知识库。

## 技术栈

React 19、Vite 8、原生 `fetch` + `ReadableStream` 解析 SSE；未引入 UI 组件库。

## 启动

```bash
npm install
npm run dev
```

打开 http://localhost:5173 ，需先启动后端。演示账号 `admin/admin123`（管理员）、`employee/employee123`（员工）。
