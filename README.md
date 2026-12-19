# 企业制度知识库 RAG 问答平台

前后端分离的企业级知识库问答系统：支持 PDF / Word / Markdown 制度文档异步入库、混合检索、来源引用、部门级权限隔离、多轮对话、Token 日志与离线评测。后端 FastAPI 异步实现，前端 React + Vite。

> 演示语料为**虚构的示例制度**（`sample_docs/`），不代表任何真实公司；涉及法定假期、试用期等内容仅用于检索演示，使用前请以正式法规与企业文件为准。

![智能问答界面：分条作答、关键结论加粗并附引用来源](docs/demo.png)

## 为什么它不再是“调 API 的 Demo”

| 企业考察点 | 本项目实现 |
| --- | --- |
| 服务化与参数校验 | FastAPI 路由分层、Pydantic 请求/响应模型、统一异常码与 traceId |
| RAG 全链路 | 解析清洗 → 结构感知分块 → Embedding → Chroma 向量库 → 向量+BM25 混合检索 → Rerank 相关性过滤 → 阈值兜底 → 引用生成 |
| 语料治理 | 内容哈希去重、同名文档版本管理（旧版本自动下架）、失败原因落库、异步任务与重试、文档删除联动清理分块/向量/原件 |
| 多轮对话 | 会话/消息持久化、最近 N 轮 + Token 预算裁剪、追问改写（指代补全） |
| 权限隔离 | JWT 登录、RBAC（管理员/员工）、知识库按部门可见、检索元数据过滤；建库与文档写操作（上传/重试/删除）仅管理员，员工对授权库只读 |
| 稳定性 | 模型调用超时/指数退避重试、检索无结果兜底话术、限流、统一错误响应 |
| 成本与可观测 | `llm_logs` 记录每次调用 Token、耗时、状态、traceId；管理端统计接口 |
| 效果评测 | `eval/golden.jsonl` + `run_eval.py` 输出 Hit@K、MRR、关键词覆盖、拒答准确率，可回归 |
| 工程交付 | pytest 单元测试、Dockerfile + docker-compose（MySQL / Redis / Celery worker）、`.env` 配置化 |

## 技术栈

- **后端**：Python 3.10+、FastAPI、SQLAlchemy 2（异步）、Pydantic v2、PyJWT、bcrypt
- **存储与检索**：SQLite（本地默认）/ MySQL 8（Docker）、Chroma 向量库、BM25（rank-bm25）
- **异步任务/缓存**：FastAPI BackgroundTasks（默认）/ Celery + Redis（Docker 栈）
- **模型**：DeepSeek 对话（SSE 流式）、硅基流动 `BAAI/bge-m3` Embedding、可选 `bge-reranker`
- **前端**：React 18、Vite、原生 Fetch Stream 解析 SSE，无额外 UI 依赖

## 目录结构

```
llm-react-chat/
├── docker-compose.yml          # MySQL + Redis + API + Celery worker
├── agent-backend/
│   ├── app/
│   │   ├── main.py             # 应用入口、CORS、生命周期
│   │   ├── config.py           # 全部配置（环境变量）
│   │   ├── db.py / models.py   # 异步引擎与 ORM 模型
│   │   ├── schemas.py          # Pydantic 请求/响应模型校验
│   │   ├── security.py         # JWT、bcrypt、部门权限
│   │   ├── seed.py             # 首次启动种子账号/知识库/Prompt 模板
│   │   ├── infra.py            # Redis/内存缓存与限流
│   │   ├── observability.py     # 结构化日志、traceId 中间件、统一异常响应
│   │   ├── prompts.py          # Prompt 模板（DB 可版本化覆盖）
│   │   ├── llm.py              # 对话/Embedding/Rerank 封装与重试
│   │   ├── docproc.py          # 解析、清洗、分块、中文分词
│   │   ├── retrieval.py        # Chroma+BM25 混合检索
│   │   ├── ingestion.py        # 入库流水线、去重、版本更替
│   │   ├── jobs.py             # 后台任务 / Celery 调度
│   │   ├── chat_service.py     # 多轮编排、兜底、计费日志
│   │   ├── eval_runner.py      # 离线评测逻辑
│   │   └── routers/            # auth/kb/chat/admin/health
│   ├── sample_docs/            # 4 份示例制度
│   ├── eval/golden.jsonl       # 12 条评测问答
│   ├── tests/                  # pytest 单元测试
│   ├── init_db.py              # 一键建表+种子数据+导入示例
│   ├── run.py                  # 本地启动入口（PyCharm 打开点绿三角即可）
│   ├── run_eval.py
│   ├── legacy/                 # 早期 Demo 旧脚本，已废弃，勿运行
│   └── requirements.txt
└── chat-front/                 # React 管理台（登录 / 智能问答 / 文档管理 / 知识库权限）
```

## 本地快速开始（无需 Docker）

### 1. 后端

