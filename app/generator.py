"""答案生成层：本地抽取式（默认）+ 运行时大模型（可选）+ SSE 流式。

关键设计：
- 模型配置通过请求参数传入，不依赖环境变量、不落盘；
- 大模型失败自动降级到本地抽取，保证演示永不中断；
- 流式输出按标点边界切分，中文观感接近真实大模型打字机。
"""
from __future__ import annotations

import json
import time
from typing import Any, Iterator

from . import models


def _local_answer(query: str, hits: list[dict]) -> str:
    """无 API Key 时的抽取式生成：把最相关片段组织成带引用的可读答案。"""
    if not hits:
        return (
            "抱歉，我在当前知识库中没有找到与该问题相关的内容。\n\n"
            "建议：\n"
            "1. 换一种更贴近文档表述的说法；\n"
            "2. 确认已把相关文档上传到当前知识库；\n"
            "3. 或到「检索调试」页查看分词与召回情况。"
        )

    from .retriever import tokenize

    import re

    qtok = set(tokenize(query))

    lines = [f"根据知识库中检索到的 {len(hits)} 条相关内容，回答如下：\n"]
    for i, h in enumerate(hits, 1):
        text = h["content"].strip()
        sentences = []
        for line in text.split("\n"):
            line = line.strip()
            # 跳过 Markdown 标题行，只保留正文句子
            if not line or line.startswith("#"):
                continue
            for s in line.split("。"):
                s = re.sub(r"^[\d\.、•\-\s]+", "", s).strip()
                if len(s) > 6:
                    sentences.append(s)
        if not sentences:
            sentences = [re.sub(r"[#*]", "", text)[:180]]
        best = max(
            sentences[:20],
            key=lambda s: len(qtok & set(tokenize(s)))
            / (len(tokenize(s)) + 1) ** 0.5,
        )
        best = best.strip()
        if len(best) > 160:
            best = best[:160] + "…"
        lines.append(f"**{i}. {best}**。  [{i}]")

    lines.append("\n---\n")
    lines.append("以上结论来自知识库原文，点击答案中的引用标记可查看逐条片段。\n")
    lines.append(
        "> 当前为**本地抽取模式**。在顶部选择大模型并填入 API Key，即可切换为大模型归纳生成。"
    )
    return "\n".join(lines)


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _stream_chunks(text: str, size: int = 4) -> Iterator[str]:
    """按中文标点边界分块，流式观感更好。"""
    i = 0
    while i < len(text):
        end = min(i + size, len(text))
        for j in range(end, i + 1, -1):
            if j < len(text) and text[j] in "，。！？；：、\n":
                end = j + 1
                break
        yield text[i:end]
        i = end


def stream_answer(
    query: str,
    hits: list[dict],
    *,
    llm: dict[str, Any] | None = None,
    history: list[dict[str, str]] | None = None,
) -> Iterator[str]:
    """生成答案并以 SSE 事件流输出。"""
    t0 = time.time()
    sources = [
        {
            "index": i,
            "filename": h["filename"],
            "seq": h["seq"],
            "content": h["content"],
            "score": h["rrf"],
        }
        for i, h in enumerate(hits, 1)
    ]
    yield _sse("sources", sources)

    answer = ""
    mode = "local"
    model_name = ""
    warning = ""

    if llm and llm.get("enabled") and llm.get("api_key"):
        try:
            answer = models.call_llm(
                api_key=llm["api_key"],
                base_url=llm.get("base_url", ""),
                model=llm.get("model", ""),
                query=query,
                hits=hits,
                history=history,
                temperature=float(llm.get("temperature", 0.2)),
            )
            mode = "llm"
            model_name = llm.get("model", "")
        except Exception as e:
            warning = f"大模型调用失败，已自动降级为本地模式：{str(e)[:120]}"
            answer = _local_answer(query, hits)

    if not answer:
        answer = _local_answer(query, hits)

    for chunk in _stream_chunks(answer):
        yield _sse("delta", chunk)

    if warning:
        yield _sse("warning", warning)

    yield _sse(
        "done",
        {
            "latency_ms": int((time.time() - t0) * 1000),
            "mode": mode,
            "model": model_name,
            "hit_count": len(hits),
        },
    )
