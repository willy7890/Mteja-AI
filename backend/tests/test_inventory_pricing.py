from decimal import Decimal

from app.services.inventory_pricing_service import InventoryPricingService


class FakeStock:
    pass


def make_stock(**kwargs):
    defaults = dict(
        id=1,
        organization_id=1,
        name="Sugar",
        quantity=50,
        min_stock_threshold=5,
        buying_price=Decimal("2500.00"),
        price=Decimal("3500.00"),
        min_selling_price=Decimal("2800.00"),
        max_selling_price=Decimal("4000.00"),
        default_selling_price=Decimal("3500.00"),
        max_discount_percent=Decimal("15.00"),
        ai_auto_discount_enabled=False,
        ai_approval_required=True,
        class_name="grocery",
        expiry_date=None,
    )
    defaults.update(kwargs)
    s = FakeStock()
    for k, v in defaults.items():
        setattr(s, k, v)
    return s


def test_discount_respects_min_selling_price():
    stock = make_stock()
    # 25% off 3500 = 2625, below min 2800 (and also above max discount) - must be blocked
    decision = InventoryPricingService.calculate_discount_price(stock, Decimal("25"))
    assert decision.allowed is False
    assert ("below" in decision.reason.lower()) or ("max allowed discount" in decision.reason.lower())


def test_discount_respects_max_discount_percent():
    stock = make_stock(max_discount_percent=Decimal("10.00"))
    decision = InventoryPricingService.calculate_discount_price(stock, Decimal("15"))
    assert decision.allowed is False
    assert "max allowed discount" in decision.reason


def test_discount_calculates_within_limits():
    stock = make_stock()
    decision = InventoryPricingService.calculate_discount_price(stock, Decimal("10"))
    assert decision.allowed is True
    assert decision.proposed_price == Decimal("3150.00")
    assert decision.discount_percent == Decimal("10.00")


def test_cannot_sell_below_buying_price_floor():
    stock = make_stock(min_selling_price=Decimal("2000.00"), buying_price=Decimal("2500.00"), price=Decimal("2600.00"), max_discount_percent=Decimal("50"))
    decision = InventoryPricingService.validate_target_price(stock, Decimal("2400.00"))
    assert decision.allowed is False
    assert "floor" in decision.reason.lower() or "buying" in decision.reason.lower()


def test_recommendation_does_not_discount_low_stock():
    stock = make_stock(quantity=2, min_stock_threshold=5)
    rec = InventoryPricingService.recommend_discount(stock)
    assert rec["discount_percent"] == "0.00"
    assert "Low stock" in rec["reason"]


def test_recommendation_overstock_suggests_discount_when_allowed():
    stock = make_stock(quantity=200, min_stock_threshold=5, max_discount_percent=Decimal("10"))
    rec = InventoryPricingService.recommend_discount(stock)
    assert rec["discount_percent"] == "5.00"
    assert rec["proposed_price"] == "3325.00"
