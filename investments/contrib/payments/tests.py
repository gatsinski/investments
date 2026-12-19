import json
from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from investments.contrib.currencies.models import ExchangeRate
from investments.contrib.payments.admin import BasePaymentsAdmin
from investments.contrib.payments.models import DividendPayment
from investments.contrib.securities import constants as security_constants
from investments.tests import factories


def to_decimals(values):
    return [Decimal(value) if value is not None else None for value in values]


class PaymentModelTests(TestCase):
    def setUp(self):
        user = factories.create_user()
        broker = factories.create_broker(user)
        stock = factories.create_stock(user, name="Apple")
        self.position = factories.create_position(stock, broker, position_id="42")

    def test_dividend_payment_str(self):
        payment = factories.create_dividend_payment(self.position)

        self.assertEqual(str(payment), "Dividend Payment, position 42, Apple")

    def test_interest_payment_str(self):
        payment = factories.create_interest_payment(self.position)

        self.assertEqual(str(payment), "Interest Payment, position 42, Apple")

    def test_base_payment_str(self):
        payment = factories.create_dividend_payment(self.position).payment_ptr

        self.assertEqual(str(payment), f"Payment {payment.uuid}")


class PaymentsAdminTestCase(TestCase):
    def setUp(self):
        self.admin = factories.create_superuser()
        self.client.force_login(self.admin)
        broker = factories.create_broker(self.admin)
        self.apple = factories.create_stock(
            self.admin,
            name="Apple",
            sector=security_constants.INFORMATION_TECHNOLOGY,
        )
        exxon = factories.create_stock(
            self.admin, name="Exxon", symbol="XOM", sector=security_constants.ENERGY
        )
        self.apple_position = factories.create_position(self.apple, broker)
        self.exxon_position = factories.create_position(exxon, broker)

        self.payments = [
            factories.create_dividend_payment(
                self.apple_position,
                amount="10",
                recorded_on=date(2022, 12, 30),
                withheld_tax=Decimal("1.5"),
                withheld_tax_rate=Decimal("15"),
            ),
            factories.create_dividend_payment(
                self.exxon_position,
                amount="20",
                recorded_on=date(2022, 12, 30),
                withheld_tax=Decimal("0"),
                withheld_tax_rate=Decimal("0"),
            ),
            factories.create_dividend_payment(
                self.apple_position,
                amount="5",
                recorded_on=date(2023, 2, 1),
                withheld_tax=Decimal("0.75"),
                withheld_tax_rate=Decimal("15"),
            ),
        ]

    def run_action(self, action, payments=None):
        return self.client.post(
            reverse("admin:payments_dividendpayment_changelist"),
            {
                "action": action,
                "_selected_action": [
                    str(payment.pk) for payment in payments or self.payments
                ],
            },
        )

    def chart(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "admin/chart.html")
        return json.loads(response.context["data"])

    def chart_data(self, response):
        data = self.chart(response)
        return dict(zip(data["labels"], to_decimals(data["datasets"][0]["data"])))

    def stacked_chart_data(self, response):
        data = self.chart(response)
        self.assertEqual(response.context["chart_config"], {"is_stacked": True})
        return data["labels"], {
            dataset["label"]: to_decimals(dataset["data"])
            for dataset in data["datasets"]
        }


class PaymentsAdminViewsTests(PaymentsAdminTestCase):
    def test_changelists_render(self):
        tag = factories.create_tag(name="Monthly")
        self.payments[0].tags.add(tag)
        factories.create_interest_payment(self.apple_position)

        dividends = self.client.get(
            reverse("admin:payments_dividendpayment_changelist")
        )
        interests = self.client.get(
            reverse("admin:payments_interestpayment_changelist")
        )

        self.assertEqual(dividends.status_code, 200)
        self.assertEqual(interests.status_code, 200)
        self.assertContains(dividends, "15%")
        self.assertContains(dividends, reverse("admin:tags_tag_change", args=(tag.pk,)))
        self.assertContains(
            dividends,
            reverse("admin:positions_position_change", args=(self.apple_position.pk,)),
        )
        self.assertContains(
            dividends,
            reverse("admin:securities_stock_change", args=(self.apple.pk,)),
        )

    def test_changelist_search_by_security_name(self):
        response = self.client.get(
            reverse("admin:payments_dividendpayment_changelist"), {"q": "exx"}
        )

        self.assertEqual(
            [payment.position for payment in response.context["cl"].result_list],
            [self.exxon_position],
        )

    def test_changelist_can_be_sorted_by_user(self):
        user_column = BasePaymentsAdmin.list_display.index("user_link") + 1

        response = self.client.get(
            reverse("admin:payments_dividendpayment_changelist"),
            {"o": str(user_column)},
        )

        self.assertEqual(response.status_code, 200)

    def test_aggregated_report_without_exchange_rates(self):
        response = self.run_action("show_aggregated_report")

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["exchange_rate"])

    def test_dividend_admin_has_sector_action(self):
        response = self.client.get(reverse("admin:payments_dividendpayment_changelist"))
        interest_response = self.client.get(
            reverse("admin:payments_interestpayment_changelist")
        )

        self.assertContains(response, "show_sectors_by_received_amount")
        self.assertNotContains(interest_response, "show_sectors_by_received_amount")


