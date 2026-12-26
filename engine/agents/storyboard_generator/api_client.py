"""
API client for storyboard generation.
Supports multiple LLM providers (OpenAI, Anthropic).
"""

import asyncio
from typing import Dict, Any, Optional
import httpx
from config.settings import get_config


class StoryboardAPIClient:
    """API client for storyboard generation."""
    
    def __init__(self, provider: str = "openai"):
        """
        Initialize API client.
        
        Args:
            provider: API provider ("openai" or "anthropic")
        """
        self.provider = provider
        self.config = get_config()
        self.api_key = self.config.get_api_key(provider)
        self.endpoint = self.config.get_api_endpoint(
            provider,
            self._get_default_endpoint(provider)
        )
        self.model = self.config.get(f"api.{provider}.model", self._get_default_model(provider))
        self.timeout = self.config.get_float(f"api.{provider}.timeout", 30.0)
        self.max_retries = self.config.get_int(f"api.{provider}.max_retries", 3)
    
    def _get_default_endpoint(self, provider: str) -> str:
        """Get default endpoint for provider."""
        endpoints = {
            "openai": "https://api.openai.com/v1/chat/completions",
            "anthropic": "https://api.anthropic.com/v1/messages"
        }
        return endpoints.get(provider, "")
    
    def _get_default_model(self, provider: str) -> str:
        """Get default model for provider."""
        models = {
            "openai": "gpt-4",
            "anthropic": "claude-3-sonnet-20240229"
        }
        return models.get(provider, "")
    
    def _build_prompt(self, script: str) -> str:
        """Build prompt for storyboard generation."""
        return f"""你是一个专业的分镜脚本生成器。请根据以下剧本，生成详细的分镜脚本。

要求：
1. 将剧本分解为多个场景（scene）
2. 每个场景需要包含：scene_id, description, shot_type, duration_seconds, camera_angle, lighting, characters, dialogue, visual_elements
3. shot_type可以是：wide（全景）, medium（中景）, close_up（特写）
4. camera_angle可以是：eye_level（平视）, high_angle（俯视）, low_angle（仰视）, over_shoulder（过肩）
5. lighting可以是：warm_morning（温暖早晨）, bright_day（明亮白天）, dim_night（昏暗夜晚）, artificial（人工光）
6. visual_elements需要包含：setting（场景设置）, props（道具）, mood（情绪氛围）

剧本：
{script}

请以JSON格式返回，格式如下：
{{
  "scenes": [
    {{
      "scene_id": 1,
      "description": "场景描述",
      "shot_type": "wide",
      "duration_seconds": 5,
      "camera_angle": "eye_level",
      "lighting": "warm_morning",
      "characters": ["角色名"],
      "dialogue": "对话内容",
      "visual_elements": {{
        "setting": "场景设置",
        "props": ["道具1", "道具2"],
        "mood": "情绪氛围"
      }}
    }}
  ]
}}

只返回JSON，不要其他文字。"""
    
    async def generate_storyboard(
        self,
        script: str,
        retry_count: int = 0
    ) -> Dict[str, Any]:
        """
        Generate storyboard using API.
        
        Args:
            script: Input script text
            retry_count: Current retry count
            
        Returns:
            Storyboard dictionary
            
        Raises:
            Exception: If API call fails after retries
        """
        if not self.api_key:
            raise ValueError(f"API key not configured for {self.provider}")
        
        if self.provider == "openai":
            return await self._call_openai(script, retry_count)
        elif self.provider == "anthropic":
            return await self._call_anthropic(script, retry_count)
        else:
            raise ValueError(f"Unsupported provider: {self.provider}")
    
    async def _call_openai(self, script: str, retry_count: int) -> Dict[str, Any]:
        """Call OpenAI API."""
        prompt = self._build_prompt(script)
        
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for attempt in range(self.max_retries):
                try:
                    response = await client.post(
                        self.endpoint,
                        headers={
                            "Authorization": f"Bearer {self.api_key}",
                            "Content-Type": "application/json"
                        },
                        json={
                            "model": self.model,
                            "messages": [
                                {"role": "user", "content": prompt}
                            ],
                            "temperature": 0.7,
                            "response_format": {"type": "json_object"}
                        }
                    )
                    response.raise_for_status()
                    
                    data = response.json()
                    content = data["choices"][0]["message"]["content"]
                    
                    # Parse JSON response
                    import json
                    storyboard = json.loads(content)
                    return storyboard
                    
                except httpx.TimeoutException:
                    if attempt == self.max_retries - 1:
                        raise Exception("API request timeout after retries")
                    await asyncio.sleep(2 ** attempt)
                except httpx.HTTPStatusError as e:
                    if e.response.status_code >= 500 and attempt < self.max_retries - 1:
                        await asyncio.sleep(2 ** attempt)
                        continue
                    raise Exception(f"API error: {e.response.status_code}")
                except Exception as e:
                    if attempt == self.max_retries - 1:
                        raise
                    await asyncio.sleep(2 ** attempt)
        
        raise Exception("API call failed after all retries")
    
    async def _call_anthropic(self, script: str, retry_count: int) -> Dict[str, Any]:
        """Call Anthropic API."""
        prompt = self._build_prompt(script)
        
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for attempt in range(self.max_retries):
                try:
                    response = await client.post(
                        self.endpoint,
                        headers={
                            "x-api-key": self.api_key,
                            "anthropic-version": "2023-06-01",
                            "Content-Type": "application/json"
                        },
                        json={
                            "model": self.model,
                            "max_tokens": 4096,
                            "messages": [
                                {"role": "user", "content": prompt}
                            ]
                        }
                    )
                    response.raise_for_status()
                    
                    data = response.json()
                    content = data["content"][0]["text"]
                    
                    # Extract JSON from response
                    import json
                    import re
                    # Try to find JSON in the response
                    json_match = re.search(r'\{.*\}', content, re.DOTALL)
                    if json_match:
                        storyboard = json.loads(json_match.group())
                    else:
                        storyboard = json.loads(content)
                    
                    return storyboard
                    
                except httpx.TimeoutException:
                    if attempt == self.max_retries - 1:
                        raise Exception("API request timeout after retries")
                    await asyncio.sleep(2 ** attempt)
                except httpx.HTTPStatusError as e:
                    if e.response.status_code >= 500 and attempt < self.max_retries - 1:
                        await asyncio.sleep(2 ** attempt)
                        continue
                    raise Exception(f"API error: {e.response.status_code}")
                except Exception as e:
                    if attempt == self.max_retries - 1:
                        raise
                    await asyncio.sleep(2 ** attempt)
        
        raise Exception("API call failed after all retries")
