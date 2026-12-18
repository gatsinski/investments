from datetime import date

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

        self.assertEqual(str(rate), "USD - 2023-01-02 - 1.80000")

    def test_one_rate_per_currency_and_date(self):
        factories.create_exchange_rate(self.currency, date(2023, 1, 2), "1.8")

        with self.assertRaises(IntegrityError):
            factories.create_exchange_rate(self.currency, date(2023, 1, 2), "1.9")
