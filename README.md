# SmartKB · 企业级 RAG 知识库问答系统

> 一个**开箱即跑、带完整引用溯源**的知识库问答系统。面向企业文档场景，支持文档上传、自动切片、BM25 + 向量混合检索、流式问答与召回溯源。

[![Python](https://img.shields.io/badge/Python-3.9%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)
[![Zero Dependency Mode](https://img.shields.io/badge/mode-zero--dependency-orange.svg)](#-零依赖模式)

---

## ✨ 为什么做这个项目

市面上的 RAG Demo 大多有两个问题：**必须装一堆依赖才能跑**、**回答没有出处无法验证**。SmartKB 针对这两点做了工程化设计：

- **零外部服务依赖**：不用 Milvus、不用向量模型、不用数据库服务，SQLite + 纯 Python 实现全部检索链路。clone 下来 `python run.py` 就能演示。
- **每个结论可溯源**：答案中的 `[1][2]` 直接关联到原文片段，右侧面板逐条展示召回内容与相似度分数。
- **检索过程全透明**：独立的「检索调试」页展示分词结果、BM25 分数、向量分数与 RRF 融合排名——这在生产排障时非常有用。
- **真实可选大模型**：内置 DeepSeek / OpenAI / 通义 / 智谱 GLM 预设，支持自定义 OpenAI 兼容端点；界面直接填 Key、一键测试连通性、失败自动降级。密钥只存浏览器本地，不落数据库。
- **多轮对话 + 文档级过滤**：会话保留上下文，可勾选具体文档参与检索，检索范围精确可控。
- **生产可演进**：检索层通过 `VectorStore` 协议抽象，换 Milvus/pgvector 只需替换实现；生成层支持任意 OpenAI 兼容大模型。

> 这不是一个"调 API 的玩具"，而是一套**架构上能往生产走、演示上能直接出图**的完整系统。

---

## 🚀 快速开始

### 方式一：零依赖模式（推荐先跑这个）

```bash
git clone https://github.com/<your-name>/smartkb.git
cd smartkb
python run.py
```

浏览器打开终端提示的地址（默认 `http://127.0.0.1:8848`，端口被占用会自动顺延）。首次启动会**自动灌入两个示例知识库**，打开就能提问。

> 只需要 Python 3.9+，无需 `pip install`。用标准库 `http.server` 实现，API 契约与 FastAPI 版完全一致。

### 方式二：FastAPI 模式（接口更规范，适合二次开发）

```bash
pip install -r requirements.txt
python run.py
```

启动时会自动检测：装了 FastAPI 就走 FastAPI，没装就自动降级。两种模式**共用同一套业务层代码**（`app/service.py`），不存在行为差异。

### 方式三：启用大模型生成

```bash
# Windows PowerShell
$env:KB_LLM_API_KEY="sk-xxxxxx"
$env:KB_LLM_BASE_URL="https://api.deepseek.com/v1"
$env:KB_LLM_MODEL="deepseek-chat"
python run.py
```

前端打开右上角「大模型增强」开关即可。未配置 Key 时自动使用本地抽取式生成，功能不受影响。

---

## 📸 界面预览

| 页面 | 展示重点 | 截图 |
|---|---|---|
| 智能问答 | 流式输出 + 引用标记 + 右侧溯源面板 | ![问答](docs/screenshots/chat.png) |
| 知识库管理 | 多知识库卡片 + 文档切片数 | ![知识库](docs/screenshots/kb.png) |
| 检索调试 | 分词、BM25/向量双路分数对比 | ![调试](docs/screenshots/debug.png) |
| 数据看板 | 查询量、命中率、耗时统计 | ![看板](docs/screenshots/stats.png) |

> 截图由真实交互自动生成，可运行 `python docs/capture_screenshots.py` 复现。
> 端到端交互验收：`python docs/e2e_test.py`（15 项检查全覆盖）。

---

## 🏗️ 架构设计

```
┌─────────────────────────────────────────────────────────────┐
│  前端（原生 JS，零构建）                                      │
│  智能问答 │ 知识库管理 │ 检索调试 │ 数据看板                    │
└───────────────────────────┬─────────────────────────────────┘
                            │ HTTP / SSE
┌───────────────────────────▼─────────────────────────────────┐
│  API 层（双 Adapter，共用业务层）                              │
│  FastAPI (api.py)  │  标准库 http.server (fallback_server.py)│
└───────────────────────────┬─────────────────────────────────┘
                            │
┌───────────────────────────▼─────────────────────────────────┐
│  业务编排层 service.py                                        │
│  会话管理 │ 检索调度 │ 答案落库 │ 查询日志                      │
└───────────┬──────────────────────────┬──────────────────────┘
            │                          │
┌───────────▼──────────┐   ┌───────────▼──────────────────────┐
│ 检索层 retriever.py  │   │ 生成层 generator.py               │
│ · 中英混合分词        │   │ · 本地抽取式生成（默认）           │
│ · BM25 关键词检索     │   │ · OpenAI 兼容大模型（可选）        │
│ · TF-IDF 向量检索     │   │ · SSE 流式输出                    │
│ · RRF 融合排序        │   │ · 失败自动降级                    │
│ · VectorStore 协议    │   │                                  │
└───────────┬──────────┘   └──────────────────────────────────┘
            │
┌───────────▼──────────────────────────────────────────────────┐
│ 存储层 db.py — SQLite（WAL + 事务 + 级联删除）                  │
│ kb │ doc │ chunk │ session │ message │ query_log              │
└───────────────────────────────────────────────────────────────┘
```

### 关键设计决策

| 决策 | 理由 |
|---|---|
| **中文 2-gram 分词** | 不依赖 jieba，零依赖也能召回"私有化部署""响应时效"这类组合词 |
| **BM25 + 向量双路召回** | 关键词检索抓专有名词/数字，向量检索抓语义近似表述，互补效果好 |
| **RRF 融合** | Reciprocal Rank Fusion 不需要归一化两路分数，工程上最稳，避免权重调到怀疑人生 |
| **索引内存缓存 + 变更失效** | 文档增删时 invalidate，避免每次问答都重建索引 |
| **双 Server Adapter** | 演示环境零依赖，生产环境用 FastAPI，业务逻辑只写一份 |
| **SSE 而非 WebSocket** | 问答场景单向流式足够，SSE 穿过 nginx 更简单（记得关 buffering） |
| **生成失败自动降级** | 大模型超时/欠费不影响演示，自动回退本地抽取 |

---

## 📁 目录结构

```
smartkb/
├── run.py                      # 一键启动（自动选模式 + 自动探测端口）
├── requirements.txt
├── LICENSE                     # MIT
├── app/
│   ├── config.py               # 环境变量配置
│   ├── db.py                   # SQLite 持久化层
│   ├── retriever.py            # 分词 / BM25 / TF-IDF / RRF
│   ├── generator.py            # 本地生成 / LLM / SSE
│   ├── service.py              # 业务编排（两个 server 共用）
│   ├── api.py                  # FastAPI 路由
│   └── fallback_server.py      # 零依赖降级服务器
├── web/
│   ├── index.html
│   ├── style.css
│   └── app.js
└── data/                       # 运行时生成，已 gitignore
    └── kb.sqlite3
```

---

## 🔌 API 一览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查 |
| GET | `/api/models` | 大模型预设列表（不含密钥） |
| POST | `/api/models/test` | 连通性测试（Key 仅内存传递） |
| GET / POST / DELETE | `/api/kbs` `/api/kbs/{id}` | 知识库增删改查 |
| GET | `/api/docs` | 全部文档列表 |
| GET / POST | `/api/kbs/{id}/docs` | 文档列表 / 上传（自动切片建索引） |
| DELETE | `/api/docs/{id}` | 删除文档 |
| POST | `/api/search` | 检索调试（返回分词、双路分数、RRF） |
| POST | `/api/chat` | **SSE 流式问答**，事件：`meta` / `sources` / `delta` / `done` |
| GET / DELETE | `/api/sessions` `/api/sessions/{id}` | 会话管理 |
| GET | `/api/sessions/{id}/messages` | 历史消息（含引用） |
| GET | `/api/stats` | 数据看板统计 |
| POST | `/api/seed` | 重新灌入示例数据 |

请求示例：

```bash
curl -N -X POST http://127.0.0.1:8848/api/chat \
  -H "Content-Type: application/json" \
  -d '{"kb_id":1,"query":"私有化部署需要什么配置？"}'
```

---

## 🔧 生产演进路径

这套代码可以平滑升级到生产级 RAG：

| 组件 | 当前实现 | 生产替换方案 |
|---|---|---|
| 向量检索 | TF-IDF 纯 Python | Milvus / Qdrant / pgvector（实现 `VectorStore` 协议即可） |
| 切片 | 段落 + 字符窗口 | 语义切片 / Markdown 结构切片 |
| Embedding | 无 | BGE / text-embedding-3，配合上面的向量库 |
| 生成 | 抽取式 / OpenAI 兼容 | 接企业自有大模型，加 Prompt 模板管理 |
| 存储 | SQLite | PostgreSQL（会话与日志拆库） |
| 部署 | 单进程 | 前后端分离 + nginx + 多实例，SSE 需关 `proxy_buffering` |
| 权限 | 无 | 接 SSO，加租户隔离（参考 `X-Tenant-Id` 网关透传方案） |

---

## ⚙️ 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `KB_HOST` | `0.0.0.0` | 监听地址 |
| `KB_PORT` | `8848` | 端口，被占用时自动顺延 |
| `KB_CHUNK_SIZE` | `420` | 切片字符数 |
| `KB_CHUNK_OVERLAP` | `80` | 切片重叠字符数 |
| `KB_TOP_K` | `5` | 召回条数 |
| `KB_LLM_API_KEY` | 空 | 大模型 Key，留空用本地抽取 |
| `KB_LLM_BASE_URL` | `https://api.deepseek.com/v1` | OpenAI 兼容端点 |
| `KB_LLM_MODEL` | `deepseek-chat` | 模型名 |
| `KB_LLM_TIMEOUT` | `60` | 超时秒数 |

---

## 🎯 适用场景

- 企业内部知识库 / 客服问答
- 产品手册、SOP、规章制度问答
- 投标方案中的"AI 能力演示"模块
- 作为 RAG 项目快速原型，验证需求后再投入生产开发

---

## 📄 License

[MIT](./LICENSE) —— 可自由用于商业项目，二次开发请保留出处。

---

## 💡 接活作品使用建议

如果你是用这个项目做**接单作品集**：

1. 把示例文档替换成你真实做过的项目文档（脱敏后），展示行业理解深度。
2. 补上 4 张截图，以及一段 1 分钟录屏：提问 → 流式输出 → 点开引用溯源 → 切到检索调试。
3. 在作品详情里重点写**架构决策**（为什么 RRF、为什么双 Adapter），这比堆功能列表更能体现交付能力。
4. 如果甲方问"能不能接我们的真实文档"，答案是能——上传即可，无需改代码。
