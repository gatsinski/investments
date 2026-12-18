import shutil
import tempfile
from datetime import date, datetime, timezone
from decimal import Decimal
from io import StringIO
from pathlib import Path

import openpyxl
from django.core.management import call_command
from django.test import TestCase

from investments.contrib.payments.models import DividendPayment
from investments.contrib.positions.models import Position
from investments.tests import factories


def activity(type, position_id, symbol="AAPL/USD", amount=0, units=1, **kwargs):
    return [
        kwargs.get("date", "10/01/2023 14:30:00"),
        type,
        symbol,
        amount,
        units,
        None,
        None,
        None,
        position_id,
        kwargs.get("asset_type", "Stocks"),
    ]


def dividend(position_id, amount, tax_rate, tax, recorded_on):
    return [
        recorded_on,
        "Apple",
        amount,
        None,
        None,
        None,
        None,
        tax_rate,
        tax,
        position_id,
    ]


class ImportCommandTests(TestCase):
    broker_name = "eToro"

    def setUp(self):
        directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, directory)
        self.path = str(Path(directory) / "statement.xlsx")

        self.user = factories.create_user(email="investor@example.com")
        self.broker = factories.create_broker(self.user, name=self.broker_name)
        self.apple = factories.create_stock(self.user, name="Apple", symbol="AAPL")

    def write_workbook(self, activities=(), dividends=()):
        workbook = openpyxl.Workbook()
        activity_sheet = workbook.active
        activity_sheet.title = "Account Activity"
        activity_sheet.append(["Date", "Type", "Details", "Amount", "Units"])
        for row in activities:
            activity_sheet.append(row)

        dividend_sheet = workbook.create_sheet("Dividends")
        dividend_sheet.append(["Date", "Name", "Amount"])
        for row in dividends:
            dividend_sheet.append(row)

        workbook.save(self.path)

    def run_command(self, *args):
        if not args:
            args = (self.user.email, self.broker_name)

        out = StringIO()
        call_command("import", self.path, *args, stdout=out)
        return out.getvalue()

    def create_open_position(self, position_id="1001", **kwargs):
        return factories.create_position(
            self.apple,
            self.broker,
            position_id=position_id,
            units="2",
            open_price="100",
            **kwargs,
        )

    def test_opens_positions(self):
        self.write_workbook(
            activities=[activity("Open Position", "1001", amount=150.5, units=2)]
        )

        output = self.run_command()

        position = Position.objects.get(position_id="1001")
        self.assertEqual(position.security.stock, self.apple)
        self.assertEqual(position.broker, self.broker)
        self.assertEqual(position.units, Decimal("2"))
        self.assertEqual(position.open_price, Decimal("75.25"))
        self.assertEqual(
            position.opened_at, datetime(2023, 1, 10, 14, 30, tzinfo=timezone.utc)
        )
        self.assertIsNone(position.closed_at)
        self.assertIn("Successfully created position with id 1001", output)
        self.assertIn("Successfully imported all data", output)

    def test_matches_stock_by_alias(self):
        factories.create_stock(
            self.user, name="Berkshire", symbol="BRK.B", aliases="BRK-B,BRKB"
        )
        self.write_workbook(
            activities=[activity("Open Position", "1001", symbol="BRKB/USD", amount=10)]
        )

        self.run_command()

        self.assertEqual(Position.objects.get().security.name, "Berkshire")

    def test_skips_stocks_of_other_users(self):
        factories.create_stock(factories.create_user(), name="Tesla", symbol="TSLA")
        self.write_workbook(
            activities=[activity("Open Position", "1001", symbol="TSLA/USD", amount=10)]
        )

        output = self.run_command()

        self.assertFalse(Position.objects.exists())
        self.assertIn("Unable to find stock with symbol TSLA", output)

    def test_skips_non_stock_assets(self):
        self.write_workbook(
            activities=[
                activity("Open Position", "1001", amount=10, asset_type="Crypto")
            ]
        )

        output = self.run_command()

        self.assertFalse(Position.objects.exists())
        self.assertIn("Encountered an asset of type Crypto", output)

    def test_skips_rows_without_position_id(self):
        self.write_workbook(activities=[activity("Deposit", None, symbol=None)])

        self.run_command()

        self.assertFalse(Position.objects.exists())

    def test_skips_existing_positions(self):
        self.create_open_position()
        self.write_workbook(
            activities=[activity("Open Position", "1001", amount=500, units=5)]
        )

        output = self.run_command()

        position = Position.objects.get()
        self.assertEqual(position.units, Decimal("2"))
        self.assertIn("Position 1001 already exists", output)

    def test_closing_unknown_position_is_skipped(self):
        self.write_workbook(
            activities=[activity("Position closed", "1001", amount=10, units=2)]
        )

        output = self.run_command()

        self.assertFalse(Position.objects.exists())
        self.assertIn("Failed to find 1001", output)

    def test_closing_closed_position_is_skipped(self):
        closed_at = datetime(2023, 1, 5, tzinfo=timezone.utc)
        self.create_open_position(close_price=Decimal("90"), closed_at=closed_at)
        self.write_workbook(
            activities=[activity("Position closed", "1001", amount=10, units=2)]
        )

        output = self.run_command()

        position = Position.objects.get()
        self.assertEqual(position.close_price, Decimal("90"))
        self.assertEqual(position.closed_at, closed_at)
        self.assertIn("Position 1001 is already closed", output)

    def test_opens_and_closes_position_from_the_same_file(self):
        self.write_workbook(
            activities=[
                activity("Open Position", "1001", amount=200, units=2),
                activity(
                    "Position closed",
                    "1001",
                    amount=220,
                    units=2,
                    date="15/02/2023 09:00:00",
                ),
            ]
        )

        self.run_command()

        position = Position.objects.get()
        self.assertTrue(position.is_closed)
        self.assertEqual(position.close_price, Decimal("110"))
        self.assertEqual(
            position.closed_at, datetime(2023, 2, 15, 9, tzinfo=timezone.utc)
        )

    def test_imports_dividends(self):
        position = self.create_open_position()
        self.write_workbook(
            dividends=[dividend("1001", 1.5, "30%", 0.64, "15/03/2023")]
        )

        output = self.run_command()

        payment = DividendPayment.objects.get()
        self.assertEqual(payment.position, position)
        self.assertEqual(payment.amount, Decimal("1.5"))
        self.assertEqual(payment.recorded_on, date(2023, 3, 15))
        self.assertEqual(payment.withheld_tax, Decimal("0.64"))
        self.assertEqual(payment.withheld_tax_rate, Decimal("30"))
        self.assertIn("Successfully created payment for 1001", output)

    def test_reimporting_dividends_does_not_duplicate_them(self):
        self.create_open_position()
        self.write_workbook(
            dividends=[dividend("1001", 1.5, "30%", 0.64, "15/03/2023")]
        )

        self.run_command()
        output = self.run_command()

        self.assertEqual(DividendPayment.objects.count(), 1)
        self.assertIn("Found existing payment for 1001", output)

    def test_fills_missing_tax_of_existing_dividend(self):
        position = self.create_open_position()
        payment = factories.create_dividend_payment(
            position, amount="1.5", recorded_on=date(2023, 3, 15)
        )
        self.write_workbook(
            dividends=[dividend("1001", 1.5, "15%", 0.26, "15/03/2023")]
        )

        output = self.run_command()

        payment.refresh_from_db()
        self.assertEqual(payment.withheld_tax, Decimal("0.26"))
        self.assertEqual(payment.withheld_tax_rate, Decimal("15"))
        self.assertIn("had no tax data", output)

    def test_skips_dividends_of_unknown_positions(self):
        self.write_workbook(dividends=[dividend("404", 1.5, "30%", 0.64, "15/03/2023")])

        output = self.run_command()

        self.assertFalse(DividendPayment.objects.exists())
        self.assertIn("Failed to find 404", output)

    def test_unknown_user_aborts_import(self):
        self.write_workbook(activities=[activity("Open Position", "1001", amount=10)])

        output = self.run_command("nobody@example.com", self.broker_name)

        self.assertFalse(Position.objects.exists())
        self.assertIn("Unable to find the user with email nobody@example.com", output)
        self.assertNotIn("Successfully imported", output)

    def test_unknown_broker_aborts_import(self):
        self.write_workbook(activities=[activity("Open Position", "1001", amount=10)])

        output = self.run_command(self.user.email, "Unknown")

        self.assertFalse(Position.objects.exists())
        self.assertIn("Unable to find broker with name Unknown", output)

    def test_broker_of_another_user_is_not_used(self):
        other_user = factories.create_user()
        factories.create_broker(other_user, name="Other broker")
        self.write_workbook(activities=[activity("Open Position", "1001", amount=10)])

        output = self.run_command(self.user.email, "Other broker")

        self.assertFalse(Position.objects.exists())
        self.assertIn("Unable to find broker with name Other broker", output)

    def test_positions_of_other_brokers_are_ignored(self):
        other_broker = factories.create_broker(self.user, name="Trading 212")
        other = factories.create_position(
            self.apple, other_broker, position_id="1001", units="2"
        )
        self.write_workbook(
            activities=[
                activity("Open Position", "1001", amount=200, units=2),
                activity("Position closed", "1001", amount=220, units=2),
            ],
            dividends=[dividend("1001", 1.5, "30%", 0.64, "15/03/2023")],
        )

        self.run_command()

        position = Position.objects.get(broker=self.broker)
        self.assertTrue(position.is_closed)
        self.assertEqual(DividendPayment.objects.get().position, position)
        other.refresh_from_db()
        self.assertFalse(other.is_closed)

    def test_uses_oldest_user_and_their_first_broker_by_default(self):
        factories.create_user(email="newer@example.com")
        self.write_workbook(activities=[activity("Open Position", "1001", amount=10)])

        output = StringIO()
        call_command("import", self.path, stdout=output)

        self.assertEqual(Position.objects.get().broker, self.broker)
        self.assertIn("No user provided", output.getvalue())
        self.assertIn("No broker provided", output.getvalue())

    def test_user_without_brokers_aborts_import(self):
        user = factories.create_user()
        self.write_workbook(activities=[activity("Open Position", "1001", amount=10)])

        output = self.run_command(user.email)

        self.assertFalse(Position.objects.exists())
        self.assertIn(f"Unable to find any broker belonging to {user.email}", output)

    def test_close_price_is_derived_from_the_closed_amount(self):
        self.create_open_position()
        self.write_workbook(
            activities=[activity("Position closed", "1001", amount=230, units=2)]
        )

        self.run_command()

        self.assertEqual(Position.objects.get().close_price, Decimal("115"))
