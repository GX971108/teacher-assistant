from pydantic import BaseModel, Field

class IntentResult(BaseModel):
    intent: str = Field(..., description="用户意图，如 query_order / create_ticket / chitchat")
    need_tool: bool = Field(..., description="是否需要调用工具")
    params: dict = Field(default_factory=dict, description="工具参数")
    reply: str = Field(..., description="给用户的直接回复或追问")
