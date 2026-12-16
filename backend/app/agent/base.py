"""
Agentic AI base tool contracts for Mteja-AI.

Every tool is:
  * organisation-scoped (org_id is always required and enforced)
  * permission-classified (READ / WRITE / HIGH_IMPACT)
  * input-validated through a pydantic schema
  * audited (returns an auditable ToolResult)
  * idempotent-aware (supports an idempotency key)

Tools never fake success: a result is ok only when the underlying
database/external operation confirms it.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, Field

# Register all SQLAlchemy models so cross-model relationships (e.g.
# User.organization -> Organization) resolve before tools issue queries.
import app.models  # noqa: F401
import app.models.organization  # noqa: F401
import app.models.user  # noqa: F401

logger = __import__("logging").getLogger(__name__)


class ToolPermission(str, Enum):
    READ = "read"
    WRITE = "write"
    HIGH_IMPACT = "high_impact"


@dataclass
class ToolResult:
    """Structured result of a tool execution."""

    ok: bool
    data: Any = None
    error: Optional[str] = None
    action_id: Optional[int] = None
    requires_approval: bool = False
    applied: bool = False
    duplicate: bool = False
    execution_time_ms: int = 0
    audit: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "data": self.data,
            "error": self.error,
            "action_id": self.action_id,
            "requires_approval": self.requires_approval,
            "applied": self.applied,
            "duplicate": self.duplicate,
            "execution_time_ms": self.execution_time_ms,
            "audit": self.audit,
        }


class ToolInput(BaseModel):
    """Base input: every tooling call carries organisation + user context."""

    org_id: int = Field(..., description="Owning organisation (tenant) id.")
    user_id: Optional[int] = Field(
        None, description="User requesting the action (for audit/approval)."
    )
    idempotency_key: Optional[str] = Field(
        None,
        description="Idempotency key for WRITE/HIGH_IMPACT operations.",
    )


class BaseTool(ABC):
    """Abstract contract every agent tool must implement."""

    name: str
    description: str
    permission: ToolPermission = ToolPermission.READ
    # When True, duplicate executions with the same idempotency key are detected.
    idempotent: bool = False
    input_schema: type[ToolInput] = ToolInput

    # ------------------------------------------------------------------ #
    # OpenAI function-calling descriptor
    # ------------------------------------------------------------------ #
    def openai_tool(self) -> dict:
        schema = self.input_schema.model_json_schema()
        # Strip org/user/audit plumbing from the schema presented to the LLM;
        # the orchestrator injects them server-side.
        props = dict(schema.get("properties", {}))
        for forbidden in ("org_id", "user_id", "idempotency_key"):
            props.pop(forbidden, None)
        required = [k for k in schema.get("required", []) if k in props]
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": props,
                    "required": required,
                    "additionalProperties": False,
                },
            },
        }

    # ------------------------------------------------------------------ #
    # Gemini function-calling descriptor
    # ------------------------------------------------------------------ #
    def gemini_tool(self) -> dict:
        schema = self.input_schema.model_json_schema()
        props = dict(schema.get("properties", {}))
        for forbidden in ("org_id", "user_id", "idempotency_key"):
            props.pop(forbidden, None)
        required = [k for k in schema.get("required", []) if k in props]
        return {
            "name": self.name,
            "description": self.description,
            "parameters": {
                "type": "object",
                "properties": props,
                "required": required,
                "additionalProperties": False,
            },
        }

    # ------------------------------------------------------------------ #
    # Execution entry point (implemented by subclasses)
    # ------------------------------------------------------------------ #
    @abstractmethod
    async def run(
        self,
        *,
        org_id: int,
        user_id: Optional[int] = None,
        idempotency_key: Optional[str] = None,
        **kwargs: Any,
    ) -> ToolResult:
        """Execute the tool.

        Must return ok=True only when the underlying operation is confirmed.
        Never fabricate data or pretend success.
        """
        raise NotImplementedError

    async def execute(
        self,
        *,
        org_id: int,
        user_id: Optional[int] = None,
        idempotency_key: Optional[str] = None,
        **kwargs: Any,
    ) -> ToolResult:
        """Validated, timed, audited wrapper around run()."""
        start = datetime.now(timezone.utc)
        # Validate input through the pydantic schema.
        try:
            self.input_schema(
                org_id=org_id,
                user_id=user_id,
                idempotency_key=idempotency_key,
                **kwargs,
            )
        except Exception as exc:  # pydantic ValidationError
            return ToolResult(
                ok=False,
                error=f"Input validation failed: {exc}",
                execution_time_ms=_elapsed_ms(start),
                audit={"tool": self.name, "stage": "validation"},
            )
        try:
            result = await self.run(
                org_id=org_id,
                user_id=user_id,
                idempotency_key=idempotency_key,
                **kwargs,
            )
        except Exception as exc:
            logger.exception("Tool %s raised an exception", self.name)
            return ToolResult(
                ok=False,
                error=f"Tool execution failed: {exc}",
                execution_time_ms=_elapsed_ms(start),
                audit={"tool": self.name, "stage": "execution", "exception": type(exc).__name__},
            )
        result.execution_time_ms = _elapsed_ms(start)
        result.audit.setdefault("tool", self.name)
        result.audit.setdefault("permission", self.permission.value)
        return result


def _elapsed_ms(start: datetime) -> int:
    return int((datetime.now(timezone.utc) - start).total_seconds() * 1000)
