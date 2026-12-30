"""SGLang OpenAI 兼容接口的最小客户端（只用标准库，离线可用）。"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple


class LLMClient:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:30000/v1",
        model: str = "default",
        timeout: Optional[int] = None,
        disable_thinking: bool = True,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = int(timeout if timeout is not None else os.environ.get("SGLANG_TIMEOUT", "180"))
        self.disable_thinking = disable_thinking

    # ---------- 基础调用 ----------
    def chat(self, messages: List[Dict[str, Any]], max_tokens: int = 512, temperature: float = 0.1) -> Tuple[str, Dict[str, Any], float]:
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if self.disable_thinking:
            # Qwen3 系列默认开启 thinking，会挤占 max_tokens；SGLang 支持按请求覆盖 chat template 参数
            payload["chat_template_kwargs"] = {"enable_thinking": False}

        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:  # 把服务端报错带出来，便于排障
            detail = e.read().decode("utf-8", errors="replace")[:500]
            raise RuntimeError(f"HTTP {e.code}: {detail}") from e
        elapsed = time.time() - t0
        msg = body["choices"][0]["message"]
        content = msg.get("content") or ""
        content = strip_think(content)
        usage = body.get("usage") or {}
        return content, usage, elapsed

    def health(self, timeout: int = 5) -> Dict[str, Any]:
        """探测推理服务是否就绪：/health 在 SGLang 根路径，而不是 /v1 下。"""
        root = self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url
        try:
            with urllib.request.urlopen(root + "/health", timeout=timeout) as resp:
                return {"ok": resp.status == 200, "status": resp.status}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}


_THINK_RE = re.compile(r"<think>.*?</think>", re.S)


def strip_think(text: str) -> str:
    """去掉推理模型输出里的 <think>...</think> 段；若被截断只剩开头，则视为空。"""
    if not text:
        return ""
    if "</think>" in text:
        return text.split("</think>", 1)[1].strip()
    if "<think>" in text:
        return ""
    return text.strip()