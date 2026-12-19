from datetime import date
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase

from investments.contrib.currencies.models import Currency, ExchangeRate
from investments.tests import factories

CSV = (
    "Exchange rates of the Bulgarian lev\n"
    "Date,Name,Code,Per unit of currency/gold,Leva (BGN),Reverse rate: per lev\n"
    "{date},US Dollar,USD,1,1.80123,0.55518\n"
    "{date},Japanese Yen,JPY,100,1.25000,80.00000\n"
    "{date},Icelandic Krona,ISK,n/a,n/a,n/a\n"
    "Source: BNB\n"
)

EURO_CSV = (
    "Exchange rates of foreign currencies\n"
    "Date,Name,Code,Foreign currency per euro,Euro per unit of foreign currency\n"
    "{date},US Dollar,USD,1.0711,0.9336\n"
    "{date},Japanese Yen,JPY,172.65,0.005792\n"
    "\n"
)


def bnb_response(content, content_type="text/csv; charset=utf-8"):
    response = mock.Mock()
    response.headers = {"Content-Type": content_type}
    response.content = content.encode("utf-8")
    return response


class FetchRatesCommandTests(TestCase):
    def setUp(self):
        self.usd = factories.create_currency(code="USD", name="US Dollar")
        self.jpy = factories.create_currency(
            code="JPY", name="Japanese Yen", nominal=100
        )

        patcher = mock.patch(
            "investments.management.commands.fetch_rates.requests.get",
            return_value=bnb_response(CSV.format(date="02.01.2023")),
        )
        self.get = patcher.start()
        self.addCleanup(patcher.stop)

    def run_command(self, **options):
        out = StringIO()
        call_command("fetch_rates", stdout=out, **options)
        return out.getvalue()

    def test_requests_rates_for_the_given_date(self):
        self.run_command(date="02.01.2023")

        url = self.get.call_args.args[0]
        self.assertIn("firstDays=02", url)
        self.assertIn("firstMonths=01", url)
        self.assertIn("firstYear=2023", url)
        self.assertIn("type=CSV", url)

    def test_creates_rates_for_known_currencies(self):
        output = self.run_command(date="02.01.2023")

        self.assertEqual(
            ExchangeRate.objects.get(currency=self.usd, date=date(2023, 1, 2)).rate,
            Decimal("0.920954"),
        )
        self.assertEqual(
            ExchangeRate.objects.get(currency=self.jpy, date=date(2023, 1, 2)).rate,
            Decimal("0.639115"),
        )
        self.assertIn("Found an item for currency Icelandic Krona (ISK)", output)
        self.assertIn("Successfully imported currency data for 02.01.2023", output)

    def test_euro_rates_follow_the_currency_nominal(self):
        self.get.return_value = bnb_response(EURO_CSV.format(date="17.12.2026"))

        output = self.run_command(date="17.12.2026")

        self.assertEqual(
            ExchangeRate.objects.get(currency=self.usd, date=date(2026, 12, 17)).rate,
            Decimal("0.933620"),
        )
        self.assertEqual(
            ExchangeRate.objects.get(currency=self.jpy, date=date(2026, 12, 17)).rate,
            Decimal("0.579206"),
        )
        self.assertIn("Successfully imported currency data for 17.12.2026", output)

    def test_creates_missing_currencies_from_euro_rates(self):
        self.usd.delete()
        self.get.return_value = bnb_response(EURO_CSV.format(date="17.12.2026"))

        call_command(
            "fetch_rates", "--date", "17.12.2026", "--create", stdout=StringIO()
        )

        usd = Currency.objects.get(code="USD")
        self.assertEqual(usd.nominal, 1)
        self.assertEqual(usd.exchange_rates.get().rate, Decimal("0.933620"))

    def test_unknown_format_is_rejected(self):
        self.get.return_value = bnb_response(
            "Rates\nDate,Code,Rate\n17.12.2026,USD,1\n"
        )

        output = self.run_command(date="17.12.2026")

        self.assertFalse(ExchangeRate.objects.exists())
        self.assertIn("The CSV has an unknown format", output)

    def test_existing_rates_are_not_overwritten(self):
        factories.create_exchange_rate(self.usd, date(2023, 1, 2), "1.7")

        output = self.run_command(date="02.01.2023")

        self.assertEqual(
            ExchangeRate.objects.get(currency=self.usd, date=date(2023, 1, 2)).rate,
            Decimal("1.7"),
        )
        self.assertIn("Found existing exchange rate record for USD", output)

    def test_unknown_currency_stops_the_import(self):
        self.jpy.delete()

        output = self.run_command(date="02.01.2023")

        self.assertEqual(ExchangeRate.objects.count(), 1)
        self.assertIn("Failed to find currency with code JPY", output)
        self.assertNotIn("Successfully imported currency data", output)

    def test_creates_missing_currencies_when_requested(self):
        self.jpy.delete()

        out = StringIO()
        call_command("fetch_rates", "--date", "02.01.2023", "--create", stdout=out)

        jpy = Currency.objects.get(code="JPY")
        self.assertEqual(jpy.name, "Japanese Yen")
        self.assertEqual(jpy.nominal, 100)
        self.assertTrue(jpy.exchange_rates.filter(date=date(2023, 1, 2)).exists())
        self.assertFalse(Currency.objects.filter(code="ISK").exists())

    def test_reports_mismatching_response_date(self):
        output = self.run_command(date="03.01.2023")

        self.assertIn(
            "Response date 02.01.2023 is different than the requested date 03.01.2023",
            output,
        )
        self.assertTrue(
            ExchangeRate.objects.filter(
                currency=self.usd, date=date(2023, 1, 3)
            ).exists()
        )

    def test_non_csv_response_is_rejected(self):
        self.get.return_value = bnb_response("<html></html>", "text/html")

        output = self.run_command(date="02.01.2023")

        self.assertFalse(ExchangeRate.objects.exists())
        self.assertIn("The response doesn't contain valid CSV", output)

    def test_defaults_to_today(self):
        today = date.today()
        self.get.return_value = bnb_response(
            CSV.format(date=today.strftime("%d.%m.%Y"))
        )

        output = self.run_command()

        self.assertIn("Date not provided. Using today.", output)
        self.assertTrue(
            ExchangeRate.objects.filter(currency=self.usd, date=today).exists()
        )
