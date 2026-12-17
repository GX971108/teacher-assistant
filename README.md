# teacher-assistant

基于 FastAPI + DeepSeek API 的流式问答最小闭环。

## 启动
1. 配置 `.env`（参考 `.env.example`）
2. 安装依赖：`pip install -r requirements.txt`
3. 启动：`uvicorn app.main:app --reload`
4. 访问文档：`http://127.0.0.1:8000/docs`