import asyncio
from typing import AsyncGenerator, List, Dict
from openai import AsyncOpenAI
from app.core.config import settings

client = AsyncOpenAI(
    api_key=settings.DEEPSEEK_API_KEY,
    base_url=settings.DEEPSEEK_BASE_URL,
)

async def stream_chat(messages: List[Dict[str, str]]) -> AsyncGenerator[str, None]:
    # Mock 模式：不花钱调试接口
    if settings.USE_MOCK:
        for chunk in ["你好，", "这是 Mock ", "流式响应。"]:
            await asyncio.sleep(0.2)
            yield chunk
        return

    try:
        response = await client.chat.completions.create(
            model=settings.DEEPSEEK_MODEL,
            messages=messages,
            stream=True,
            temperature=0.7,
        )
        async for chunk in response:
            delta = chunk.choices[0].delta.content
            if delta:
                yield delta
    except Exception as e:
        # 异常兜底，避免服务崩
        yield f"\n[ERROR] 模型调用失败: {str(e)}"