```powershell
cd agent-backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

`.env` 已由原 DeepSeek 配置扩展，保留原有 `API_KEY / BASE_URL / MODEL_NAME`。首次运行初始化并导入示例文档：

```powershell
python init_db.py
uvicorn app.main:app --reload --port 8001
# 等价于在 PyCharm 打开 run.py 点绿三角运行
```

- 接口文档：http://127.0.0.1:8001/docs
- 健康检查：http://127.0.0.1:8001/health

### 2. 前端

```powershell
cd chat-front
npm install
npm run dev
```

打开 http://localhost:5173 。

### 3. 演示账号

| 账号 | 密码 | 角色 | 可见范围 |
| --- | --- | --- | --- |
| `admin` | `admin123` | 管理员（部门：管理） | 全部知识库，可建库、上传/重试/删除文档 |
| `employee` | `employee123` | 员工（部门：研发） | 仅可见库的问答与文档只读，看不到“财务制度库”，无上传/删除入口 |

> 生产环境请通过环境变量修改默认密码与 `JWT_SECRET`。

## 配置 Embedding（强烈建议）

DeepSeek 不提供 Embedding 接口。默认 `EMBEDDING_PROVIDER=auto`：

- 填入硅基流动免费 Key 后自动使用 `BAAI/bge-m3` 真实语义向量：
  1. 注册 https://cloud.siliconflow.cn/ ，在“API 密钥”新建密钥；
  2. 在 `agent-backend/.env` 填写 `EMBEDDING_API_KEY=...`；
  3. 删除 `data/app.db` 与 `data/chroma/` 后重新 `python init_db.py`（向量维度/模型变更需重建向量库）。
- 不填 Key 时退回本地词法哈希向量，**仅用于跑通流程，语义召回与拒答效果明显较差**，评测报告中会标注 `hash_fallback`，不代表接入 bge-m3 后的水平。

`RERANK_API_KEY` 留空时会复用 `EMBEDDING_API_KEY`，默认启用 `BAAI/bge-reranker-v2-m3`：既对候选片段重排，也用 `RERANK_MIN_SCORE`（默认 0.1）过滤低相关结果，最高分低于阈值时直接走拒答、不调用生成模型；Rerank 不可用或调用失败时自动退回“向量+BM25 融合分 + `RETRIEVAL_MIN_SCORE`”。

## Docker 一键启动（安装 Docker Desktop 后）

在仓库根目录：

```powershell
docker compose up --build
```

启动 MySQL 8、Redis 7、API 与 Celery worker；API 容器启动时自动建表并导入示例文档。前端仍在本地 `npm run dev`（接口已映射到 `localhost:8001`）。

> 说明：当前开发机未安装 Docker，compose 文件按标准镜像编写但未在本机实际构建验证；首次使用如遇端口占用，修改 `docker-compose.yml` 端口映射即可。

## 评测与测试

```powershell
# 单元测试（分块/清洗/分词/密码等纯逻辑）
pytest

# 检索评测：Hit@K、MRR、关键词覆盖、拒答准确率，报告写入 eval/eval_report.json
python run_eval.py
```

当前 12 条示例集（10 条可答 + 2 条应拒答）在 `bge-m3 + bge-reranker`、`RERANK_MIN_SCORE=0.1` 下本机实测为 Hit@5=1.0、MRR=1.0、关键词覆盖=1.0、拒答准确率=1.0（见 `eval/eval_report.json`）。

**但评测集很小、Rerank 阈值也是在这同一批数据上标定的，存在过拟合，不能代表真实线上准确率，简历中必须写明“自建 12 条评测集”这一前提，不要写成大规模/线上指标。** 扩充负例与真实提问后应重新标定阈值并回归。

## 推荐演示路径（面试现场）

1. 用 `employee` 登录，展示只能看到“公司通用制度库”、文档页无上传/删除按钮；切到 `admin` 可见“财务制度库”且可管理文档——讲部门级权限、RBAC 与检索元数据过滤（可补充：直接调写接口会返回 403，说明是后端鉴权而非仅前端隐藏）。
2. 问答“工作满 10 年年假几天”，展示流式输出与下方引用来源（文件名/段落/相关度）。
3. 追问“那病假呢”，展示追问改写与多轮上下文。
4. 问“公司股票期权怎么授予”，展示资料不足时的兜底话术而非编造。
5. 文档页上传一份制度，展示 `排队中→解析中→已就绪` 的异步状态、分块数；重复上传同一文件展示哈希去重；解析完成后删除该文档，展示列表、分块与向量联动清理。
6. 打开 `/docs` 展示接口与鉴权；管理端 `GET /api/admin/stats`、`/api/admin/logs` 展示 Token 与调用日志。

## 主要接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/auth/register` `/api/auth/login` | 注册 / 登录，返回 JWT |
| GET | `/api/kbs` | 当前用户可见知识库 |
| POST | `/api/kbs` | 管理员建库（可设部门） |
| POST | `/api/kbs/{id}/documents` | 上传文档，异步入库（管理员） |
| GET | `/api/kbs/{id}/documents` | 文档列表与解析状态（可见用户） |
| POST | `/api/documents/{id}/retry` | 失败任务重试（管理员） |
| DELETE | `/api/documents/{id}` | 删除文档及其分块、向量与上传原件（管理员） |
| POST | `/api/chat/stream` | SSE 流式问答（meta/citations/delta/done 事件） |
| GET | `/api/conversations`、`/api/conversations/{id}/messages` | 会话历史 |
| GET | `/api/admin/stats`、`/api/admin/logs` | 用量统计与调用日志（管理员） |
| GET | `/health` | 存活/依赖检查 |

## 已知边界与可继续补强

- 数据库建表使用 `create_all`，生产可引入 Alembic 迁移。
- 扫描版 PDF 目前无 OCR，会在文档状态中提示“需要 OCR”；可接 PaddleOCR。
- 缓存/限流在未配置 Redis 时为进程内实现，多 worker 部署必须使用 Redis。
- 成本统计目前记录 Token，金额需按各模型最新单价在配置中换算。
- 评测以检索指标为主，生成答案正确性可再引入 LLM-as-Judge 与人工标注集。
