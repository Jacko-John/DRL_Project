"""OpenCode Go 的 OpenAI 兼容客户端，含会话请求头、重试和费用记录。"""

import json
import time
import uuid
from typing import Any, Dict, Optional
from urllib import error, request

from .models import LLMResult

DEFAULT_BASE_URL = "https://opencode.ai/inference/go/openai/v1/chat/completions"


class OpenCodeClient:
    """仅暴露文本生成结果，不在异常或元数据中泄露 API 密钥。"""

    def __init__(
        self,
        api_key: str,
        model: str = "deepseek-v4.1-flash",
        base_url: str = DEFAULT_BASE_URL,
        session_id: Optional[str] = None,
        timeout_seconds: float = 600,
        max_attempts: int = 4,
        temperature: Optional[float] = 0.0,
        enable_thinking: Optional[bool] = None,
        input_usd_per_million: Optional[float] = None,
        output_usd_per_million: Optional[float] = None,
    ) -> None:
        if not api_key:
            raise ValueError("缺少 OPENCODE_API_KEY")
        if max_attempts < 1 or timeout_seconds <= 0:
            raise ValueError("API 重试与超时配置无效")
        self.api_key = api_key
        self.model = model
        self.base_url = self._normalize_url(base_url)
        self.session_id = session_id or str(uuid.uuid4())
        self.timeout_seconds = timeout_seconds
        self.max_attempts = max_attempts
        self.temperature = temperature
        # 百炼兼容模式：deepseek-v4.1-flash 默认开启思考，小 max_tokens 下
        # content 为空导致客户端空响应重试；显式传 False 关闭思考模式。
        # None 表示不注入该键（适用于不支持该参数的端点）。
        self.enable_thinking = enable_thinking
        self.input_usd_per_million = input_usd_per_million
        self.output_usd_per_million = output_usd_per_million

    @staticmethod
    def _normalize_url(base_url: str) -> str:
        url = base_url.rstrip("/")
        if not url.endswith("/chat/completions"):
            url += "/chat/completions"
        return url

    def _cost(self, usage: Dict[str, int]) -> Optional[float]:
        if self.input_usd_per_million is None or self.output_usd_per_million is None:
            return None
        if "prompt_tokens" not in usage or "completion_tokens" not in usage:
            return None
        return (
            usage["prompt_tokens"] * self.input_usd_per_million
            + usage["completion_tokens"] * self.output_usd_per_million
        ) / 1_000_000

    @staticmethod
    def _content(value: Any) -> str:
        if isinstance(value, str):
            return value
        if isinstance(value, list):
            parts = []
            for item in value:
                if isinstance(item, dict) and isinstance(item.get("text"), str):
                    parts.append(item["text"])
            return "".join(parts)
        return ""

    def complete(self, system_prompt: str, user_prompt: str) -> LLMResult:
        messages = [{"role": "user", "content": user_prompt}]
        if system_prompt:
            messages.insert(0, {"role": "system", "content": system_prompt})
        payload = {
            "model": self.model,
            "messages": messages,
        }
        if self.enable_thinking is not None:
            payload["enable_thinking"] = self.enable_thinking
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        headers = {
            "Authorization": "Bearer {}".format(self.api_key),
            "Content-Type": "application/json",
            "User-Agent": "gacc-memory-research/0.1",
            "x-opencode-session": self.session_id,
        }
        last_error = "未知错误"
        attempts_used = 0
        for attempt in range(self.max_attempts):
            attempts_used = attempt + 1
            started = time.monotonic()
            try:
                http_request = request.Request(
                    self.base_url,
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers=headers,
                    method="POST",
                )
                with request.urlopen(
                    http_request, timeout=self.timeout_seconds
                ) as response:
                    value = json.loads(response.read().decode("utf-8"))
                text = self._content(value["choices"][0]["message"].get("content"))
                if not text.strip():
                    raise RuntimeError("模型返回空内容")
                raw_usage = value.get("usage") or {}
                usage = {
                    key: int(raw_usage[key])
                    for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                    if isinstance(raw_usage.get(key), (int, float))
                }
                return LLMResult(
                    text=text.strip(),
                    model=str(value.get("model") or self.model),
                    latency_seconds=time.monotonic() - started,
                    usage=usage,
                    cost_usd=self._cost(usage),
                    response_id=value.get("id"),
                )
            except error.HTTPError as exc:
                body = exc.read().decode("utf-8", errors="replace")[:1000]
                last_error = "HTTP {}: {}".format(exc.code, body)
                retryable = exc.code in (408, 409, 429) or exc.code >= 500
                if not retryable:
                    break
            except (
                error.URLError,
                TimeoutError,
                RuntimeError,
                ValueError,
                KeyError,
                IndexError,
                TypeError,
            ) as exc:
                last_error = "{}: {}".format(type(exc).__name__, exc)
            if attempt + 1 < self.max_attempts:
                time.sleep(min(2**attempt, 8))
        safe_error = last_error.replace(self.api_key, "[REDACTED]")
        raise RuntimeError(
            "OpenCode 调用失败（{} 次尝试）: {}".format(attempts_used, safe_error)
        )
