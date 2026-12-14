from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.stock import Stock
from app.models.stock_action import StockPricingAction
from app.models.user import User
from app.schemas.stock import DiscountProposalRequest, StockActionResponse, StockCreate, StockResponse, StockUpdate
from app.services.inventory_pricing_service import InventoryPricingService

router = APIRouter(tags=["Stock"])


@router.post("/", response_model=StockResponse, status_code=status.HTTP_201_CREATED)
async def create_stock(
    data: StockCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stock = Stock(
        organization_id=current_user.organization_id,
        **data.model_dump(by_alias=False),
    )
    if hasattr(data, "class_name"):
        stock.class_name = data.class_name
    _validate_stock_pricing(stock)
    db.add(stock)
    await db.commit()
    await db.refresh(stock)
    return stock


@router.get("/", response_model=list[StockResponse])
async def list_stock(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Stock).where(Stock.organization_id == current_user.organization_id).order_by(Stock.id))
    return result.scalars().all()


@router.get("/{stock_id}", response_model=StockResponse)
async def get_stock(
    stock_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await _get_stock(stock_id, current_user, db)


async def _get_stock(stock_id: int, current_user: User, db: AsyncSession) -> Stock:
    result = await db.execute(select(Stock).where(
        Stock.id == stock_id,
        Stock.organization_id == current_user.organization_id,
    ))
    stock = result.scalar_one_or_none()
    if stock is None:
        raise HTTPException(status_code=404, detail="Stock item not found")
    return stock


def _validate_stock_pricing(stock: Stock) -> None:
    min_p = stock.min_selling_price
    max_p = stock.max_selling_price
    price = stock.price
    if min_p is not None and max_p is not None and min_p > max_p:
        raise HTTPException(status_code=400, detail="min_selling_price cannot be greater than max_selling_price")
    if min_p is not None and price < min_p:
        raise HTTPException(status_code=400, detail="price cannot be below min_selling_price")
    if max_p is not None and price > max_p:
        raise HTTPException(status_code=400, detail="price cannot be above max_selling_price")
    if stock.max_discount_percent is not None and (stock.max_discount_percent < 0 or stock.max_discount_percent > 100):
        raise HTTPException(status_code=400, detail="max_discount_percent must be between 0 and 100")
    if stock.default_selling_price is not None:
        d = stock.default_selling_price
        if min_p is not None and d < min_p:
            raise HTTPException(status_code=400, detail="default_selling_price cannot be below min_selling_price")
        if max_p is not None and d > max_p:
            raise HTTPException(status_code=400, detail="default_selling_price cannot be above max_selling_price")


@router.patch("/{stock_id}", response_model=StockResponse)
async def update_stock(
    stock_id: int,
    data: StockUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stock = await _get_stock(stock_id, current_user, db)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(stock, field, value)
    _validate_stock_pricing(stock)
    await db.commit()
    await db.refresh(stock)
    return stock


@router.delete("/{stock_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_stock(
    stock_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stock = await _get_stock(stock_id, current_user, db)
    await db.delete(stock)
    await db.commit()


# ---------------- Agentic AI inventory & pricing ----------------

@router.get("/ai/summary")
async def ai_inventory_summary(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await InventoryPricingService.inventory_summary(db, organization_id=current_user.organization_id)


@router.get("/ai/recommendations")
async def ai_discount_recommendations(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Stock).where(Stock.organization_id == current_user.organization_id).order_by(Stock.id))
    items = result.scalars().all()
    recs = [InventoryPricingService.recommend_discount(s) for s in items]
    # prioritize actionable ones
    recs.sort(key=lambda r: (r["discount_percent"] == "0.00", r["name"]))
    return {"recommendations": recs}


@router.post("/{stock_id}/ai/recommend")
async def ai_recommend_for_stock(
    stock_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stock = await _get_stock(stock_id, current_user, db)
    return InventoryPricingService.recommend_discount(stock)


@router.post("/{stock_id}/ai/discount")
async def ai_apply_or_propose_discount(
    stock_id: int,
    payload: DiscountProposalRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    mode = payload.mode
    require_approval = (mode != "controlled_automation") or (not payload.apply_now)
    # default safe mode
    if mode not in {"recommendation_only", "approval_required", "controlled_automation"}:
        raise HTTPException(status_code=400, detail="Invalid mode")
    if mode == "recommendation_only":
        require_approval = True
    result = await InventoryPricingService.apply_discount(
        db,
        organization_id=current_user.organization_id,
        stock_id=stock_id,
        user_id=current_user.id,
        discount_percent=payload.discount_percent,
        reason=payload.reason,
        mode=mode,
        idempotency_key=payload.idempotency_key,
        require_approval=require_approval,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Unable to process discount"))
    return result


@router.get("/ai/actions", response_model=list[StockActionResponse])
async def list_ai_actions(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(StockPricingAction)
        .where(StockPricingAction.organization_id == current_user.organization_id)
        .order_by(StockPricingAction.created_at.desc())
        .limit(100)
    )
    return result.scalars().all()


@router.post("/ai/actions/{action_id}/approve")
async def approve_ai_action(
    action_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await InventoryPricingService.approve_action(db, organization_id=current_user.organization_id, action_id=action_id, user_id=current_user.id)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Unable to approve action"))
    return result


@router.post("/ai/actions/{action_id}/reject")
async def reject_ai_action(
    action_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await InventoryPricingService.reject_action(db, organization_id=current_user.organization_id, action_id=action_id)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Unable to reject action"))
    return result


@router.post("/ai/actions/{action_id}/restore")
async def restore_ai_action(
    action_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await InventoryPricingService.restore_previous_price(db, organization_id=current_user.organization_id, action_id=action_id)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Unable to restore price"))
    return result
