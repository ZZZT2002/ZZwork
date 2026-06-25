"""DeepSeek Adapter（PROJECT.md §8.1）

JSON-plan 模式（D14）：不走逐步 function-calling，而是让模型在 message.content 里
一次性输出"完整工具调用序列"的 JSON（见 base.OUTPUT_CONTRACT），交由 normalizer 解析。
原因：真实模型在 function-calling 下单轮只发第一步就停，拿不到完整计划；改成一次性
JSON 规划后才能吐全序列，单轮评测才有意义。
失败重试 MAX_RETRIES 次，仍失败返回 "[]"（→ 判 0 分，不中断流水线）。
"""
import os
import time
from typing import Any, Dict, List, Optional

from openai import OpenAI
from dotenv import load_dotenv

from config import MAX_RETRIES, RETRY_DELAY
from evaluator.adapters.base import BaseAdapter, build_system_prompt
from models import SkillDefinition

load_dotenv()


class DeepSeekAdapter(BaseAdapter):
    name = "deepseek"

    def __init__(self, model: str = "deepseek-chat"):
        self.model = model
        self._client: Optional[OpenAI] = None

    def _ensure_client(self) -> OpenAI:
        if self._client is None:
            api_key = os.getenv("DEEPSEEK_API_KEY", "")
            if not api_key:
                raise RuntimeError("DEEPSEEK_API_KEY not set")
            base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
            self._client = OpenAI(api_key=api_key, base_url=base_url)
        return self._client

    def call(
        self,
        prompt: str,
        tools_schema: Dict[str, Dict[str, Any]],
        task_id: str = "",
        skill_definition: Optional[SkillDefinition] = None,
    ) -> str:
        system_prompt = build_system_prompt(skill_definition)
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ]
        last_err: Optional[Exception] = None
        for attempt in range(MAX_RETRIES):
            try:
                # JSON-plan 模式：不传 tools，模型在 content 里输出完整调用序列 JSON
                resp = self._ensure_client().chat.completions.create(
                    model=self.model,
                    messages=messages,
                    timeout=30.0,
                )
                return resp.choices[0].message.content or "[]"
            except Exception as e:  # 网络 / 限流 / 超时
                last_err = e
                if attempt < MAX_RETRIES - 1:
                    time.sleep(RETRY_DELAY * (attempt + 1))
        print(f"[DeepSeekAdapter] 调用失败，已重试 {MAX_RETRIES} 次: {last_err}")
        return "[]"
