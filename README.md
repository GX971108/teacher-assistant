# teacher-assistant

基于 FastAPI + DeepSeek API 的流式问答最小闭环。

## 启动
1. 配置 `.env`（参考 `.env.example`）
2. 安装依赖：`pip install -r requirements.txt`
3. 启动：`uvicorn app.main:app --reload`
4. 访问文档：`http://127.0.0.1:8000/docs`

```text
客户端(Postman/Swagger)
   │ 发送 JSON: {"messages":[{"role":"user","content":"hi"}]}
   ▼
┌──────────────────────────── app/main.py ────────────────────────────┐
│ 1. FastAPI 接收 HTTP POST /chat/stream                              │
│ 2. Pydantic 校验 ChatRequest（role 白名单 + messages 至少1条，非法 422） │
│ 3. 生成 request_id，记录开始耗时 start                                │
│ 4. messages = [m.model_dump() ...] 转普通 dict 列表                  │
│ 5. 打入口日志，定义 event_generator()                                │
│ 6. 返回 StreamingResponse(media_type="text/event-stream")           │
└─────────────────────────────────────────────────────────────────────┘
   │ 框架迭代 event_generator()
   ▼
┌────────────────────── app/services/llm.py ──────────────────────────┐
│ stream_chat(messages)                                               │
│ 1. USE_MOCK 判断                                                    │
│    ├─ true: 模拟流式 yield，return                                   │
│    └─ false: try 真实调用                                            │
│        2. AsyncOpenAI.create(stream=True, timeout, max_retries,     │
│                              max_tokens, include_usage)             │
│        3. async for chunk in response:                              │
│           - 防 chunk.choices 为空                                    │
│           - delta = chunk.choices[0].delta.content                  │
│           - 非空则记录首字耗时、收集输出、yield delta                │
│        4. 统计真实/估算 token 并打日志                               │
│        5. 超时/异常：记堆栈日志，yield 脱敏友好错误                   │
└─────────────────────────────────────────────────────────────────────┘
   │ 每 yield 一个文本块回 main.py
   ▼
┌──────────────────────────── app/main.py ────────────────────────────┐
│ event_generator()：                                                 │
│ 1. 包装 SSE: data: {"request_id":"...","content":"..."}\n\n         │
│ 2. StreamingResponse 实时推给客户端                                  │
│ 3. 异常兜底脱敏                                                     │
│ 4. finally: 记录总耗时 + yield data: [DONE]\n\n                     │
└─────────────────────────────────────────────────────────────────────┘
   │
   ▼
客户端收到 SSE 流：
data: {"request_id":"...","content":"你"}
data: {"request_id":"...","content":"好"}
...
data: [DONE]
```

### 数据形态变化
1. HTTP JSON → `ChatRequest` Pydantic 对象（校验）
2. `Message` 对象列表 → `[{"role":"user","content":"hi"}]` dict 列表
3. 模型流 chunk → `delta.content` 文本增量
4. 文本增量 → 带 `request_id` 的 SSE JSON 字符串
5. 结束标记 → `data: [DONE]`