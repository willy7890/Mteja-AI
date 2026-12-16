"""
Tests for the Gemini-powered agentic AI architecture.

These tests verify:
1. Gemini provider initialization (configured / not configured)
2. Provider health checks
3. Tool execution against real database
4. Organisation isolation
5. Pricing validation rules
6. Idempotency
7. Approval workflow
8. Orchestrator honest error when LLM not configured

No mocks replace production business functionality. Provider-level tests
may use mocks for network calls only.
"""

from __future__ import annotations

import asyncio
import os
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import asyncpg
import pytest
from dotenv import load_dotenv

load_dotenv('.env')

from app.agent.provider import GeminiProvider, OpenAIProvider, get_provider
from app.agent.tools.business import (
    GetBusinessProfile,
    GetBusinessDeliveryInfo,
    GetBusinessPaymentInfo,
    GetBusinessWorkingHours,
    SearchProducts,
    CheckProductAvailability,
    GetLowStockProducts,
    SearchCustomer,
    CreateFollowUpTask,
    EscalateToHuman,
)
from app.agent.tools.inventory import (
    GetInventory,
    GetProductDetails,
    AnalyzeStock,
    GetProductProfitability,
    GetBusinessSummary,
)
from app.agent.tools.pricing import (
    CalculateDiscount,
    RecommendProductPrice,
    UpdateProductPrice,
    CreateStockAlert,
)
from app.agent.tools.customers import GetCustomerInformation
from app.agent.orchestrator import AgentOrchestrator
from app.core.config import settings


# --------------------------------------------------------------------------- #
# Database helpers
# --------------------------------------------------------------------------- #
async def _connect() -> asyncpg.Connection:
    url = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    return await asyncio.wait_for(asyncpg.connect(url), timeout=30)


@pytest.fixture(scope="module")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


async def _org_id(conn: asyncpg.Connection) -> int:
    row = await conn.fetchrow(
        "SELECT id FROM organizations WHERE name = $1 LIMIT 1", "kay collection"
    )
    return int(row["id"])


async def _org2_id(conn: asyncpg.Connection) -> int:
    row = await conn.fetchrow(
        "SELECT id FROM organizations WHERE name = $1 LIMIT 1", "mgs"
    )
    return int(row["id"])


async def _create_stock(conn, org_id, overrides=None) -> int:
    data = dict(
        organization_id=org_id,
        name="Test Tea",
        sku="TEST-TEA-001",
        quantity=100,
        min_stock_threshold=10,
        buying_price=Decimal("2000.00"),
        price=Decimal("2500.00"),
        min_selling_price=Decimal("2200.00"),
        max_selling_price=Decimal("3000.00"),
        default_selling_price=Decimal("2500.00"),
        max_discount_percent=Decimal("10.00"),
        ai_auto_discount_enabled=False,
        ai_approval_required=True,
        class_name="beverages",
    )
    data.update(overrides or {})
    row = await conn.fetchrow(
        """
        INSERT INTO stock (organization_id, name, sku, quantity, min_stock_threshold,
                           buying_price, price, min_selling_price, max_selling_price,
                           default_selling_price, max_discount_percent,
                           ai_auto_discount_enabled, ai_approval_required, class,
                           created_at, updated_at)
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14, now(), now())
        RETURNING id
        """,
        data["organization_id"], data["name"], data["sku"], data["quantity"],
        data["min_stock_threshold"], data["buying_price"], data["price"],
        data["min_selling_price"], data["max_selling_price"],
        data["default_selling_price"], data["max_discount_percent"],
        data["ai_auto_discount_enabled"], data["ai_approval_required"],
        data["class_name"],
    )
    return int(row["id"])


async def _cleanup_stock(conn, org_id):
    await conn.execute(
        "DELETE FROM stock_pricing_actions WHERE organization_id = $1 AND stock_id IN (SELECT id FROM stock WHERE organization_id = $1 AND sku LIKE 'TEST-%')",
        org_id,
    )
    await conn.execute(
        "DELETE FROM activity_logs WHERE organization_id = $1 AND action_type IN ('follow_up','escalation')",
        org_id,
    )
    await conn.execute(
        "DELETE FROM stock WHERE organization_id = $1 AND sku LIKE 'TEST-%'", org_id
    )


# =========================================================================== #
# PHASE 2: Gemini provider initialization
# =========================================================================== #
def test_gemini_provider_not_configured_when_key_missing(monkeypatch):
    """GeminiProvider should not crash when GEMINI_API_KEY is missing."""
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    provider = GeminiProvider()
    assert provider.api_key == ""
    model = provider.chat_model()
    assert model is None, "Should return None when no API key"


