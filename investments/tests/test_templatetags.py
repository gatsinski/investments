from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase

from investments.templatetags import rates, taxes


class GetLocalCurrencyRateTests(SimpleTestCase):
    def test_returns_rate_for_date(self):
        exchange_rates = {"2023-01-02": SimpleNamespace(rate=Decimal("1.8"))}

        self.assertEqual(
            rates.get_local_currency_rate(date(2023, 1, 2), exchange_rates),
            Decimal("1.8"),
        )

    def test_returns_empty_string_without_date(self):
        self.assertEqual(rates.get_local_currency_rate(None, {}), "")

    def test_returns_message_when_rate_is_missing(self):
        self.assertEqual(
            rates.get_local_currency_rate(date(2023, 1, 2), {}),
            "No exchange rate found",
        )


class ProfitOrLossInLocalCurrencyTests(SimpleTestCase):
    def test_converts_each_amount_with_its_own_rate(self):
        row = {"open_amount": Decimal("100"), "close_amount": Decimal("110")}

        self.assertEqual(
            rates.calcualte_profit_or_loss_in_local_currency(
                row, Decimal("1.8"), Decimal("1.9")
            ),
            Decimal("29.00"),
        )

    def test_returns_none_when_a_rate_is_missing(self):
        row = {"open_amount": Decimal("100"), "close_amount": Decimal("110")}
        missing = rates.get_local_currency_rate(date(2023, 1, 2), {})

        self.assertIsNone(
            rates.calcualte_profit_or_loss_in_local_currency(
                row, Decimal("1.8"), missing
            )
        )

    def test_returns_none_for_open_positions(self):
        row = {"open_amount": Decimal("100"), "close_amount": None}

        self.assertIsNone(
            rates.calcualte_profit_or_loss_in_local_currency(row, Decimal("1.8"), "")
        )


class ToLocalCurrencyTests(SimpleTestCase):
    def test_multiplies_by_rate(self):
        self.assertEqual(
            rates.to_local_currency(Decimal("10"), Decimal("1.8")), Decimal("18.0")
        )

    def test_returns_none_without_value_or_rate(self):
        self.assertIsNone(rates.to_local_currency(None, Decimal("1.8")))
        self.assertIsNone(rates.to_local_currency(Decimal("10"), None))
        self.assertIsNone(rates.to_local_currency(Decimal("10"), ""))

    def test_returns_none_when_rate_is_missing(self):
        missing = rates.get_local_currency_rate(date(2023, 1, 2), {})

        self.assertIsNone(rates.to_local_currency(Decimal("10"), missing))


class TaxesTests(SimpleTestCase):
    def test_calculate_tax_for_untaxed_payment(self):
        row = {"gross_amount": Decimal("20"), "total_withheld_tax": Decimal("0")}

        self.assertEqual(taxes.calculate_tax(row), Decimal("2"))
        self.assertEqual(taxes.calculate_tax(row, 5), Decimal("1"))

    def test_calculate_tax_is_zero_when_tax_was_withheld(self):
        row = {"gross_amount": Decimal("20"), "total_withheld_tax": Decimal("3")}

        self.assertEqual(taxes.calculate_tax(row), 0)

    def test_calculate_aggregated_tax(self):
        self.assertEqual(taxes.calculate_aggregated_tax(Decimal("50")), Decimal("5"))
        self.assertEqual(
            taxes.calculate_aggregated_tax(Decimal("50"), 20), Decimal("10")
        )
