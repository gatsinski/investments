import shutil
import tempfile
from datetime import date
from decimal import Decimal

from django.contrib import admin
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse

from investments.contrib.statements.models import Statement
from investments.tests import factories
from investments.utils.admin import get_exchange_rates

EUR_RATE = Decimal("1.95583")
USD_RATE = Decimal("1.80")

HEADER = (
    "Action,Time,Ticker,Name,Total,Currency (Total),Result,Currency (Result),"
    "Withholding tax,Currency (Withholding tax)\n"
)

STATEMENT = HEADER + (
    "Deposit,2023-02-28 10:00:00,,,1000,EUR,,,,\n"
    "Market buy,2023-02-28 11:00:00,AAPL,Apple,100,EUR,,,,\n"
    "Market sell,2023-03-01 10:00:00,AAPL,Apple,100,EUR,10,EUR,,\n"
    "Limit sell,2023-03-03 10:00:00,O,Realty Income,50,USD,-5,USD,,\n"
    "Dividend (Dividend),2023-03-02 10:00:00,O,Realty Income,9,EUR,,,1,USD\n"
    "Dividend (Dividend),2023-03-03 10:00:00,AAPL,Apple,4,EUR,,,0,EUR\n"
)


# Header of exports made since 2026; the rows are made up.
CURRENT_HEADER = (
    "Action,Time (UTC),ISIN,Ticker,Name,Notes,ID,No. of shares,Price / share,"
    "Currency (Price / share),Exchange rate,Result,Currency (Result),Total,"
    "Currency (Total),Currency conversion from amount,"
    "Currency (Currency conversion from amount),Currency conversion to amount,"
    "Currency (Currency conversion to amount),Currency conversion fee,"
    "Currency (Currency conversion fee),Merchant name,Merchant category\n"
)

CURRENT_STATEMENT = CURRENT_HEADER + (
    "Deposit,2026-11-11 00:15:05+00:00,,,,Bank Transfer,D1,,,,,,,1000.00,"
    '"EUR",,,,,,,,\n'
    "Interest on cash,2026-11-12 02:07:21+00:00,,,,Interest on cash,I1,,,,,,,"
    '0.45,"EUR",,,,,,,,\n'
    "Card debit,2026-11-12 10:21:16+00:00,,,,,C1,,,,,,,-12.50,"
    '"EUR",,,,,,,"Shop","RETAIL_STORES"\n'
    "Market buy,2026-11-13 08:05:05+00:00,IE0000000001,BND,"
    '"Bond ETF (Acc)",,B1,0.25,5.60,EUR,1.00000000,,,1.40,"EUR",,,,,,,,\n'
    "Market sell,2026-12-02 14:05:39+00:00,IE0000000002,ETF,"
    '"Equity ETF (Acc)",,S1,100.0,10.00,EUR,1.00000000,50.00,"EUR",1000.00,'
    '"EUR",,,,,,,,\n'
    # One order split into fills: the profit isn't spread proportionally.
    "Market sell,2026-12-02 14:05:39+00:00,IE0000000002,ETF,"
    '"Equity ETF (Acc)",,S2,20.0,10.00,EUR,1.00000000,120.00,"EUR",200.00,'
    '"EUR",,,,,,,,\n'
    "Limit sell,2026-12-03 23:30:00+00:00,IE0000000003,LOS,"
    '"Losing ETF (Acc)",,S3,30.0,10.00,EUR,1.00000000,-20.00,"EUR",300.00,'
    '"EUR",,,,,,,,\n'
)


def usd_to_eur(value):
    return Decimal(value) * USD_RATE / EUR_RATE


class StatementModelTests(TestCase):
    def test_str_returns_name(self):
        statement = Statement(name="2023", user=factories.create_user())

        self.assertEqual(str(statement), "2023")


