import asyncio
from typing import Dict, Any
from app.core.logger import logger

async def query_order(order_id: str) -> Dict[str, Any]:
    """根据订单号查询订单状态（Mock 业务数据）"""
    logger.info("tool query_order called | order_id=%s", order_id)
    await asyncio.sleep(0.2)  # 模拟外部接口耗时
    if order_id == "12345":
        return {
            "order_id": order_id,
            "status": "运输中",
            "logistics": "顺丰速运 SF123456789",
            "latest": "2026-12-19 08:30 已到达北京转运中心",
        }
    return {
        "order_id": order_id,
        "status": "未找到",
        "logistics": "",
        "latest": "",
    }

TOOL_REGISTRY = {
    "query_order": {
        "fn": query_order,
        "description": "查询订单物流状态",
        "parameters": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string", "description": "订单编号"}
            },
            "required": ["order_id"]
        }
    }
}