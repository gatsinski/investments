from decimal import Decimal

from django import template
from django.utils.translation import gettext_lazy as _

register = template.Library()


@register.simple_tag
def get_local_currency_rate(date, rates):
    if not date:
        return ""

    rate_instance = rates.get(date.isoformat())

    if not rate_instance:
        return _("No exchange rate found")

    return rate_instance.rate


# Rates come from get_local_currency_rate, which returns a message instead of
# a number when no rate is known for the date.
def is_rate(rate):
    return isinstance(rate, Decimal)


@register.simple_tag
def calcualte_profit_or_loss_in_local_currency(model, open_rate, close_rate):
    if not model["close_amount"] or not is_rate(open_rate) or not is_rate(close_rate):
        return None

    return round(model["close_amount"] * close_rate, 2) - round(
        model["open_amount"] * open_rate, 2
    )


@register.filter
def to_local_currency(value, rate):
    return value * rate if is_rate(rate) and value else None
