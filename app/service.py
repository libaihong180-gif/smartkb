"""业务编排层：串联 DB、检索、生成。两个 server adapter 共用，避免逻辑重复。"""
from __future__ import annotations

import time
from typing import Any

from . import config, db, generator, retriever


def bootstrap() -> None:
    db.init_db()
    # 首次启动自动灌入示例数据，保证打开就有东西可问、可截图
    if not db.list_kbs():
        seed_demo()


def seed_demo() -> dict[str, Any]:
    """生成两个示例知识库，供演示与截图。"""
    demo = [
        (
            "📖 产品说明书",
            "智能客服机器人的功能、部署与计费说明",
            [
                (
                    "智能客服Pro-产品手册.md",
                    """# 智能客服 Pro 产品手册

## 一、产品定位
智能客服 Pro 面向中中小企业，提供 7×24 小时自动应答能力，支持网站、微信小程序、企业微信三端接入。上线后平均可替代 60% 的人工重复咨询。

## 二、核心功能
1. 知识库问答：上传 PDF、Word、Markdown 文档，系统自动切片并建立索引，支持带引用溯源的答案生成。
2. 多轮对话：支持上下文记忆与追问，可配置每轮最大记忆轮数，默认 5 轮。
3. 人工转接：当置信度低于阈值（默认 0.35）时自动转人工坐席，并附带机器人对话摘要。
4. 数据看板：统计会话量、解决率、热门问题 Top 20、平均响应时长。

## 三、部署方式
支持 SaaS 公有云与私有化部署两种模式。私有化版本最低配置 4 核 8G，需 MySQL 8.0 与 Redis 6.0 以上；可选接入 Milvus 向量库提升大规模召回效果。

## 四、计费标准
基础版 299 元/月，含 1 个知识库、5000 次问答；专业版 899 元/月，含 10 个知识库、50000 次问答与人工转接；私有化部署按年授权，报价需联系商务。
""",
                ),
                (
                    "售后与SLA政策.md",
                    """# 售后服务与 SLA 政策

## 响应时效
工单按严重程度分为 P0-P3：P0（服务不可用）15 分钟内响应，2 小时内给出解决方案；P1（核心功能受损）30 分钟响应，4 小时解决；P2 4 小时响应，1 个工作日解决；P3 1 个工作日响应，3 个工作日解决。

## 服务时间
专业版及以上提供 7×24 小时电话与在线支持；基础版提供工作日 9:00-18:00 在线支持。

## 退款规则
服务期内如因产品原因导致连续 72 小时不可用，可申请按未使用天数比例退款。私有化部署项目一旦交付验收，不接受无理由退款。

## 数据安全
所有客户数据加密存储，私有化版本数据不出内网。系统默认保留对话日志 180 天，可在后台配置为 30/90/180/永久。
""",
                ),
            ],
        ),
        (
            "⚙️ 内部技术文档",
            "接口规范、网关配置与运维手册",
            [
                (
                    "接口规范v2.md",
                    """# 开放接口规范 v2

## 鉴权方式
所有接口使用 Bearer Token。请求头 Authorization: Bearer {token}。Token 有效期 7200 秒，过期后使用 refresh_token 换取新令牌。多租户场景必须额外携带 X-Tenant-Id 请求头，网关会据此路由到对应租户的数据源。

## 问答接口
POST /api/v1/chat/completions，请求体包含 knowledge_base_id、query、stream 三个必填字段。stream=true 时返回 SSE 事件流，事件类型包括 sources、delta、done。建议前端设置 60 秒超时。

## 限流策略
单租户默认 60 QPS，单接口 20 QPS。触发限流返回 429，响应头 X-RateLimit-Reset 给出重置时间戳。批量导入文档请使用异步任务接口，不要循环调用同步接口。

## 错误码
4001 参数错误；4003 Token 失效；4031 套餐权限不足；5001 知识库索引构建中；5002 向量服务不可用。
""",
                ),
                (
                    "运维手册.md",
                    """# 运维部署手册

## 环境要求
Java 17、Spring Boot 3.5、Nacos 2.3 以上。生产环境建议网关、认证、业务服务独立部署，MySQL 采用主从架构，Redis 使用哨兵模式。

## 发布流程
开发自测通过后提交测试环境，质量验证角色出具验证结论，发布协调按依赖顺序执行上线。禁止跳过验证环节直接发布。生产发布窗口为每周二、四 20:00 后。

## 安全基线
nginx 需关闭 server_tokens，禁止目录浏览，统一 5xx 错误兜底；剥离 X-User-Id、X-Username、X-User-Type、X-Token 等敏感请求头，但严禁剥离 X-Tenant-Id，否则会破坏单点登录链路。actuator 仅暴露 health 端点。
""",
                ),
            ],
        ),
    ]
    created = []
    for name, desc, docs in demo:
        kb = db.create_kb(name, desc)
        for filename, content in docs:
            db.add_document(kb["id"], filename, content, retriever.chunk_text(content))
        created.append(kb)
    retriever.invalidate()
    return {"kbs": created, "doc_count": sum(len(d) for _, _, d in demo)}


def ask(
    kid: int | None,
    query: str,
    session_id: int | None,
    *,
    llm: dict[str, Any] | None = None,
    doc_ids: list[int] | None = None,
) -> tuple[int, Any]:
    """执行问答。返回 (session_id, SSE iterator)。

    - doc_ids：限定参与检索的文档，空表示全部；
    - llm：运行时模型配置（api_key 仅内存传递，不落库）。
    """
    t0 = time.time()
    if not session_id:
        session_id = db.create_session(kid, query[:18] or "新对话")

    # 多轮上下文：取该会话最近的问答
    history = [
        {"role": m["role"], "content": m["content"]}
        for m in db.list_messages(session_id)
        if m["role"] in ("user", "assistant")
    ][:-1]  # 当前问题还没落库，去掉最后一条若已存在

    chunks = db.all_chunks(kid)
    if doc_ids:
        wanted = set(int(i) for i in doc_ids)
        chunks = [c for c in chunks if c["doc_id"] in wanted]
    index = retriever.get_index(kid, chunks)
    hits = index.search(query)
    db.log_query(
        kid, query, len(hits), hits[0]["rrf"] if hits else 0,
        int((time.time() - t0) * 1000),
    )
    db.add_message(session_id, "user", query)
    stream = generator.stream_answer(query, hits, llm=llm, history=history)

    # 包装：流结束后把完整答案落库
    def wrapped():
        full = ""
        for event in stream:
            if 'event: delta' in event:
                line = event.split("data: ", 1)[1].strip()
                try:
                    full += json_loads(line)
                except Exception:
                    pass
            yield event
        if full:
            db.add_message(
                session_id,
                "assistant",
                full,
                [
                    {
                        "index": i,
                        "filename": h["filename"],
                        "seq": h["seq"],
                        "content": h["content"],
                    }
                    for i, h in enumerate(hits, 1)
                ],
            )

    return session_id, wrapped()


def json_loads(s: str) -> str:
    import json

    return json.loads(s)