class StatementsAdminTests(TestCase):
    def setUp(self):
        media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media_root)
        settings_override = override_settings(MEDIA_ROOT=media_root)
        settings_override.enable()
        self.addCleanup(settings_override.disable)

        self.admin = factories.create_superuser()
        self.client.force_login(self.admin)

        usd = factories.create_currency(code="USD")
        # Friday rate, reused for the following days without a rate
        factories.create_exchange_rate(usd, date(2023, 2, 24), str(USD_RATE))

        self.statement = Statement(name="2023", user=self.admin)
        self.statement.statement.save("statement.csv", ContentFile(STATEMENT))

    def run_action(self, action):
        return self.client.post(
            reverse("admin:statements_statement_changelist"),
            {"action": action, "_selected_action": [str(self.statement.pk)]},
        )

    def test_changelist_renders(self):
        response = self.client.get(reverse("admin:statements_statement_changelist"))

        self.assertContains(response, "2023")

    def test_sales_report(self):
        response = self.run_action("show_sales_report")

        self.assertEqual(response.status_code, 200)
        context = response.context
        self.assertEqual(context["total_sell_price"], 100 + usd_to_eur(50))
        self.assertEqual(
            context["total_buy_price"],
            (100 - Decimal(10)) + (usd_to_eur(50) - usd_to_eur(-5)),
        )
        self.assertEqual(context["profit"], Decimal(10))
        self.assertEqual(context["loss"], usd_to_eur(-5))
        self.assertEqual(context["result"], Decimal(10) + usd_to_eur(-5))
        self.assertEqual(context["exchange_rate_eur"], EUR_RATE)

    def test_payment_report(self):
        response = self.run_action("show_payment_report")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["data"],
            [
                {
                    "date": date(2023, 3, 2),
                    "symbol": "O",
                    "name": "Realty Income",
                    "gross_amount": Decimal(9) + usd_to_eur(1),
                    "withhold_tax": usd_to_eur(1),
                    "tax_to_pay": 0,
                },
                {
                    "date": date(2023, 3, 3),
                    "symbol": "AAPL",
                    "name": "Apple",
                    "gross_amount": Decimal(4),
                    "withhold_tax": Decimal(0),
                    "tax_to_pay": Decimal("0.4"),
                },
            ],
        )

    def test_payment_report_with_empty_withholding_tax(self):
        self.statement.statement.save(
            "untaxed.csv",
            ContentFile(
                HEADER
                + "Dividend (Dividend),2023-03-03 10:00:00,AAPL,Apple,4,EUR,,,,\n"
            ),
        )

        response = self.run_action("show_payment_report")

        self.assertEqual(response.status_code, 200)
        [row] = response.context["data"]
        self.assertEqual(row["gross_amount"], Decimal(4))
        self.assertEqual(row["withhold_tax"], Decimal(0))
        self.assertEqual(row["tax_to_pay"], Decimal("0.4"))

    def test_value_in_eur_conversion(self):
        model_admin = admin.site._registry[Statement]
        rates = get_exchange_rates("USD", date(2023, 2, 27), date(2023, 2, 27))

        def convert(value, currency):
            return model_admin.get_value_in_eur(
                Decimal(value), currency, date(2023, 2, 27), rates, EUR_RATE
            )

        self.assertEqual(convert("10", "EUR"), Decimal("10"))
        self.assertEqual(convert("10", "BGN"), Decimal("10") / EUR_RATE)
        self.assertEqual(convert("10", "USD"), usd_to_eur(10))
        self.assertIsNone(convert("10", "GBP"))


class CurrentStatementFormatTests(TestCase):
    def setUp(self):
        media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media_root)
        settings_override = override_settings(MEDIA_ROOT=media_root)
        settings_override.enable()
        self.addCleanup(settings_override.disable)

        admin_user = factories.create_superuser()
        self.client.force_login(admin_user)
        self.statement = Statement(name="2026", user=admin_user)
        self.statement.statement.save("current.csv", ContentFile(CURRENT_STATEMENT))

    def run_action(self, action):
        return self.client.post(
            reverse("admin:statements_statement_changelist"),
            {"action": action, "_selected_action": [str(self.statement.pk)]},
        )

    def test_sales_report(self):
        response = self.run_action("show_sales_report")

        self.assertEqual(response.status_code, 200)
        context = response.context
        self.assertEqual(context["total_sell_price"], Decimal("1500"))
        self.assertEqual(context["total_buy_price"], Decimal("1350"))
        self.assertEqual(context["profit"], Decimal("170"))
        self.assertEqual(context["loss"], Decimal("-20"))
        self.assertEqual(context["result"], Decimal("150"))

    def test_payment_report_without_dividends(self):
        response = self.run_action("show_payment_report")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["data"], [])
