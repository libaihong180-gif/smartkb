"""检索核心：中文友好的分词 + BM25 关键词检索 + TF-IDF 向量检索 + RRF 融合。

为什么这样设计：
- 真实项目里向量库（Milvus/pgvector）可选，但离线演示必须零依赖；
- 中文按 2-gram 切分，英文/数字按词切分，无需 jieba 也能有不错召回；
- BM25 与向量互为补充：前者抓专有名词/数字，后者抓语义相近表述；
- RRF（Reciprocal Rank Fusion）融合两路排名，无需归一化分数，工程上最稳。

替换成生产向量库时，只需实现 VectorStore 接口，检索层不用改。
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Protocol

from . import config

_STOPWORDS = set("的 了 和 是 在 我 有 也 就 不 人 都 一 一个 上 中 为 与 及 或 请 问 怎么 如何 什么 可以 是否 这个 那个 我们 你们 他们 吗 呢 吧 啊".split())


def tokenize(text: str) -> list[str]:
    """中英混合分词：中文 2-gram + 英文/数字词。"""
    text = text.lower().replace("\u3000", " ")
    tokens: list[str] = []
    for seg in re.findall(r"[\u4e00-\u9fff]+|[a-z0-9_]+", text):
        if "\u4e00" <= seg[0] <= "\u9fff":
            if len(seg) == 1:
                tokens.append(seg)
            else:
                tokens.extend(seg[i : i + 2] for i in range(len(seg) - 1))
        elif seg not in _STOPWORDS and len(seg) > 1:
            tokens.append(seg)
    return [t for t in tokens if t not in _STOPWORDS]


def chunk_text(text: str, size: int = None, overlap: int = None) -> list[str]:
    """按段落优先、字符数封顶的方式切片，保留上下文重叠。"""
    size = size or config.CHUNK_SIZE
    overlap = overlap or config.CHUNK_OVERLAP
    text = re.sub(r"\r\n", "\n", text).strip()
    if not text:
        return []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    buf = ""
    for p in paragraphs:
        if len(p) > size:
            if buf:
                chunks.append(buf)
                buf = ""
            for i in range(0, len(p), size - overlap):
                piece = p[i : i + size]
                if piece:
                    chunks.append(piece)
                if i + size >= len(p):
                    break
        elif len(buf) + len(p) + 2 <= size:
            buf = f"{buf}\n\n{p}" if buf else p
        else:
            if buf:
                chunks.append(buf)
            buf = p
    if buf:
        chunks.append(buf)
    return chunks


class VectorStore(Protocol):
    """生产可替换为 Milvus / pgvector / Qdrant 实现。"""

    def search(self, query: str, top_k: int) -> list[tuple[int, float]]: ...


class BM25:
    def __init__(self, corpus: list[list[str]]):
        self.corpus = corpus
        self.n = len(corpus)
        self.avgdl = sum(len(d) for d in corpus) / self.n if self.n else 1.0
        self.df: Counter[str] = Counter()
        for doc in corpus:
            self.df.update(set(doc))
        self.idf = {
            t: math.log(1 + (self.n - df + 0.5) / (df + 0.5))
            for t, df in self.df.items()
        }
        self.tf = [Counter(d) for d in corpus]

    def scores(self, query: str) -> list[float]:
        q = tokenize(query)
        out = []
        for i in range(self.n):
            s = 0.0
            dl = len(self.corpus[i])
            for t in q:
                f = self.tf[i].get(t, 0)
                if not f:
                    continue
                idf = self.idf.get(t, 0.0)
                denom = f + config.BM25_K1 * (
                    1 - config.BM25_B + config.BM25_B * dl / self.avgdl
                )
                s += idf * f * (config.BM25_K1 + 1) / denom
            out.append(s)
        return out


class TFIDFVectorStore:
    """纯 Python 余弦相似度向量检索（可作为生产向量库的本地替身）。"""

    def __init__(self, corpus: list[list[str]]):
        self.n = len(corpus)
        df: Counter[str] = Counter()
        for d in corpus:
            df.update(set(d))
        self.idf = {
            t: math.log((self.n + 1) / (c + 1)) + 1 for t, c in df.items()
        }
        self.vectors: list[dict[str, float]] = []
        for d in corpus:
            tf = Counter(d)
            vec = {t: (1 + math.log(f)) * self.idf.get(t, 1.0) for t, f in tf.items()}
            norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
            self.vectors.append({t: v / norm for t, v in vec.items()})

    def search(self, query: str, top_k: int) -> list[tuple[int, float]]:
        q = tokenize(query)
        if not q or not self.vectors:
            return []
        tf = Counter(q)
        vec = {t: (1 + math.log(f)) * self.idf.get(t, 1.0) for t, f in tf.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        vec = {t: v / norm for t, v in vec.items()}
        scored = []
        for i, docvec in enumerate(self.vectors):
            common = set(vec) & set(docvec)
            s = sum(vec[t] * docvec[t] for t in common)
            if s > 0:
                scored.append((i, s))
        scored.sort(key=lambda x: -x[1])
        return scored[:top_k]


class HybridIndex:
    """内存中构建的混合检索索引。"""

    def __init__(self, chunks: list[dict]):
        self.chunks = chunks
        corpus = [tokenize(c["content"]) for c in chunks]
        self.bm25 = BM25(corpus)
        self.vector = TFIDFVectorStore(corpus)

    def search(self, query: str, top_k: int = None) -> list[dict]:
        top_k = top_k or config.TOP_K
        if not self.chunks:
            return []
        pool = max(top_k * 4, 12)
        bm_scores = self.bm25.scores(query)
        bm_rank = sorted(
            ((i, s) for i, s in enumerate(bm_scores) if s > 0),
            key=lambda x: -x[1],
        )[:pool]
        vec_rank = self.vector.search(query, pool)

        # RRF 融合
        fused: dict[int, float] = {}
        for rank, (i, _) in enumerate(bm_rank, 1):
            fused[i] = fused.get(i, 0) + 1 / (config.RRF_K + rank)
        for rank, (i, _) in enumerate(vec_rank, 1):
            fused[i] = fused.get(i, 0) + 1 / (config.RRF_K + rank)

        max_bm = max((s for _, s in bm_rank), default=1.0) or 1.0
        max_vec = max((s for _, s in vec_rank), default=1.0) or 1.0
        bm_map = dict(bm_rank)
        vec_map = dict(vec_rank)

        results = []
        for i, score in sorted(fused.items(), key=lambda x: -x[1])[:top_k]:
            c = self.chunks[i]
            results.append(
                {
                    "chunk_id": c["id"],
                    "doc_id": c["doc_id"],
                    "filename": c["filename"],
                    "seq": c["seq"],
                    "content": c["content"],
                    "rrf": round(score, 5),
                    "bm25": round(bm_map.get(i, 0) / max_bm, 4),
                    "vector": round(vec_map.get(i, 0) / max_vec, 4),
                }
            )
        return results

    def debug(self, query: str, top_k: int = None) -> dict:
        top_k = top_k or config.TOP_K
        return {
            "query": query,
            "tokens": tokenize(query),
            "results": self.search(query, top_k),
        }


# 索引缓存：知识库内容变更时 invalidate
_index_cache: dict[int | None, HybridIndex] = {}


def get_index(kid: int | None, chunks: list[dict]) -> HybridIndex:
    cached = _index_cache.get(kid)
    if cached is None or len(cached.chunks) != len(chunks):
        cached = HybridIndex(chunks)
        _index_cache[kid] = cached
    return cached


def invalidate(kid: int | None = None) -> None:
    if kid is None:
        _index_cache.clear()
    else:
        _index_cache.pop(kid, None)
