import json
import time
import uuid
from typing import List
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from app.services.llm import stream_chat,structured_intent, chat_with_tool
from app.core.logger import logger
from app.core.config import settings
from app.schemas.structured import IntentResult

app = FastAPI(title="Teacher Assistant API")

class Message(BaseModel):
    role: str = Field(..., pattern="^(system|user|assistant)$")
    content: str

class ChatRequest(BaseModel):
    messages: List[Message] = Field(..., min_length=1)

@app.get("/health")
async def health():
    return {"status": "ok", "mock": settings.USE_MOCK}  # 记得顶部 import settings

@app.post("/chat/stream")
async def chat_stream(req: ChatRequest):
    request_id = uuid.uuid4().hex[:8]
    start = time.perf_counter()
    messages = [m.model_dump() for m in req.messages]
    logger.info("request_id=%s chat_stream start | msg_count=%d", request_id, len(messages))

    async def event_generator():
        try:
            async for token in stream_chat(messages):
                yield f"data: {json.dumps({'request_id': request_id, 'content': token}, ensure_ascii=False)}\n\n"
        except Exception as e:
            logger.exception("request_id=%s stream error: %s", request_id, str(e))
            yield f"data: {json.dumps({'request_id': request_id, 'error': '服务内部错误，请稍后重试'}, ensure_ascii=False)}\n\n"
        finally:
            logger.info("request_id=%s finished | cost=%.3fs", request_id, time.perf_counter() - start)
            yield "data: [DONE]\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")

@app.post("/chat/structured", response_model=IntentResult)
async def chat_structured(req: ChatRequest):
    request_id = uuid.uuid4().hex[:8]
    start = time.perf_counter()
    messages = [m.model_dump() for m in req.messages]
    logger.info("request_id=%s chat_structured start", request_id)

    result = await structured_intent(messages)

    logger.info("request_id=%s chat_structured finished | cost=%.3fs | intent=%s",
                request_id, time.perf_counter() - start, result.intent)
    return result

@app.post("/chat/tool")
async def chat_tool(req: ChatRequest):
    request_id = uuid.uuid4().hex[:8]
    start = time.perf_counter()
    messages = [m.model_dump() for m in req.messages]
    logger.info("request_id=%s chat_tool start", request_id)

    result = await chat_with_tool(messages)
    logger.info("request_id=%s chat_tool finished | cost=%.3fs | used_tool=%s",
                request_id, time.perf_counter() - start, result["used_tool"])
    return result

