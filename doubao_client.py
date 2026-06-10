"""
豆包模型 API 客户端
支持：
  - Seedream 图片生成 (images/generations)
  - Doubao Vision 图片分析 (chat/completions, 辅助生成 prompt)
"""

import json
import base64
import logging
from typing import Optional
import httpx

logger = logging.getLogger(__name__)

DEFAULT_API_BASE = "https://ark.cn-beijing.volces.com/api/v3"


class DoubaoClient:
    """豆包 API 客户端"""

    def __init__(
        self,
        api_key: str,
        api_base: str = DEFAULT_API_BASE,
        vision_model: str = "",
        chat_model: str = "",
    ):
        if not api_key or not api_key.strip():
            raise ValueError("API Key 不能为空")

        self.api_key = api_key.strip()
        self.api_base = api_base.rstrip("/")
        # 视觉分析模型（用于分析原图、生成 prompt）
        self.vision_model = vision_model or "doubao-vision-pro-32k"
        # 对话模型（备用）
        self.chat_model = chat_model or "doubao-pro-32k"
        self._client = httpx.AsyncClient(timeout=180.0)

    async def _request(self, url: str, payload: dict) -> dict:
        """通用请求"""
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        try:
            resp = await self._client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            status = e.response.status_code
            try:
                body = e.response.json()
                err = body.get("error", {})
                code = err.get("code", f"HTTP{status}")
                msg = err.get("message", e.response.text[:300])
            except Exception:
                code = f"HTTP{status}"
                msg = e.response.text[:300]

            logger.error(f"API [{code}]: {msg}")

            if status == 401:
                raise RuntimeError(
                    f"鉴权失败（{code}）\n{msg}\n\n"
                    "请检查：\n"
                    "1. API Key 是否正确（登录 https://console.volcengine.com/ark 查看）\n"
                    "2. API Key 是否已过期"
                )
            elif status == 403:
                raise RuntimeError(
                    f"无权限（{code}）\n{msg}\n\n"
                    "请检查：\n"
                    "1. 是否已在控制台开通该模型\n"
                    "2. 是否已创建推理接入点（Endpoint）\n"
                    "3. 模型名/Endpoint ID 是否正确"
                )
            elif status == 404:
                raise RuntimeError(
                    f"模型不存在（{code}）\n{msg}\n\n"
                    "请检查模型名或 Endpoint ID 是否正确"
                )
            elif status == 429:
                raise RuntimeError(f"请求频率超限，请稍后重试")
            else:
                raise RuntimeError(f"请求失败 (HTTP {status}): {msg}")

        except httpx.TimeoutException:
            raise RuntimeError("请求超时，请检查网络或图片大小")
        except httpx.ConnectError as e:
            raise RuntimeError(f"连接失败: {e}\n请检查网络和 API 地址")
        except Exception as e:
            raise RuntimeError(f"请求异常: {e}")

    # ------------------------------------------------------------------ #
    #  1. 图片生成 (Seedream)
    # ------------------------------------------------------------------ #

    async def generate_image(
        self,
        prompt: str,
        model: str = "",
        size: str = "2K",
    ) -> bytes:
        """
        调用 Seedream 图片生成模型

        Args:
            prompt: 生成提示词
            model: 模型名或 Endpoint ID（必填，不设回退）
            size: 图片尺寸，支持 "2K", "4K", "1080P" 或 "宽x高" 像素（需≥3686400像素）

        Returns:
            图片二进制数据
        """
        if not model:
            raise RuntimeError("未指定生成模型/Endpoint ID，请在配置中填写")

        # 尺寸转换
        # 统一转小写、去掉空格
        clean = size.strip().lower()

        # 如果是 "WIDTHxHEIGHT" 格式（含 'x' 或 '×'）→ 直接透传
        if "x" in clean or "×" in clean:
            api_size = clean
        elif clean in ("1k", "2k", "4k"):
            api_size = clean
        else:
            # 不认识的值 → 兜底 2k（旧配置可能残留 1024x1024 等）
            logger.warning(f"不支持的图片尺寸 '{size}'，使用默认 2k")
            api_size = "2k"

        payload = {
            "model": model,
            "prompt": prompt,
            "size": api_size,
            "response_format": "url",
            "watermark": False,
            "sequential_image_generation": "disabled",
            "stream": False,
        }

        url = f"{self.api_base}/images/generations"
        result = await self._request(url, payload)

        try:
            img_url = result["data"][0]["url"]
            resp = await self._client.get(img_url)
            resp.raise_for_status()
            return resp.content
        except (KeyError, IndexError) as e:
            raise RuntimeError(f"API 返回格式异常，缺少图片 URL: {e}")
        except Exception as e:
            raise RuntimeError(f"下载生成图片失败: {e}")

    # ------------------------------------------------------------------ #
    #  2. 图片分析 (Vision) — 用于分析原图、生成 prompt
    # ------------------------------------------------------------------ #

    async def analyze_image(
        self,
        image_data: bytes,
        image_format: str,
        instruction: str = "",
    ) -> str:
        """
        分析图片内容，返回文字描述

        Args:
            image_data: 图片二进制
            image_format: 格式 (jpeg/png/webp)
            instruction: 分析指令，例如 "详细描述这张图片的内容"

        Returns:
            图片描述文字
        """
        ext = image_format.lower().replace("jpg", "jpeg")
        mime = f"image/{ext}" if ext != "jpeg" else "image/jpeg"
        b64 = base64.b64encode(image_data).decode("utf-8")

        user_content = [
            {
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{b64}"}
            },
            {
                "type": "text",
                "text": instruction or "请详细描述这张图片的内容，包括主体、背景、构图、色彩、光线、风格等。"
            }
        ]

        payload = {
            "model": self.vision_model,
            "messages": [
                {"role": "user", "content": user_content}
            ],
            "max_tokens": 2000,
            "temperature": 0.3,
        }

        result = await self._request(
            f"{self.api_base}/chat/completions", payload
        )
        return result["choices"][0]["message"]["content"]

    # ------------------------------------------------------------------ #
    #  3. 通用对话
    # ------------------------------------------------------------------ #

    async def chat(self, prompt: str, system: str = "") -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": self.chat_model,
            "messages": messages,
            "temperature": 0.7,
        }
        result = await self._request(
            f"{self.api_base}/chat/completions", payload
        )
        return result["choices"][0]["message"]["content"]

    async def close(self):
        await self._client.aclose()
