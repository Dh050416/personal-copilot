# PersonalCopilot · 个人生活管家

[![CI](https://github.com/Dh050416/personal-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/Dh050416/personal-copilot/actions/workflows/ci.yml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://www.apache.org/licenses/LICENSE-2.0)

PersonalCopilot 是我为自己日常使用开发的个人生活管家。我想把临时待办、长期目标、日程、常用资料和账单收在一个地方，减少在不同工具之间切换，也少做重复录入和整理。有明确内容时可以直接填表，需要查询、整理或串联几步操作时，可以用自然语言交给助手。

## 日常怎么用

| 功能 | 能做什么 |
| --- | --- |
| 个人任务 | 在「个人规划」里用收件箱、待做、进行中、已完成四条泳道跟踪任务，设置截止时间、提醒和检查项。「帮我建个任务，周五前交实验报告。」 |
| 长期目标 | 按累计数值、里程碑或手动百分比记录进度，可选水位、路线或植物视图。「我今天又跑了 5 公里，记到跑步目标里。」 |
| 周复盘与月复盘 | 选取任务、目标和复盘素材，记录自己的想法，生成可编辑的 AI 草稿。月复盘可以引用周复盘，也可以把采纳的建议加入任务收件箱。 |
| 日历与日程 | 查看个人日程，新建、改期或标记完成。「明天下午三点加个组会。」 |
| 个人知识库 | 上传 TXT、Markdown、Word（DOCX）或有文字层的 PDF，也可以粘贴文本。索引完成后可通过对话检索和问答。「帮我找一下课程资料里提到的提交要求。」 |
| 账单、报表与事务看板 | 导入支持的 XLSX 和 CSV 账单，先预览和核对分类，再确认入库。可以按月查看收支，也可以把报销、AA 或待退订事项放进事务看板。 |
| 图片与语音输入 | 在对话框选图或直接拖入图片，随文字一起发送。可以问「这张课表周三有什么课」，也可以要求把解析内容保存到知识库。点击麦克风录音，或按住 `Alt + V`、松开转写。识别结果会填回输入框，核对后发送。 |

通过对话创建任务、修改目标进度或保存图片资料时，助手会给出待确认的操作，核对后再执行。个人任务、日历和事务看板也各自提供直接操作的页面。

## 本地运行

准备 **Python 3.12+、Node.js 20+、PostgreSQL 16 与 pgvector**。Redis 可选，留空时工具结果缓存使用进程内存。

### 1. 准备数据库

已有本地 PostgreSQL 时，在该实例创建 `PersonManager` 数据库，并让 `DATABASE_URL` 和 `CHECKPOINT_URL` 指向它。也可以在本机用 Docker 新建：

```bash
docker run -d --name copilot-dev-postgres -e POSTGRES_DB=PersonManager -e POSTGRES_PASSWORD=123456 -p 127.0.0.1:5432:5432 -v copilot_dev_pgdata:/var/lib/postgresql/data pgvector/pgvector:pg16
```

上述密码仅用于本地示例，与 `backend/.env.example` 一致。

### 2. 配置模型与环境变量

本地配置写在 `backend/.env`，生产 Docker Compose 读取仓库根目录的 `.env`。已有配置可以继续使用，首次配置可参考 [本地环境变量示例](backend/.env.example)和[生产环境变量示例](.env.production)。

| 用途 | 配置 |
| --- | --- |
| 对话 | `MODEL_BASE_URL`、`MODEL_NAME`、`MODEL_API_KEY`。默认使用本地 Ollama，可先执行 `ollama pull qwen3:8b`。使用云模型时设置 `ALLOW_CLOUD_MODEL=true`。 |
| 意图识别与复盘 | 默认沿用对话模型，可以通过 `INTENT_MODEL_NAME` 和 `REVIEW_MODEL_NAME` 分别指定。 |
| 图片解析 | 默认沿用对话模型配置，需选用支持图片输入和 JSON 输出的模型。可以通过 `VISION_MODEL_NAME` 单独设置模型，也可以同时配置 `VISION_MODEL_BASE_URL` 和 `VISION_MODEL_API_KEY`。 |
| 语音转写 | 使用 DeepSeek 官方对话地址时默认复用其地址和密钥。也可配置 `SPEECH_ASR_BASE_URL` 和 `SPEECH_ASR_API_KEY`，接入兼容的语音转写服务。 |
| 知识库索引 | 默认通过硅基流动调用 `Qwen/Qwen3-VL-Embedding-8B`，输出 4096 维向量。实际摄入与查询需要配置 `EMBEDDING_API_KEY`。 |

使用云服务时，相应的对话、图片、录音或待向量化的文本会发往配置的服务端。发送到对话里的原图和语音录音只在请求中临时处理。对话可保留图片解析结果，确认入库后知识库保存的是整理成 Markdown 的图片内容。

### 3. 启动后端

Windows 下在 VS Code 的 PowerShell 终端打开仓库根目录。首次安装：

```powershell
python -m venv .venv
if (-not (Test-Path .\backend\.env)) { Copy-Item .\backend\.env.example .\backend\.env }
.\.venv\Scripts\python.exe -m pip install -r .\backend\requirements.txt
```

配置好 `backend/.env` 后，进入 `backend` 启动。首次建库或拉取包含新迁移的版本时，先执行下面的迁移命令。日常启动运行最后一行即可。

```powershell
cd backend
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe .\run.py
```

Linux / macOS 同样可以在仓库根目录创建 `.venv`，从 `backend/.env.example` 创建并配置 `backend/.env`，然后在 `backend` 目录使用 `../.venv/bin/python -m alembic upgrade head` 和 `../.venv/bin/python run.py`。

本地需要导入账单时，在另一个终端进入 `backend`，用同一虚拟环境执行 `python -m app.bill_worker`。生产 Compose 会启动独立的 `bill-worker` 服务。 [账单导入说明](backend/BILL_IMPORTS.md)

### 4. 启动前端

在另一终端从仓库根目录运行：

```bash
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

打开 [对话页面](http://127.0.0.1:5173)，注册账号后登录。前端默认通过 Vite 将 `/api` 代理到本地后端。可以用 [后端健康检查](http://127.0.0.1:8000/health)确认服务已启动。首次使用录音时，在浏览器里允许麦克风权限。

## 服务器部署与更新

如果 PostgreSQL 和 Redis 也由本项目的 Compose 管理，在服务器的仓库目录同时加载两份配置：

```bash
docker compose -f docker-compose.yml -f docker-compose.storage.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.storage.yml ps
docker compose -f docker-compose.yml -f docker-compose.storage.yml logs --tail=80 backend
```

拉取新代码后，重新执行上面的 `up -d --build`。单纯启动已有服务时可省略 `--build`。使用这套配置时，`ps`、`logs` 等运维命令也带上两个 `-f`。后端通过 Docker 内网的 `postgres:5432` 连接数据库，启动时先执行 Alembic 迁移，再启动 API。根目录 `.env` 中的 `POSTGRES_PASSWORD` 要与现有数据库一致。 [容器化存储说明](deploy/STORAGE.md)

等 `backend` 显示 `healthy` 后打开页面。如果 Alembic 日志显示连不上 `127.0.0.1:5432`，检查启动命令是否加载了存储配置。这个地址在容器内指向后端容器自身。

已有独立 PostgreSQL 服务的部署可以只加载主配置，把 `DATABASE_URL` 和 `CHECKPOINT_URL` 配成后端容器可访问的地址。线上使用麦克风时，通过 HTTPS 访问前端。 [部署与运维说明](DEPLOY.md)

## 技术架构

```text
Vue 对话页（文字、图片、语音转写）和手动操作页面
  ├─ 对话 → FastAPI / SSE → LangGraph Supervisor
  │                        ├─ 规则优先，模型处理语义路由
  │                        ├─ 账单、日程、搜索与知识库、个人规划 Agent
  │                        ├─ 通用对话
  │                        └─ 工具调用、确认写入、检查点恢复
  └─ 手动操作 → 业务 API → PostgreSQL
```

- [模型接入层](backend/app/model_access.py)集中管理对话、意图识别、复盘、图片理解和语音转写。知识库使用单独的 Embedding 客户端。
- [Supervisor](backend/app/agent/graph.py)用[规则和模型识别意图](backend/app/agent/intent.py)，按领域和动作路由，并按需加载流程提示词。执行中的追加消息在下一检查点进入会话并重新路由。
- [工具注册表](backend/app/tools/registry.py)声明工具的输出契约、写入属性、权限元数据和缓存策略。写工具通过 LangGraph 暂停等待确认，恢复后执行。账单卡片、日程和个人规划等写入使用幂等键或业务去重防止重复执行。
- [会话上下文](backend/app/services/summary.py)结合 PostgreSQL 检查点、滑动窗口和递进摘要，长期记忆按账号注入，知识库资料按问题检索。网页中的会话列表和消息展示保存在当前浏览器的 localStorage。
- [知识库摄入](backend/app/services/knowledge/)在 PostgreSQL 持久化源内容和待处理状态，由后台 Worker 解析、按章节和页码分块、生成 4096 维向量。检索按用户和向量模型隔离，使用 pgvector 余弦距离查询。文件上传支持分片续传，失败的文档可在界面重试。
- [日志与追踪](backend/app/observability.py)用 `request_id` 关联 API 响应和结构化日志。配置 Langfuse 后，可以按同一个请求上下文查看 Agent 的模型和工具调用。

运行时默认给每轮执行 120 秒、最多 20 次工具调用，工具单次执行限 15 秒。工具重试沿用同一调用标识，审批恢复会继续使用这一轮的调用计数。相关开关和默认值见 [环境变量示例](backend/.env.example)。

### 代码导航

| 路径 | 内容 |
| --- | --- |
| [`backend/app/agent/`](backend/app/agent/) | Supervisor、领域子图、意图识别与会话输入 |
| [`backend/app/api/`](backend/app/api/) | 对话和审批接口、业务 API、知识库上传和语音转写 |
| [`backend/app/tools/`](backend/app/tools/) | 工具注册、各领域适配器、执行上下文 |
| [`backend/app/services/`](backend/app/services/) | 个人规划、日程、账单导入、知识库及媒体处理 |
| [`backend/alembic/`](backend/alembic/) | 数据库迁移 |
| [`frontend/src/`](frontend/src/) | Vue 页面、Pinia 状态、API 客户端、录音与图片附件 |

## 测试与评估

后端测试使用 `TEST_DATABASE_URL` 指向的独立 PostgreSQL 测试库。测试会重建表，测试库需启用 `vector` 扩展。激活项目虚拟环境后执行：

```bash
cd backend
python -m pytest
```

前端在 `frontend` 目录执行：

```bash
npm run typecheck
npm run build
```

需要用配置的模型验证 Agent 行为时，在 `backend` 目录运行 `python -m evals --limit 3`。仓库内的[历史评估报告](backend/evals/results/latest.md)记录了当时的模型和用例范围。指标口径见[评估文档](docs/evals.md)。

## 相关文档

- [架构决策记录](docs/adr/)
- [工具调用与错误契约](docs/tool-closure.md)
- [Docker 部署与运维](DEPLOY.md)
- [版本变更记录](CHANGELOG.md)

## 许可

[Apache License 2.0](LICENSE)。[示例账单](samples/sample_bills.xlsx)中的内容为虚构数据。
