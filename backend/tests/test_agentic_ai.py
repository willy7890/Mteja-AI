"""
Agentic AI integration / unit tests for Mteja-AI.

These tests exercise real behaviour against the configured PostgreSQL
database (the same Neon database the application uses) and against the
pure pricing/tooling logic. No AI responses are faked and no tool
execution is simulated.
"""

from __future__ import annotations

import asyncio
import os
from decimal import Decimal

import asyncpg
import pytest
from dotenv import load_dotenv

load_dotenv('.env')

from app.agent.tools.inventory import (
    AnalyzeStock,
    GetBusinessSummary,
    GetInventory,
    GetProductDetails,
    GetProductProfitability,
)
from app.agent.tools.pricing import (
    CalculateDiscount,
    CreateStockAlert,
    RecommendProductPrice,
    UpdateProductPrice,
)
from app.agent.orchestrator import AgentOrchestrator
from app.agent.memory import MemoryManager
from app.agent.provider import get_provider
from app.core.config import settings
from app.models.stock import Stock
from app.models.stock_action import StockPricingAction
from app.services.inventory_pricing_service import InventoryPricingService
from app.services.language_detection_service import LanguageDetectionService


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


async def _create_stock(conn, org_id, overrides=None) -> int:
    data = dict(
        organization_id=org_id,
        name="Test Tea",
        sku="TEA-001",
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
        "DELETE FROM stock_pricing_actions WHERE organization_id = $1", org_id
    )
    await conn.execute(
        "DELETE FROM stock WHERE organization_id = $1 AND sku LIKE 'TEST-%' ", org_id
    )


# --------------------------------------------------------------------------- #
# 4. Database migrations
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_migrations_at_head(event_loop):
    conn = await _connect()
    try:
        version = await conn.fetchval("SELECT version_num FROM alembic_version")
        assert version == "20261214_agentic_inventory_pricing", version
        # stock.sku must exist (the originally-reported missing column)
        col = await conn.fetchval(
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_schema='public' AND table_name='stock' AND column_name='sku'"
        )
        assert col == 1
    finally:
        await conn.close()


