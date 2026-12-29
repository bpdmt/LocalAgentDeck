"""本地知识库检索（纯标准库、离线）：BM25 + 中文字符 bigram 切分。

用法：
    kb = KnowledgeBase("kb")
    hits = kb.search("ALM-2003 怎么处理", top_k=3)
    print(kb.render(hits))
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List


@dataclass
class Passage:
    doc: str          # 相对路径
    start_line: int   # 1-based
    end_line: int
    text: str


_ASCII_RE = re.compile(r"[A-Za-z0-9_.\-]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")


def tokenize(text: str) -> List[str]:
    """英文/数字按词切（小写），中文按字符 bigram 切（单字成词时保留单字）。"""
    text = text.lower()
    tokens: List[str] = [m.group(0) for m in _ASCII_RE.finditer(text)]
    for m in _CJK_RE.finditer(text):
        seg = m.group(0)
        if len(seg) == 1:
            tokens.append(seg)
        else:
            tokens.extend(seg[i:i + 2] for i in range(len(seg) - 1))
    return tokens


class KnowledgeBase:
    def __init__(self, kb_dir: str | os.PathLike):
        self.root = Path(kb_dir).resolve()
        self.passages: List[Passage] = []
        self._load()

    # ---------- 加载与切块 ----------
    def _load(self) -> None:
        if not self.root.is_dir():
            return
        files = sorted([p for p in self.root.rglob("*") if p.suffix.lower() in (".md", ".txt") and p.is_file()])
        for f in files:
            try:
                lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            rel = str(f.relative_to(self.root)).replace("\\", "/")
            self.passages.extend(self._chunk(rel, lines))
        # BM25 统计
        self._docs_tokens: List[List[str]] = [tokenize(p.text) for p in self.passages]
        self._df: Dict[str, int] = {}
        for toks in self._docs_tokens:
            for t in set(toks):
                self._df[t] = self._df.get(t, 0) + 1
        self._avgdl = (sum(len(t) for t in self._docs_tokens) / len(self._docs_tokens)) if self._docs_tokens else 0.0

    @staticmethod
    def _chunk(doc: str, lines: List[str], max_chars: int = 500) -> List[Passage]:
        """按 markdown 标题（#）切段；过长段落再按空行切。"""
        out: List[Passage] = []
        heading = ""
        cur_start = None
        buf: List[str] = []

        def flush(end_line: int):
            nonlocal cur_start, buf
            text = "\n".join(buf).strip()
            if text:
                full = f"{heading}\n{text}".strip() if heading and not text.startswith("#") else text
                out.append(Passage(doc, cur_start or 1, end_line, full))
            buf, cur_start = [], None

        for i, line in enumerate(lines, start=1):
            is_heading = line.lstrip().startswith("#")
            is_blank = not line.strip()
            if is_heading and buf:
                flush(i - 1)
            if is_heading:
                flush(i - 1)
                heading = line.strip()
                cur_start = i
                buf = [line.strip()]
                continue
            if is_blank:
                continue
            if cur_start is None:
                cur_start = i
            buf.append(line.rstrip())
            if sum(len(x) for x in buf) >= max_chars:
                flush(i)
        if buf:
            flush(len(lines))
        return out

    # ---------- 检索 ----------
    def search(self, query: str, top_k: int = 3) -> List[Dict[str, Any]]:
        q = tokenize(query)
        if not q or not self.passages:
            return []
        n = len(self.passages)
        k1, b = 1.5, 0.75
        scored = []
        for idx, (p, toks) in enumerate(zip(self.passages, self._docs_tokens)):
            tf: Dict[str, int] = {}
            for t in toks:
                tf[t] = tf.get(t, 0) + 1
            dl = len(toks) or 1
            score = 0.0
            for term in q:
                f = tf.get(term, 0)
                if not f:
                    continue
                idf = math.log(1 + (n - self._df.get(term, 0) + 0.5) / (self._df.get(term, 0) + 0.5))
                score += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * dl / (self._avgdl or 1)))
            if score > 0:
                scored.append((score, idx, p))
        scored.sort(key=lambda x: x[0], reverse=True)
        hits = []
        for score, idx, p in scored[:top_k]:
            hits.append({
                "score": round(score, 3),
                "source": p.doc,
                "lines": f"L{p.start_line}-L{p.end_line}",
                "text": p.text,
            })
        return hits

    def render(self, hits: List[Dict[str, Any]], max_chars: int = 300) -> str:
        if not hits:
            return "知识库中没有找到相关内容。"
        parts = []
        for i, h in enumerate(hits, 1):
            body = h["text"] if len(h["text"]) <= max_chars else h["text"][:max_chars] + "…"
            parts.append(f"[{i}] 来源：{h['source']} {h['lines']}（score={h['score']}）\n{body}")
        return "\n\n".join(parts)


if __name__ == "__main__":
    import sys

    kb = KnowledgeBase(sys.argv[1] if len(sys.argv) > 1 else "kb")
    q = " ".join(sys.argv[2:]) or "ALM-2003 显存不足"
    print(f"共 {len(kb.passages)} 个片段")
    print(kb.render(kb.search(q, top_k=3)))