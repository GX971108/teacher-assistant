import asyncio
import time
from typing import AsyncGenerator, List, Dict
from openai import AsyncOpenAI
from app.core.config import settings
from app.core.logger import logger

#估算函数
def estimate_tokens(text: str) -> int:
    # 粗略估算：中文约 1 字 1 token，英文约 4 字符 1 token
    # 混合文本简单按字符数折算，仅用于日志与成本监控兜底
    return max(1, len(text) // 2)

client = AsyncOpenAI(
    api_key=settings.DEEPSEEK_API_KEY,
    base_url=settings.DEEPSEEK_BASE_URL,
    timeout=settings.LLM_TIMEOUT,
    max_retries=settings.LLM_MAX_RETRIES,
)

async def stream_chat(messages: List[Dict[str, str]]) -> AsyncGenerator[str, None]:
    start_time = time.perf_counter()
    first_token_time = None
    usage_info = None

    input_text = "".join(m.get("content", "") for m in messages)
    output_chunks = []

    if settings.USE_MOCK:
        logger.info("USE_MOCK=true, return mock stream")
        for chunk in ["你好，", "这是 Mock ", "流式响应。"]:
            await asyncio.sleep(0.2)
            yield chunk
        logger.info("mock stream finished | cost=%.3fs", time.perf_counter() - start_time)
        return

    try:
        response = await client.chat.completions.create(
            model=settings.DEEPSEEK_MODEL,
            messages=messages,
            stream=True,
            temperature=0.7,
            max_tokens=settings.LLM_MAX_TOKENS,
            stream_options={"include_usage": True},  # 请求返回 token 用量
        )

        async for chunk in response:
            # 1. 防御性判断：防止某些特殊/异常包没有 choices
            if not chunk.choices:
                # 部分服务商把 usage 放在最后没有 choices 的包里
                #test


                logger.info("final/usage chunk: %s", chunk.model_dump())
                if getattr(chunk, "usage", None):
                    usage_info = chunk.usage
                continue

            delta = chunk.choices[0].delta.content
            if delta:
                output_chunks.append(delta)
                if first_token_time is None:
                    first_token_time = time.perf_counter()
                    logger.info(
                        "first token latency=%.3fs | model=%s",
                        first_token_time - start_time,
                        settings.DEEPSEEK_MODEL,
                    )

                yield delta



        total_cost = time.perf_counter() - start_time

        prompt_tokens = getattr(usage_info, "prompt_tokens", None) if usage_info else None
        completion_tokens = getattr(usage_info, "completion_tokens", None) if usage_info else None
        estimated = False

        if prompt_tokens is None:
            prompt_tokens = estimate_tokens(input_text)
            estimated = True
        if completion_tokens is None:
            completion_tokens = estimate_tokens("".join(output_chunks))
            estimated = True


        logger.info(
            "stream finished | total=%.3fs | prompt_tokens=%s | completion_tokens=%s | estimated=%s",
            total_cost, prompt_tokens, completion_tokens, estimated
        )

    except asyncio.TimeoutError:
        logger.error("llm call timeout after %.1fs", settings.LLM_TIMEOUT)
        yield "\n[ERROR] 模型响应超时，请稍后重试。"

    except Exception as e:
        logger.exception("llm call failed: %s", str(e))
        # 生产环境前端不要暴露内部异常细节
        yield "\n[ERROR] 模型调用失败，请稍后重试。"