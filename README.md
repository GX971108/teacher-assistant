# teacher-assistant

基于 FastAPI + DeepSeek API 的业务助手 Agent 演进项目。



## 已实现能力

- **流式对话（SSE）**：`POST /chat/stream`
  - 支持真实 DeepSeek 流式返回与 Mock 模式切换
  - Pydantic 校验入参（role 白名单、messages 非空）
  - 超时、重试、max_tokens 控制
  - `request_id` 贯穿日志，记录首字延迟、总耗时、Token 估算兜底
  - 流式异常友好兜底，不向前端暴露内部细节
- **结构化意图输出**：`POST /chat/structured`
  - Prompt + JSON 输出约束
  - Pydantic `IntentResult` 校验（intent / need_tool / params / reply）
  - 解析失败自动重试，多次失败后安全兜底
- **Function Calling 工具闭环**：`POST /chat/tool`
  - 手写 OpenAI 兼容 tools 协议
  - 工具注册表 `TOOL_REGISTRY` + 本地 Mock 工具 `query_order`
  - 流程：模型决策 → 解析 tool_calls → 执行工具 → 结果回传模型生成最终回答
  - 无需工具时直接返回；工具参数非法/未知工具/未命中均有兜底
- **基础工程化**
  - `.env` 隔离配置，防 Key 泄露
  - 统一日志（request_id、耗时、错误分级）
  - conda 环境 + requirements.txt 锁定依赖
  - Mock 模式降低调试成本

## 环境与启动

1. 创建并激活 conda 环境（Python 3.10/3.11）
2. 安装依赖：
   ```bash
   pip install -r requirements.txt
   ```
3. 复制 `.env.example` 为 `.env`，填入 DeepSeek API Key 等配置
4. 启动服务：
   ```bash
   uvicorn app.main:app --reload
   ```
5. 访问 Swagger 文档：
   http://127.0.0.1:8000/docs

## 主要接口示例

### 1. 流式对话 `/chat/stream`
```bash
curl -N -X POST http://127.0.0.1:8000/chat/stream \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"你好"}]}'
```

### 2. 结构化输出 `/chat/structured`
```bash
curl -X POST http://127.0.0.1:8000/chat/structured \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"帮我查一下订单 12345 的物流"}]}'
```
返回：
```json
{
  "intent": "query_logistics",
  "need_tool": true,
  "params": {"order_id": "12345"},
  "reply": "正在为您查询订单 12345 的物流信息"
}
```

### 3. 工具调用 `/chat/tool`
```bash
curl -X POST http://127.0.0.1:8000/chat/tool \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"帮我查一下订单 12345 的物流"}]}'
```
返回：
```json
{
  "used_tool": true,
  "final_answer": "订单 **12345** 的物流信息如下...",
  "tool_result": {
    "order_id": "12345",
    "status": "运输中",
    "logistics": "顺丰速运 SF123456789",
    "latest": "2026-12-19 08:30 已到达北京转运中心"
  }
}
```

## 程序流程与数据流转

```text
客户端(Postman/Swagger)
   │ 发送 JSON: {"messages":[{"role":"user","content":"hi"}]}
   ▼
┌──────────────────────────── app/main.py ────────────────────────────┐
│ 1. FastAPI 接收 HTTP POST                                            │
│ 2. Pydantic 校验请求体（非法直接 422）                                │
│ 3. 生成 request_id，记录开始耗时                                      │
│ 4. messages 转 dict 列表，打入口日志                                  │
│ 5. 返回 StreamingResponse / 结构化响应 / 工具调用结果                 │
└─────────────────────────────────────────────────────────────────────┘
   │
   ├─ /chat/stream → app/services/llm.py::stream_chat
   │    判断 USE_MOCK；真实调用 AsyncOpenAI(stream=True)
   │    async for 消费 chunk，过滤空 delta，记录首字耗时
   │    yield 文本块 → main 包成 SSE data → 推给客户端
   │    结束统计 token → [DONE]
   │
   ├─ /chat/structured → app/services/llm.py::structured_intent
   │    Prompt 约束严格 JSON → 调模型 → 清洗/解析/Pydantic 校验
   │    失败重试 → 兜底 IntentResult
   │
   └─ /chat/tool → app/services/llm.py::chat_with_tool
        生成 tools schema → 调模型决定 tool_calls
        ├─ 不调工具：直接返回文本
        └─ 调工具：解析参数 → TOOL_REGISTRY 路由 → 执行 Mock 工具
                  → 工具结果作为 tool 消息回传 → 二次调模型生成最终回答
```

## 后续路线
- 工具参数 Pydantic 强校验、超时/重试、多工具编排、最大迭代限制
- RAG：文档切分、Embedding、向量库检索、引用与幻觉抑制
- LangGraph：状态机、多轮记忆、人工确认、多智能体协同
- 评测与部署：评测集、Badcase 闭环、Docker、日志落盘与监控

## 安全说明
- `.env` 不提交 Git；请勿在代码/日志/截图中暴露真实 API Key。