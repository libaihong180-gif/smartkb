"""大模型配置与适配层（AI 专家视角）。

设计原则：
1. 预设主流 OpenAI 兼容服务商，用户零配置即可选；
2. API Key 只在单次请求中传递，不写数据库、不写日志、不落盘；
3. 统一 OpenAI 兼容协议，任意新服务商只需加一条预设；
4. 连通性测试与真实调用共用同一套代码，避免"测试通过但调用失败"。

安全声明：Key 通过 POST body 传到后端，仅存在于本次请求内存，
不写入 sqlite、不写入 query_log、不出现在任何 SSE 事件里。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Iterator

from . import config

# 预设模型服务商（OpenAI 兼容协议）
PRESETS: list[dict[str, Any]] = [
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "default_model": "deepseek-chat",
        "key_url": "https://platform.deepseek.com/api_keys",
        "note": "性价比高，国内直连稳定",
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "models": ["gpt-4o-mini", "gpt-4o", "gpt-3.5-turbo"],
        "default_model": "gpt-4o-mini",
        "key_url": "https://platform.openai.com/api-keys",
        "note": "海外服务，需网络可达",
    },
    {
        "id": "qwen",
        "name": "通义千问",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "models": ["qwen-plus", "qwen-turbo", "qwen-max"],
        "default_model": "qwen-plus",
        "key_url": "https://dashscope.console.aliyun.com/apiKey",
        "note": "阿里云，国内稳定",
    },
    {
        "id": "glm",
        "name": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "models": ["glm-4-flash", "glm-4", "glm-4-plus"],
        "default_model": "glm-4-flash",
        "key_url": "https://open.bigmodel.cn/usercenter/apikeys",
        "note": "glm-4-flash 免费",
    },
    {
        "id": "custom",
        "name": "自定义 OpenAI 兼容",
        "base_url": "",
        "models": [],
        "default_model": "",
        "key_url": "",
        "note": "填写任意兼容 OpenAI 协议的端点",
    },
]


def list_presets() -> list[dict[str, Any]]:
    """返回模型预设（不含任何密钥）。"""
    return PRESETS


def _chat_url(base_url: str) -> str:
    return base_url.rstrip("/") + "/chat/completions"


def _build_messages(
    system_prompt: str,
    context: str,
    query: str,
    history: list[dict[str, str]] | None,
) -> list[dict[str, str]]:
    """构造消息列表：system（规则）+ 历史多轮 + 当前查询。"""
    messages: list[dict[str, str]] = [
        {
            "role": "system",
            "content": (
                system_prompt
                + "\n\n参考片段：\n"
                + (context or "（无参考片段）")
            ),
        }
    ]
    if history:
        for h in history[-8:]:  # 最多保留最近 8 条，控制 token
            role = h.get("role")
            content = (h.get("content") or "").strip()
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content[:1500]})
    messages.append({"role": "user", "content": f"请回答这个问题：{query}"})
    return messages


SYSTEM_PROMPT = (
    "你是严谨的企业知识库问答助手。规则：\n"
    "1. 只能依据提供的参考片段回答，不得编造片段中没有的信息；\n"
    "2. 每个结论后用 [数字] 标注来自哪条片段，例如 [1]；\n"
    "3. 如果片段不足以回答，明确说明「知识库中没有相关信息」；\n"
    "4. 回答简洁、分点、口语化，不要复述参考片段的标题；\n"
    "5. 不要输出 Markdown 标题，直接用短段落或编号列表。"
)


def call_llm(
    *,
    api_key: str,
    base_url: str,
    model: str,
    query: str,
    hits: list[dict[str, Any]],
    history: list[dict[str, str]] | None = None,
    temperature: float = 0.2,
) -> str:
    """调用 OpenAI 兼容接口，返回完整答案文本。"""
    if not api_key:
        raise ValueError("未配置 API Key")
    if not base_url or not model:
        raise ValueError("缺少 base_url 或 model")

    context = "\n\n".join(
        f"[{i}] 来源：{h['filename']}（第{h['seq'] + 1}片）\n{h['content']}"
        for i, h in enumerate(hits, 1)
    )
    payload = {
        "model": model,
        "stream": False,
        "temperature": temperature,
        "messages": _build_messages(SYSTEM_PROMPT, context, query, history),
    }
    req = urllib.request.Request(
        _chat_url(base_url),
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=config.LLM_TIMEOUT) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    try:
        return body["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError) as e:
        raise RuntimeError(f"模型返回格式异常：{str(e)[:120]}") from e


def test_connection(
    *, api_key: str, base_url: str, model: str
) -> dict[str, Any]:
    """真实发起一次最小请求验证 Key / 端点 / 模型是否可用。"""
    if not api_key:
        return {"ok": False, "message": "请先填写 API Key"}
    if not base_url:
        return {"ok": False, "message": "请填写 Base URL"}
    if not model:
        return {"ok": False, "message": "请填写模型名"}

    payload = {
        "model": model,
        "stream": False,
        "max_tokens": 16,
        "messages": [
            {"role": "user", "content": "请只回复两个字：可用"}
        ],
    }
    req = urllib.request.Request(
        _chat_url(base_url),
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=config.LLM_TIMEOUT) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        reply = body["choices"][0]["message"]["content"].strip()
        return {"ok": True, "message": "连接成功", "reply": reply[:80]}
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "ignore")[:180]
        except Exception:
            pass
        codes = {
            401: "API Key 无效或已过期",
            403: "无权限访问该模型",
            404: "端点或模型名不存在，检查 Base URL",
            429: "请求过于频繁或额度不足",
            500: "服务商内部错误",
        }
        return {
            "ok": False,
            "message": codes.get(e.code, f"HTTP {e.code}"),
            "detail": detail,
        }
    except Exception as e:
        return {"ok": False, "message": f"连接失败：{str(e)[:160]}"}
