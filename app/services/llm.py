import asyncio
import time
from typing import AsyncGenerator, List, Dict, Any
from openai import AsyncOpenAI
from app.core.config import settings
from app.core.logger import logger
from app.schemas.structured import IntentResult
import json
from app.services.tools import TOOL_REGISTRY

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


async def structured_intent(messages: List[Dict[str, str]]) -> IntentResult:
    """
    非流式调用，要求模型输出 JSON，并用 Pydantic 校验。
    解析失败自动重试 1 次，最后兜底。
    """
    system_prompt = (
        "你是一个意图识别助手。请严格只输出合法 JSON，不要 markdown 代码块，不要多余解释。\n"
        "JSON 字段必须包含：intent(string), need_tool(bool), params(object), reply(string)。\n"
        "示例：{\"intent\":\"query_order\",\"need_tool\":true,\"params\":{\"order_id\":\"123\"},\"reply\":\"正在为您查询订单\"}"
    )
    full_messages = [{"role": "system", "content": system_prompt}] + messages

    last_error = None
    for attempt in range(2):  # 最多尝试 2 次
        try:
            resp = await client.chat.completions.create(
                model=settings.DEEPSEEK_MODEL,
                messages=full_messages,
                temperature=0.1,          # 结构化任务尽量稳定
                max_tokens=settings.LLM_MAX_TOKENS,
                response_format={"type": "json_object"},  # 如果模型支持 JSON mode
            )
            content = resp.choices[0].message.content or ""
            logger.info("structured raw output attempt=%d: %s", attempt + 1, content)

            # 清洗：防模型偶尔包 ```json 代码块
            cleaned = content.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.strip("`")
                if cleaned.startswith("json"):
                    cleaned = cleaned[4:].strip()

            data = json.loads(cleaned)
            result = IntentResult.model_validate(data)
            logger.info("structured parsed ok | intent=%s | need_tool=%s", result.intent, result.need_tool)
            return result
        except Exception as e:
            last_error = e
            logger.warning("structured parse failed attempt=%d: %s", attempt + 1, str(e))

    # 兜底：两次都失败，返回安全的默认结构，避免接口崩
    logger.error("structured failed after retries, fallback used: %s", str(last_error))
    return IntentResult(
        intent="unknown",
        need_tool=False,
        params={},
        reply="抱歉，我暂时没能理解您的请求，请换个说法再试一次。"
    )

async def chat_with_tool(messages: List[Dict[str, str]]) -> Dict[str, Any]:
    # 1. 把本地工具转换成 OpenAI tools 格式
    tools_schema = []
    for name, meta in TOOL_REGISTRY.items():
        tools_schema.append({
            "type": "function",
            "function": {
                "name": name,
                "description": meta["description"],
                "parameters": meta["parameters"],
            }
        })

    # 2. 第一次调模型：允许它决定是否调工具
    first_resp = await client.chat.completions.create(
        model=settings.DEEPSEEK_MODEL,
        messages=messages,
        tools=tools_schema,
        tool_choice="auto",
        temperature=0.2,
        max_tokens=settings.LLM_MAX_TOKENS,
    )
    msg = first_resp.choices[0].message

    # 3. 如果模型没调工具，直接返回文本回答
    if not msg.tool_calls:
        return {
            "used_tool": False,
            "final_answer": msg.content or "",
            "tool_result": None,
        }

    # 4. 如果调了工具：解析参数、校验、执行
    tool_call = msg.tool_calls[0]
    fn_name = tool_call.function.name
    raw_args = tool_call.function.arguments or "{}"
    logger.info("model requested tool=%s args=%s", fn_name, raw_args)

    try:
        args = json.loads(raw_args)
    except json.JSONDecodeError:
        logger.error("tool args JSON invalid: %s", raw_args)
        return {
            "used_tool": False,
            "final_answer": "工具参数解析失败，请换个问法。",
            "tool_result": None,
        }

    meta = TOOL_REGISTRY.get(fn_name)
    if not meta:
        return {
            "used_tool": False,
            "final_answer": f"未注册的工具：{fn_name}",
            "tool_result": None,
        }

    # 这里后面可换 Pydantic 校验参数，今天先直接调用
    tool_result = await meta["fn"](**args)
    logger.info("tool result=%s", tool_result)

    # 5. 把工具结果塞回上下文，二次调用模型生成自然语言回答
    second_messages = messages + [
        {"role": "assistant", "content": msg.content, "tool_calls": [
            {
                "id": tool_call.id,
                "type": "function",
                "function": {"name": fn_name, "arguments": raw_args}
            }
        ]},
        {
            "role": "tool",
            "tool_call_id": tool_call.id,
            "content": json.dumps(tool_result, ensure_ascii=False)
        }
    ]

    second_resp = await client.chat.completions.create(
        model=settings.DEEPSEEK_MODEL,
        messages=second_messages,
        temperature=0.3,
        max_tokens=settings.LLM_MAX_TOKENS,
    )
    final_text = second_resp.choices[0].message.content or ""

    return {
        "used_tool": True,
        "final_answer": final_text,
        "tool_result": tool_result,
    }