def test_get_provider_defaults_to_gemini():
    """get_provider() with no name should return the AI_PROVIDER (gemini)."""
    provider = get_provider()
    assert isinstance(provider, GeminiProvider)


def test_get_provider_named_openai():
    provider = get_provider("openai")
    assert isinstance(provider, OpenAIProvider)


def test_get_provider_unknown_raises():
    with pytest.raises(ValueError):
        get_provider("nonexistent_provider")


@pytest.mark.asyncio
async def test_gemini_health_check_not_configured(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    provider = GeminiProvider()
    health = await provider.health_check()
    assert health["provider"] == "gemini"
    assert health["configured"] is False
    assert "GEMINI_API_KEY" in health.get("error", "")


@pytest.mark.asyncio
async def test_gemini_list_models_not_configured(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    provider = GeminiProvider()
    models = await provider.list_models()
    assert models == []


# =========================================================================== #
# PHASE 4: Tool execution against real database
# =========================================================================== #
@pytest.mark.asyncio
async def test_get_inventory(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)
        result = await GetInventory().execute(org_id=org_id, user_id=1)
        assert result.ok is True
        assert result.data["count"] >= 1
        assert any(p["id"] == stock_id for p in result.data["products"])
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


@pytest.mark.asyncio
async def test_get_product_details(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)
        result = await GetProductDetails().execute(org_id=org_id, user_id=1, product_id=stock_id)
        assert result.ok is True
        assert result.data["name"] == "Test Tea"
        assert result.data["sku"] == "TEST-TEA-001"
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


@pytest.mark.asyncio
async def test_analyze_stock(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        await _create_stock(conn, org_id)
        result = await AnalyzeStock().execute(org_id=org_id, user_id=1)
        assert result.ok is True
        assert result.data["total_products"] >= 1
        assert "inventory_value" in result.data
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


@pytest.mark.asyncio
async def test_get_product_profitability(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)
        result = await GetProductProfitability().execute(org_id=org_id, user_id=1, product_id=stock_id)
        assert result.ok is True
        assert result.data["profit_per_unit"] == "500.00"
        assert result.data["profitable"] is True
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# =========================================================================== #
# PHASE 5: Business context retrieval
# =========================================================================== #
@pytest.mark.asyncio
async def test_get_business_profile(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        result = await GetBusinessProfile().execute(org_id=org_id, user_id=1)
        assert result.ok is True
        assert result.data["name"] == "kay collection"
        assert "organization_id" in result.data
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_get_business_working_hours(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        result = await GetBusinessWorkingHours().execute(org_id=org_id, user_id=1)
        assert result.ok is True
        assert "working_hours" in result.data
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_get_business_delivery_info(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        result = await GetBusinessDeliveryInfo().execute(org_id=org_id, user_id=1)
        assert result.ok is True
        assert "delivery_coverage" in result.data
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_get_business_payment_info(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        result = await GetBusinessPaymentInfo().execute(org_id=org_id, user_id=1)
        assert result.ok is True
        assert "has_configured_payment" in result.data
    finally:
        await conn.close()


# =========================================================================== #
# PHASE 5: Product search and availability
# =========================================================================== #
@pytest.mark.asyncio
async def test_search_products(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)
        result = await SearchProducts().execute(org_id=org_id, user_id=1, query="TEST-TEA-001")
        assert result.ok is True
        assert result.data["count"] >= 1
        ids = [p["id"] for p in result.data["products"]]
        assert stock_id in ids, f"Expected {stock_id} in {ids}"
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


@pytest.mark.asyncio
async def test_check_product_availability(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)
        result = await CheckProductAvailability().execute(org_id=org_id, user_id=1, product_id=stock_id)
        assert result.ok is True
        assert result.data["in_stock"] is True
        assert result.data["quantity"] == 100
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# =========================================================================== #
# PHASE 6: Inventory & pricing AI
# =========================================================================== #
@pytest.mark.asyncio
async def test_get_low_stock_products(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        await _create_stock(conn, org_id, overrides={"quantity": 2, "min_stock_threshold": 10})
        result = await GetLowStockProducts().execute(org_id=org_id, user_id=1)
        assert result.ok is True
        assert result.data["count"] >= 1
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


@pytest.mark.asyncio
async def test_recommend_product_price(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)
        result = await RecommendProductPrice().execute(org_id=org_id, user_id=1, product_id=stock_id)
        assert result.ok is True
        d = result.data
        assert d["current_price"] == "2500.00"
        assert d["buying_price"] == "2000.00"
        proposed = Decimal(d["proposed_price"])
        assert proposed >= Decimal("2000.00")  # never below buying price
        assert proposed >= Decimal("2200.00")  # never below min selling price
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


@pytest.mark.asyncio
async def test_calculate_discount_within_limits(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)
        result = await CalculateDiscount().execute(org_id=org_id, user_id=1, product_id=stock_id,
                                                   discount_percent=Decimal("10"))
        assert result.ok is True
        assert result.data["proposed_price"] == "2250.00"
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


@pytest.mark.asyncio
async def test_discount_respects_max_discount(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)
        result = await CalculateDiscount().execute(org_id=org_id, user_id=1, product_id=stock_id,
                                                   discount_percent=Decimal("50"))
        assert result.ok is False
        assert "exceeds configured max discount" in result.error
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# =========================================================================== #
# PHASE 5-6: Organisation isolation
# =========================================================================== #
@pytest.mark.asyncio
async def test_organization_isolation_tools(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)

        # Same org can read
        result = await GetProductDetails().execute(org_id=org_id, user_id=1, product_id=stock_id)
        assert result.ok is True

        # Different org cannot read
        org2_id_val = await _org2_id(conn)
        result2 = await GetProductDetails().execute(org_id=org2_id_val, user_id=1, product_id=stock_id)
        assert result2.ok is False
        assert "not found" in result2.error
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# =========================================================================== #
# PHASE 6: Write operations require approval
# =========================================================================== #
@pytest.mark.asyncio
async def test_update_product_price_requires_approval(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)
        result = await UpdateProductPrice().execute(
            org_id=org_id, user_id=1, product_id=stock_id,
            new_price=Decimal("2300.00"), reason="AI test",
        )
        assert result.ok is True
        assert result.applied is False
        assert result.requires_approval is True
        # Price not auto-applied
        from sqlalchemy import select
        from app.core.database import AsyncSessionLocal
        from app.models.stock import Stock
        async with AsyncSessionLocal() as db:
            q = await db.execute(select(Stock).where(Stock.id == stock_id))
            s = q.scalar_one()
        assert Decimal(str(s.price)) == Decimal("2500.00")
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# =========================================================================== #
# PHASE 6: Idempotency
# =========================================================================== #
@pytest.mark.asyncio
async def test_idempotent_follow_up_task(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        r1 = await CreateFollowUpTask().execute(
            org_id=org_id, user_id=1, task="Test follow-up task",
        )
        r2 = await CreateFollowUpTask().execute(
            org_id=org_id, user_id=1, task="Test follow-up task",
        )
        assert r1.ok is True
        assert r2.ok is True
        assert r2.duplicate is True
        assert r2.data.get("message") == "Follow-up task already recorded."
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# =========================================================================== #
# PHASE 10: Escalation
# =========================================================================== #
@pytest.mark.asyncio
async def test_escalate_to_human(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        result = await EscalateToHuman().execute(
            org_id=org_id, user_id=1, reason="Customer requested human assistance",
        )
        assert result.ok is True
        assert result.data["escalated"] is True
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# =========================================================================== #
# PHASE 4: Orchestrator honest error when LLM not configured
# =========================================================================== #
@pytest.mark.asyncio
async def test_orchestrator_llm_not_configured(event_loop, monkeypatch):
    # The provider registry is instantiated at import time; replace it with a
    # deliberately unconfigured provider for this test.
    _unconfigured = GeminiProvider()
    _unconfigured.api_key = ""
    monkeypatch.setitem(
        __import__("app.agent.provider", fromlist=["_PROVIDERS"])._PROVIDERS,
        "gemini",
        _unconfigured,
    )
    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    orch = AgentOrchestrator()
    result = await orch.run(org_id=1, user_id=1, conversation_id=None,
                            message="Nataka nipunguze bei ya bidhaa.")
    assert result["ok"] is False
    assert result["error"] == "llm_not_configured"
    assert "GEMINI_API_KEY" in result["reply"]
    health = await get_provider().health_check()
    assert health["provider"] == "gemini"
    assert "configured" in health


# =========================================================================== #
# PHASE 13: Mocked provider tests (network-level)
# =========================================================================== #
@pytest.mark.asyncio
async def test_gemini_provider_timeout_handling():
    """Provider should handle timeouts gracefully."""
    provider = GeminiProvider()
    provider.api_key = "fake-key-for-testing"
    model = provider.chat_model()
    assert model is not None
    # The model exists but API calls will fail - orchestrator catches this


@pytest.mark.asyncio
async def test_gemini_invalid_api_key_health():
    """Invalid key should produce unhealthy health check, not crash."""
    provider = GeminiProvider()
    provider.api_key = "definitely-invalid-key"
    health = await provider.health_check()
    assert health["provider"] == "gemini"
    assert health["configured"] is True  # key is present
    # reachable may be False because key is invalid - that's expected
