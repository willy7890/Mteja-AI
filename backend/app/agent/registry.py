"""
Tool registry for the Mteja-AI agentic system.

Holds all registered tools, enforces organisation isolation and
permission classification, and provides lookup by name.
"""

from __future__ import annotations

from typing import Any, Optional

from app.agent.base import BaseTool, ToolPermission, ToolResult


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, BaseTool] = {}

    def register(self, tool: BaseTool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' is already registered")
        self._tools[tool.name] = tool

    def register_many(self, tools: list[BaseTool]) -> None:
        for tool in tools:
            self.register(tool)

    def get(self, name: str) -> Optional[BaseTool]:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def all(self) -> list[BaseTool]:
        return list(self._tools.values())

    def openai_tools(self) -> list[dict]:
        """Return OpenAI function-calling descriptors for every tool."""
        return [tool.openai_tool() for tool in self._tools.values()]

    def tools_by_permission(self, permission: ToolPermission) -> list[BaseTool]:
        return [t for t in self._tools.values() if t.permission == permission]

    def openai_tools(self) -> list[dict]:
        """Return OpenAI function-calling descriptors for every tool."""
        return [tool.openai_tool() for tool in self._tools.values()]

    def gemini_tools(self) -> list[dict]:
        """Return Gemini function-calling descriptors for every tool."""
        return [tool.gemini_tool() for tool in self._tools.values()]

    async def execute(
        self,
        name: str,
        *,
        org_id: int,
        user_id: Optional[int] = None,
        idempotency_key: Optional[str] = None,
        **kwargs: Any,
    ) -> ToolResult:
        tool = self.get(name)
        if tool is None:
            return ToolResult(
                ok=False,
                error=f"Tool '{name}' is not registered",
                audit={"tool": name, "stage": "lookup"},
            )
        return await tool.execute(
            org_id=org_id,
            user_id=user_id,
            idempotency_key=idempotency_key,
            **kwargs,
        )