class PaymentsChartActionsTests(PaymentsAdminTestCase):
    def test_daily_payments(self):
        response = self.run_action("show_daily_payments")

        self.assertEqual(
            self.chart_data(response),
            {"30.12.2022": Decimal("30.00"), "1.2.2023": Decimal("5.00")},
        )

    def test_monthly_payments(self):
        response = self.run_action("show_monthly_payments")

        self.assertEqual(
            self.chart_data(response),
            {"12.2022": Decimal("30.00"), "2.2023": Decimal("5.00")},
        )

    def test_quarterly_payments(self):
        response = self.run_action("show_quarterly_payments")

        self.assertEqual(
            self.chart_data(response),
            {"4/2022": Decimal("30.00"), "1/2023": Decimal("5.00")},
        )

    def test_yearly_payments(self):
        response = self.run_action("show_yearly_payments")

        self.assertEqual(
            self.chart_data(response), {2022: Decimal("30.00"), 2023: Decimal("5.00")}
        )

    def test_daily_payments_with_securities_fills_every_day(self):
        response = self.run_action("show_daily_payments_with_securities")

        labels, datasets = self.stacked_chart_data(response)
        self.assertEqual(len(labels), 34)
        self.assertEqual((labels[0], labels[-1]), ("30.12.2022", "1.2.2023"))
        self.assertEqual(datasets["Apple"][0], Decimal("10.00"))
        self.assertEqual(datasets["Apple"][-1], Decimal("5.00"))
        self.assertEqual(datasets["Exxon"][0], Decimal("20.00"))
        self.assertIsNone(datasets["Exxon"][-1])

    def test_monthly_payments_with_securities(self):
        response = self.run_action("show_monthly_payments_with_securities")

        labels, datasets = self.stacked_chart_data(response)
        self.assertEqual(labels, ["12.2022", "1.2023", "2.2023"])
        self.assertEqual(datasets["Apple"], [Decimal("10.00"), None, Decimal("5.00")])
        self.assertEqual(datasets["Exxon"], [Decimal("20.00"), None, None])

    def test_quarterly_payments_with_securities(self):
        response = self.run_action("show_quarterly_payments_with_securities")

        labels, datasets = self.stacked_chart_data(response)
        self.assertEqual(labels, ["4/2022", "1/2023"])
        self.assertEqual(datasets["Apple"], [Decimal("10.00"), Decimal("5.00")])
        self.assertEqual(datasets["Exxon"], [Decimal("20.00"), None])

    def test_yearly_payments_with_securities(self):
        response = self.run_action("show_yearly_payments_with_securities")

        labels, datasets = self.stacked_chart_data(response)
        self.assertEqual(labels, [2022, 2023])
        self.assertEqual(datasets["Apple"], [Decimal("10.00"), Decimal("5.00")])
        self.assertEqual(datasets["Exxon"], [Decimal("20.00"), None])

    def test_securities_by_received_amount(self):
        response = self.run_action("show_securities_by_received_amount")

        self.assertEqual(
            self.chart_data(response),
            {"Apple": Decimal("15.00"), "Exxon": Decimal("20.00")},
        )
        self.assertEqual(response.context["chart_type"], "pie")

    def test_sectors_by_received_amount_with_bonds(self):
        bond = factories.create_bond(self.admin)
        bond_position = factories.create_position(bond, self.apple_position.broker)
        payment = factories.create_dividend_payment(bond_position, amount="3")

        response = self.run_action(
            "show_sectors_by_received_amount", self.payments + [payment]
        )

        self.assertEqual(self.chart_data(response)["Other"], Decimal("3"))

    def test_sectors_by_received_amount(self):
        response = self.run_action("show_sectors_by_received_amount")

        self.assertEqual(
            self.chart_data(response),
            {"Information Technology": Decimal("15.00"), "Energy": Decimal("20.00")},
        )
        self.assertEqual(response.context["chart_type"], "pie")


