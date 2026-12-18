from datetime import datetime, timezone
from decimal import Decimal
from itertools import count

from django.contrib.auth import get_user_model

from investments.contrib.brokers.models import Broker
from investments.contrib.currencies.models import Currency, ExchangeRate
from investments.contrib.payments.models import DividendPayment, InterestPayment
from investments.contrib.positions.models import Position
from investments.contrib.securities import constants as security_constants
from investments.contrib.securities.models import Bond, Stock
from investments.contrib.tags.models import Tag

_sequence = count(1)


def create_user(email=None, password="password", **kwargs):
    email = email or f"user{next(_sequence)}@example.com"
    return get_user_model().objects.create_user(email, password, **kwargs)


def create_superuser(email="admin@example.com", password="password"):
    return get_user_model().objects.create_superuser(email, password)


def create_broker(user, name="eToro", **kwargs):
    return Broker.objects.create(user=user, name=name, **kwargs)


def create_stock(user, name="Apple", symbol="AAPL", **kwargs):
    kwargs.setdefault("sector", security_constants.INFORMATION_TECHNOLOGY)
    return Stock.objects.create(user=user, name=name, symbol=symbol, **kwargs)


def create_bond(user, name="US Treasury", **kwargs):
    return Bond.objects.create(user=user, name=name, **kwargs)


def create_position(
    security,
    broker,
    position_id=None,
    units="1",
    open_price="100",
    opened_at=None,
    **kwargs,
):
    return Position.objects.create(
        security=security,
        broker=broker,
        position_id=position_id or str(next(_sequence)),
        units=Decimal(units),
        open_price=Decimal(open_price),
        opened_at=opened_at or datetime(2023, 1, 10, 12, tzinfo=timezone.utc),
        **kwargs,
    )


def create_dividend_payment(position, amount="10", recorded_on=None, **kwargs):
    return DividendPayment.objects.create(
        position=position,
        amount=Decimal(amount),
        recorded_on=recorded_on or datetime(2023, 2, 1).date(),
        **kwargs,
    )


def create_interest_payment(position, amount="10", recorded_on=None, **kwargs):
    return InterestPayment.objects.create(
        position=position,
        amount=Decimal(amount),
        recorded_on=recorded_on or datetime(2023, 2, 1).date(),
        **kwargs,
    )


def create_currency(code="USD", name="US Dollar", nominal=1):
    return Currency.objects.create(code=code, name=name, nominal=nominal)


def create_exchange_rate(currency, date, rate):
    return ExchangeRate.objects.create(currency=currency, date=date, rate=Decimal(rate))


def create_tag(name="Dividend"):
    return Tag.objects.create(name=name)
