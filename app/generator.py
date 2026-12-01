"""答案生成层：本地抽取式生成（默认）+ OpenAI 兼容大模型（可选）。

对外统一 yield SSE 事件：
  {"event":"delta","data":"文本片段"}
  {"event":"sources","data":[...]}
  {"event":"done","data":{"latency_ms":..., "mode":...}}
"""
from __future__ import annotations

import json
import time
import urllib.request
from typing import Any, Iterator

from . import config


def _local_answer(query: str, hits: list[dict]) -> str:
    """无 API Key 时的抽取式生成：把最相关片段组织成带引用的可读答案。"""
    if not hits:
        return (
            "抱歉，我在当前知识库中没有找到与该问题相关的内容。\n\n"
            "建议：\n"
            "1. 换一种更贴近文档表述的说法；\n"
            "2. 确认已把相关文档上传到当前知识库；\n"
            "3. 在「检索调试」里查看分词与召回情况。"
        )

    lines = [f"根据知识库中检索到的 {len(hits)} 条相关内容，回答如下：\n"]

    # 抽取与问题词重合度最高的句子作为要点
    from .retriever import tokenize

    qtok = set(tokenize(query))
    for i, h in enumerate(hits, 1):
        text = h["content"].strip()
        sentences = [
            s.strip()
            for s in text.replace("\n", " ").replace("##", "").split("。")
            if len(s.strip()) > 4
        ]
        if not sentences:
            sentences = [text]
        best = max(
            sentences[:12],
            key=lambda s: len(qtok & set(tokenize(s))) / (len(tokenize(s)) + 1) ** 0.5,
        )
        best = best.lstrip("#*• ").strip()
        if len(best) > 160:
            best = best[:160] + "…"
        lines.append(f"**{i}. {best}**。  [{i}]")

    lines.append("\n---\n")
    lines.append(
        "以上结论来自知识库原文，可点击右上角「引用来源」查看逐条片段。\n"
        "> 提示：当前为**本地抽取模式**。配置 `KB_LLM_API_KEY` 后可切换为大模型生成，"
        "答案会更连贯并支持多文档归纳。"
    )
    return "\n".join(lines)


def _sse(event: str, data: Any) -> str:
    return f'event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n'


def stream_answer(
    query: str,
    hits: list[dict],
    use_llm: bool = False,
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
    if use_llm and config.LLM_API_KEY:
        try:
            answer = _llm_answer(query, hits)
            mode = "llm"
        except Exception as e:  # 失败时自动降级，保证演示不中断
            answer = _local_answer(query, hits) + f"\n\n> ⚠️ 大模型调用失败，已降级为本地模式：{e}"
    else:
        answer = _local_answer(query, hits)

    # 逐字符流式输出，模拟真实大模型打字机效果
    buf = ""
    for ch in answer:
        buf += ch
        if len(buf) >= 3 or ch in "\n。！？":
            yield _sse("delta", buf)
            buf = ""
    if buf:
        yield _sse("delta", buf)

    yield _sse(
        "done",
        {"latency_ms": int((time.time() - t0) * 1000), "mode": mode, "hit_count": len(hits)},
    )


def _llm_answer(query: str, hits: list[dict]) -> str:
    """OpenAI 兼容接口（DeepSeek / 通义 / OpenAI 均可）。"""
    context = "\n\n".join(
        f"[{i}] 来源：{h['filename']}（第{h['seq']+1}片）\n{h['content']}"
        for i, h in enumerate(hits, 1)
    )
    payload = {
        "model": config.LLM_MODEL,
        "stream": False,
        "temperature": 0.2,
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是严谨的知识库问答助手。只能依据提供的参考片段回答，"
                    "不得编造。每个结论后用 [数字] 标注来源编号。"
                    "如果片段不足以回答，明确说明。"
                ),
            },
            {
                "role": "user",
                "content": f"参考片段：\n{context}\n\n问题：{query}",
            },
        ],
    }
    req = urllib.request.Request(
        f"{config.LLM_BASE_URL.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.LLM_API_KEY}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=config.LLM_TIMEOUT) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    return body["choices"][0]["message"]["content"]