class PaymentsReportActionsTests(PaymentsAdminTestCase):
    def setUp(self):
        super().setUp()
        usd = factories.create_currency(code="USD")
        factories.create_exchange_rate(usd, date(2022, 12, 28), "1.80")
        factories.create_exchange_rate(usd, date(2023, 1, 31), "1.85")

    def test_aggregated_report(self):
        response = self.run_action("show_aggregated_report")

        self.assertEqual(response.status_code, 200)
        data = response.context["data"]
        self.assertEqual(data["total_received_amount"], Decimal("35"))
        self.assertEqual(data["total_withheld_tax"], Decimal("2.25"))
        self.assertEqual(data["gross_amount"], Decimal("37.25"))
        self.assertEqual(data["gross_untaxed_amount"], Decimal("20"))
        self.assertEqual(data["average_tax_rate"], Decimal("10"))
        self.assertEqual(data["payment_count"], 3)
        self.assertEqual(data["position_count"], 2)
        self.assertEqual(data["payments_per_position"], 1.5)
        self.assertEqual(data["received_amount_per_position"], Decimal("17.5"))
        self.assertEqual(response.context["exchange_rate"], Decimal("1.85"))

    def test_aggregated_report_when_all_payments_are_taxed(self):
        DividendPayment.objects.filter(withheld_tax=0).delete()

        response = self.run_action("show_aggregated_report")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["data"]["gross_untaxed_amount"], 0)

    def test_aggregated_report_counts_empty_tax_as_untaxed(self):
        DividendPayment.objects.update(withheld_tax=None, withheld_tax_rate=None)

        response = self.run_action("show_aggregated_report")

        self.assertEqual(response.status_code, 200)
        data = response.context["data"]
        self.assertEqual(data["total_withheld_tax"], 0)
        self.assertEqual(data["gross_amount"], Decimal("35"))
        self.assertEqual(data["gross_untaxed_amount"], Decimal("35"))

    def test_payment_report_counts_empty_tax_as_untaxed(self):
        DividendPayment.objects.update(withheld_tax=None, withheld_tax_rate=None)

        response = self.run_action("show_payment_report")

        self.assertEqual(response.status_code, 200)
        for row in response.context["data"]:
            self.assertEqual(row["total_withheld_tax"], 0)
            self.assertEqual(row["gross_amount"], row["total_received_amount"])

    def test_payment_report(self):
        response = self.run_action("show_payment_report")

        self.assertEqual(response.status_code, 200)
        rows = list(response.context["data"])
        self.assertEqual(
            [(row["recorded_on"], row["position__security__name"]) for row in rows],
            [
                (date(2022, 12, 30), "Apple"),
                (date(2022, 12, 30), "Exxon"),
                (date(2023, 2, 1), "Apple"),
            ],
        )
        self.assertEqual(rows[0]["gross_amount"], Decimal("11.5"))

        rates = response.context["exchange_rates"]
        self.assertEqual(rates["2022-12-30"].rate, Decimal("1.80"))
        self.assertEqual(rates["2023-01-30"].rate, Decimal("1.80"))
        self.assertEqual(rates["2023-02-01"].rate, Decimal("1.85"))

        # Untaxed Exxon payment: 10% of 20 USD, converted at 1.80
        self.assertContains(response, "<td>2.00</td>", html=True)
        self.assertContains(response, "<td>3.60</td>", html=True)

    def test_payment_report_without_earlier_rates(self):
        ExchangeRate.objects.filter(date__lt=date(2023, 1, 1)).delete()

        response = self.run_action("show_payment_report")

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("2022-12-30", response.context["exchange_rates"])
        self.assertContains(response, "No exchange rate found")
