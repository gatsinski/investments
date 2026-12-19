from datetime import date
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.db import IntegrityError
from django.test import TestCase

from investments.tests import factories


class CurrencyModelTests(TestCase):
    def test_str_contains_name_and_code(self):
        currency = factories.create_currency(code="USD", name="US Dollar")

        self.assertEqual(str(currency), "US Dollar (USD)")

    def test_code_is_unique(self):
        factories.create_currency(code="USD")

        with self.assertRaises(IntegrityError):
            factories.create_currency(code="USD")


class ExchangeRateModelTests(TestCase):
    def setUp(self):
        self.currency = factories.create_currency(code="USD")

    def test_str_contains_code_date_and_rate(self):
        rate = factories.create_exchange_rate(self.currency, date(2023, 1, 2), "1.8")
        rate.refresh_from_db()

        self.assertEqual(str(rate), "USD - 2023-01-02 - 1.800000")

    def test_one_rate_per_currency_and_date(self):
        factories.create_exchange_rate(self.currency, date(2023, 1, 2), "1.8")

        with self.assertRaises(IntegrityError):
            factories.create_exchange_rate(self.currency, date(2023, 1, 2), "1.9")


class RatesInEurMigrationTests(TestCase):
    migration = import_module(
        "investments.contrib.currencies.migrations.0002_rates_in_eur"
    )

    def setUp(self):
        self.currency = factories.create_currency(code="JPY", nominal=100)
        factories.create_exchange_rate(self.currency, date(2025, 12, 30), "1.06596")
        factories.create_exchange_rate(self.currency, date(2026, 1, 5), "0.00547")

    def get_rates(self):
        return list(
            self.currency.exchange_rates.order_by("date").values_list("rate", flat=True)
        )

    def test_converts_lev_rates_and_applies_the_nominal_to_euro_rates(self):
        self.migration.to_eur(apps, None)

        self.assertEqual(self.get_rates(), [Decimal("0.545017"), Decimal("0.547")])

    def test_is_reversible(self):
        self.migration.to_eur(apps, None)
        self.migration.to_bgn(apps, None)

        before_euro, since_euro = self.get_rates()
        self.assertAlmostEqual(before_euro, Decimal("1.06596"), places=5)
        self.assertEqual(since_euro, Decimal("0.00547"))