# --------------------------------------------------------------------------- #
# 1-3. Stock creation / retrieval / updates (via SQLAlchemy models)
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_stock_create_retrieve_update(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)

        # retrieval through SQLAlchemy model
        from sqlalchemy import select
        from app.core.database import AsyncSessionLocal
        async with AsyncSessionLocal() as db:
            res = await db.execute(
                select(Stock).where(Stock.id == stock_id, Stock.organization_id == org_id)
            )
            s = res.scalar_one_or_none()
        assert s is not None
        assert s.name == "Test Tea"
        assert s.quantity == 100

        # update through model
        async with AsyncSessionLocal() as db:
            res = await db.execute(
                select(Stock).where(Stock.id == stock_id, Stock.organization_id == org_id)
            )
            s = res.scalar_one()
            s.quantity = 150
            await db.commit()
        assert int(s.quantity) == 150
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# --------------------------------------------------------------------------- #
# 5. Organization isolation
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_organization_isolation(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)

        # Same org can read.
        res = await GetProductDetails().execute(org_id=org_id, user_id=1, product_id=stock_id)
        assert res.ok is True
        assert res.data["name"] == "Test Tea"

        # A different org cannot read it.
        other = await _connect()
        try:
            rows = await other.fetch(
                "SELECT id FROM organizations WHERE id <> $1 LIMIT 1", org_id
            )
            assert rows, "need a second org for isolation test"
            other_org = int(rows[0]["id"])
        finally:
            await other.close()

        res2 = await GetProductDetails().execute(org_id=other_org, user_id=1, product_id=stock_id)
        assert res2.ok is False
        assert "not found" in res2.error
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# --------------------------------------------------------------------------- #
# 6. AI inventory summary
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_ai_inventory_summary(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        await _create_stock(conn, org_id)
        summary = await GetBusinessSummary().execute(org_id=org_id, user_id=1)
        assert summary.ok is True
        assert summary.data["total_products"] >= 1
        assert "inventory_value" in summary.data
        assert "low_stock_count" in summary.data
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# --------------------------------------------------------------------------- #
# 7. AI stock recommendations
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_ai_stock_recommendations(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)
        rec = await RecommendProductPrice().execute(org_id=org_id, user_id=1, product_id=stock_id)
        assert rec.ok is True
        d = rec.data
        assert d["current_price"] == "2500.00"
        assert d["max_discount_percent"] == "10.00"
        assert d["buying_price"] == "2000.00"
        # recommended price never below buying price nor below min selling price
        proposed = Decimal(d["proposed_price"])
        assert proposed >= Decimal("2000.00")
        assert proposed >= Decimal("2200.00")
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# --------------------------------------------------------------------------- #
# 8. Pricing calculations
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_pricing_calculations(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)
        # 10% off 2500 = 2250, within limits
        res = await CalculateDiscount().execute(org_id=org_id, user_id=1, product_id=stock_id,
                                                discount_percent=Decimal("10"))
        assert res.ok is True
        assert res.data["proposed_price"] == "2250.00"
        assert res.data["discount_percent"] == "10.00"
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# --------------------------------------------------------------------------- #
# 9. Discount restrictions
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_discount_restrictions(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)

        # Above max discount (10%) -> blocked
        res = await CalculateDiscount().execute(org_id=org_id, user_id=1, product_id=stock_id,
                                                discount_percent=Decimal("50"))
        assert res.ok is False
        assert "exceeds configured max discount" in res.error

        # Target below buying price floor -> blocked.
        # Use a product whose max discount (50%) is large enough to reach
        # below the buying price (2000), so the floor check is exercised.
        floor_stock_id = await _create_stock(
            conn, org_id,
            overrides=dict(name="Floor Tea", sku="TEA-FLOOR", max_discount_percent=Decimal("50.00")),
        )
        res = await CalculateDiscount().execute(org_id=org_id, user_id=1, product_id=floor_stock_id,
                                                discount_percent=Decimal("30"))
        # 30% off 2500 = 1750 < buying price 2000 -> blocked by floor
        assert res.ok is False
        err = (res.error or "").lower()
        assert "buying" in err or "floor" in err or "below" in err
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# --------------------------------------------------------------------------- #
# 10. Tool calling (read tools return real structured data)
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_tool_calling(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)

        inventory = await GetInventory().execute(org_id=org_id, user_id=1)
        assert inventory.ok is True
        assert inventory.data["count"] >= 1
        assert any(p["id"] == stock_id for p in inventory.data["products"])

        details = await GetProductDetails().execute(org_id=org_id, user_id=1, product_id=stock_id)
        assert details.ok is True
        assert details.data["sku"] == "TEA-001"

        analysis = await AnalyzeStock().execute(org_id=org_id, user_id=1)
        assert analysis.ok is True
        assert analysis.data["total_products"] >= 1

        profitability = await GetProductProfitability().execute(org_id=org_id, user_id=1,
                                                                product_id=stock_id)
        assert profitability.ok is True
        assert profitability.data["profitable"] is True
        assert profitability.data["profit_per_unit"] == "500.00"
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# --------------------------------------------------------------------------- #
# 11-12. Tool execution (write creates a pending approval action; not auto-applied)
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_tool_execution_requires_approval(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)

        # Price change is HIGH_IMPACT: proposes, requires approval, not applied.
        res = await UpdateProductPrice().execute(
            org_id=org_id, user_id=1, product_id=stock_id,
            new_price=Decimal("2300.00"), reason="AI recommended",
        )
        assert res.ok is True
        assert res.applied is False
        assert res.requires_approval is True

        # Price in DB unchanged (not auto-applied)
        from sqlalchemy import select
        from app.core.database import AsyncSessionLocal
        async with AsyncSessionLocal() as db:
            q = await db.execute(select(Stock).where(Stock.id == stock_id))
            s = q.scalar_one()
        assert Decimal(str(s.price)) == Decimal("2500.00")

        # A pending action row exists
        async with AsyncSessionLocal() as db:
            q = await db.execute(
                select(StockPricingAction).where(
                    StockPricingAction.stock_id == stock_id,
                    StockPricingAction.organization_id == org_id,
                    StockPricingAction.status == "pending",
                )
            )
            action = q.scalar_one_or_none()
        assert action is not None
        assert action.proposed_price == Decimal("2300.00")
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# --------------------------------------------------------------------------- #
# 12b. Approval workflow (approve applies; reject does not)
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_approval_workflow(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)

        from sqlalchemy import select
        from app.core.database import AsyncSessionLocal

        # Propose a price change (creates a pending action).
        res = await UpdateProductPrice().execute(
            org_id=org_id, user_id=1, product_id=stock_id,
            new_price=Decimal("2300.00"), reason="for approval test",
        )
        assert res.ok is True and res.requires_approval is True

        async with AsyncSessionLocal() as db:
            q = await db.execute(
                select(StockPricingAction).where(
                    StockPricingAction.stock_id == stock_id,
                    StockPricingAction.status == "pending",
                    StockPricingAction.organization_id == org_id,
                )
            )
            action = q.scalar_one()
        assert action is not None

        # Approve -> price applied.
        from app.services.inventory_pricing_service import InventoryPricingService
        async with AsyncSessionLocal() as db:
            approved = await InventoryPricingService.approve_action(
                db, organization_id=org_id, action_id=action.id, user_id=1
            )
        assert approved["ok"] is True
        assert approved["applied"] is True
        async with AsyncSessionLocal() as db:
            q = await db.execute(select(Stock).where(Stock.id == stock_id))
            s = q.scalar_one()
        assert Decimal(str(s.price)) == Decimal("2300.00")

        # Reject a fresh pending action -> not applied.
        res2 = await UpdateProductPrice().execute(
            org_id=org_id, user_id=1, product_id=stock_id,
            new_price=Decimal("2400.00"), reason="to reject",
        )
        async with AsyncSessionLocal() as db:
            q = await db.execute(
                select(StockPricingAction).where(
                    StockPricingAction.stock_id == stock_id,
                    StockPricingAction.status == "pending",
                ).order_by(StockPricingAction.id.desc())
            )
            action2 = q.scalar_one()
        rejected = await InventoryPricingService.reject_action(
            db, organization_id=org_id, action_id=action2.id
        )
        assert rejected["ok"] is True
        assert rejected["status"] == "rejected"
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# --------------------------------------------------------------------------- #
# 13. Failed tool execution (unknown product)
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_failed_tool_execution(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        res = await GetProductDetails().execute(org_id=org_id, user_id=1, product_id=999999)
        assert res.ok is False
        assert res.error is not None
        assert "not found" in res.error
    finally:
        await conn.close()


# --------------------------------------------------------------------------- #
# 14. Duplicate execution prevention (idempotency)
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_duplicate_execution_prevention(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        stock_id = await _create_stock(conn, org_id)
        key = "idem-test-123"
        r1 = await UpdateProductPrice().execute(
            org_id=org_id, user_id=1, product_id=stock_id,
            new_price=Decimal("2600.00"), reason="idem", idempotency_key=key,
        )
        r2 = await UpdateProductPrice().execute(
            org_id=org_id, user_id=1, product_id=stock_id,
            new_price=Decimal("2600.00"), reason="idem", idempotency_key=key,
        )
        assert r1.ok is True
        assert r2.ok is True
        assert r2.duplicate is True
        assert r2.data.get("action_id") == r1.data.get("action_id")
    finally:
        await _cleanup_stock(conn, org_id)
        await conn.close()


# --------------------------------------------------------------------------- #
# 15. Conversation memory (organization scoped)
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_conversation_memory_scoped(event_loop):
    conn = await _connect()
    try:
        org_id = await _org_id(conn)
        mem = MemoryManager(org_id)
        prefs = await mem.merchant_preferences()
        assert prefs.get("name") is not None
        # history for a non-existent conversation returns [] (no leak)
        hist = await mem.conversation_messages(999999, max_messages=5)
        assert hist == []
    finally:
        await conn.close()


# --------------------------------------------------------------------------- #
# 16. Kiswahili conversations
# --------------------------------------------------------------------------- #
def test_kiswahili_conversation():
    det = LanguageDetectionService.detect("Nataka kuona bei za bidhaa zote.")
    assert det["language"] == "swahili" or det["dominant_language"] == "swahili"


# --------------------------------------------------------------------------- #
# 17. English conversations
# --------------------------------------------------------------------------- #
def test_english_conversation():
    det = LanguageDetectionService.detect("What is the price of this product?")
    assert det["language"] == "english" or det["dominant_language"] == "english"


# --------------------------------------------------------------------------- #
# Orchestrator honest error when LLM not configured
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_orchestrator_llm_not_configured(event_loop):
    orch = AgentOrchestrator()
    result = await orch.run(org_id=1, user_id=1, conversation_id=None,
                            message="Nataka nipunguze bei ya bidhaa.")
    assert result["ok"] is False
    assert result["error"] == "llm_not_configured"
    assert "OPENAI_API_KEY" in result["reply"]
    health = await get_provider("openai").health_check()
    assert health["provider"] == "openai"
    assert "configured" in health
