import json
from datetime import date, datetime, timezone
from decimal import Decimal

from django.contrib import admin
from django.db import IntegrityError
from django.test import RequestFactory, TestCase
from django.urls import reverse

from investments.contrib.currencies.models import ExchangeRate
from investments.contrib.positions.models import Position
from investments.contrib.securities import constants as security_constants
from investments.tests import factories


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


class PositionModelTests(TestCase):
    def setUp(self):
        user = factories.create_user()
        self.broker = factories.create_broker(user)
        self.stock = factories.create_stock(user, name="Apple")

    def test_str_contains_position_id_and_security_name(self):
        position = factories.create_position(self.stock, self.broker, position_id="42")

        self.assertEqual(str(position), "42 - Apple")

    def test_position_id_is_unique_per_broker(self):
        factories.create_position(self.stock, self.broker, position_id="42")
        other_broker = factories.create_broker(self.broker.user, name="Trading 212")
        factories.create_position(self.stock, other_broker, position_id="42")

        with self.assertRaises(IntegrityError):
            factories.create_position(self.stock, self.broker, position_id="42")

    def test_open_position(self):
        position = factories.create_position(
            self.stock, self.broker, units="3", open_price="10.555"
        )

        self.assertFalse(position.is_closed)
        self.assertEqual(position.open_amount, Decimal("31.66"))
        self.assertIsNone(position.close_amount)
        self.assertIsNone(position.profit_or_loss)

    def test_closed_position(self):
        position = factories.create_position(
            self.stock,
            self.broker,
            units="3",
            open_price="10",
            close_price=Decimal("12.5"),
            closed_at=utc(2023, 2, 1),
        )

        self.assertTrue(position.is_closed)
        self.assertEqual(position.open_amount, Decimal("30.00"))
        self.assertEqual(position.close_amount, Decimal("37.50"))
        self.assertEqual(position.profit_or_loss, Decimal("7.50"))

    def test_position_closed_at_zero_is_closed(self):
        position = factories.create_position(
            self.stock,
            self.broker,
            units="3",
            open_price="10",
            close_price=Decimal("0"),
            closed_at=utc(2023, 2, 1),
        )

        self.assertTrue(position.is_closed)
        self.assertEqual(position.close_amount, Decimal("0.00"))
        self.assertEqual(position.profit_or_loss, Decimal("-30.00"))

    def test_closed_at_without_close_price_is_not_closed(self):
        position = factories.create_position(
            self.stock, self.broker, closed_at=utc(2023, 2, 1)
        )

        self.assertFalse(position.is_closed)

    def test_close_price_without_closed_at_is_not_closed(self):
        position = factories.create_position(
            self.stock, self.broker, close_price=Decimal("12")
        )

        self.assertFalse(position.is_closed)


class PositionsAdminTestCase(TestCase):
    def setUp(self):
        self.admin = factories.create_superuser()
        self.client.force_login(self.admin)
        self.broker = factories.create_broker(self.admin)
        self.apple = factories.create_stock(
            self.admin,
            name="Apple",
            sector=security_constants.INFORMATION_TECHNOLOGY,
        )
        self.exxon = factories.create_stock(
            self.admin, name="Exxon", symbol="XOM", sector=security_constants.ENERGY
        )

    def run_action(self, action, positions):
        return self.client.post(
            reverse("admin:positions_position_changelist"),
            {
                "action": action,
                "_selected_action": [str(position.pk) for position in positions],
            },
        )

    def chart_data(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "admin/chart.html")
        data = json.loads(response.context["data"])
        return {
            label: Decimal(value)
            for label, value in zip(data["labels"], data["datasets"][0]["data"])
        }


class PositionsAdminViewsTests(PositionsAdminTestCase):
    def test_changelist_renders_stock_and_bond_positions(self):
        bond = factories.create_bond(self.admin)
        factories.create_position(self.apple, self.broker, position_id="A1")
        factories.create_position(
            bond,
            self.broker,
            position_id="B1",
            close_price=Decimal("101"),
            closed_at=utc(2023, 5, 1),
        )

        response = self.client.get(reverse("admin:positions_position_changelist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, reverse("admin:securities_stock_change", args=(self.apple.pk,))
        )
        self.assertContains(
            response, reverse("admin:securities_bond_change", args=(bond.pk,))
        )
        self.assertContains(
            response, reverse("admin:users_user_change", args=(self.admin.pk,))
        )

    def test_changelist_status_filter(self):
        factories.create_position(self.apple, self.broker, position_id="OPEN-1")
        factories.create_position(
            self.apple,
            self.broker,
            position_id="CLOSED-1",
            close_price=Decimal("120"),
            closed_at=utc(2023, 5, 1),
        )
        url = reverse("admin:positions_position_changelist")

        open_response = self.client.get(url, {"closed_at__isempty": "1"})
        closed_response = self.client.get(url, {"closed_at__isempty": "0"})

        self.assertEqual(
            [p.position_id for p in open_response.context["cl"].result_list],
            ["OPEN-1"],
        )
        self.assertEqual(
            [p.position_id for p in closed_response.context["cl"].result_list],
            ["CLOSED-1"],
        )

    def test_add_form_limits_securities_to_current_user(self):
        factories.create_stock(factories.create_user(), name="Foreign")

        response = self.client.get(reverse("admin:positions_position_add"))

        form = response.context["adminform"].form
        self.assertQuerySetEqual(
            form.fields["security"].queryset.order_by("name"),
            [self.apple.security_ptr, self.exxon.security_ptr],
        )
        self.assertEqual(form.fields["broker"].initial, self.broker)

    def test_aggregated_report_without_exchange_rates(self):
        position = factories.create_position(self.apple, self.broker)

        response = self.run_action("show_aggregated_report", [position])

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["exchange_rate"])

    def test_change_actions_depend_on_position_status(self):
        model_admin = admin.site._registry[Position]
        request = RequestFactory().get("/")
        request.user = self.admin
        open_position = factories.create_position(self.apple, self.broker)
        closed_position = factories.create_position(
            self.apple,
            self.broker,
            close_price=Decimal("120"),
            closed_at=utc(2023, 5, 1),
        )

        self.assertEqual(
            model_admin.get_change_actions(request, open_position.pk, ""),
            ["close_position"],
        )
        self.assertEqual(
            model_admin.get_change_actions(request, closed_position.pk, ""),
            ["open_position"],
        )


class ClosePositionActionTests(PositionsAdminTestCase):
    def setUp(self):
        super().setUp()
        self.position = factories.create_position(self.apple, self.broker)
        self.url = reverse(
            "admin:positions_position_actions",
            kwargs={"pk": self.position.pk, "tool": "close_position"},
        )

    def test_get_renders_form(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "admin/positions/close_position_form.html")

    def test_post_closes_position(self):
        response = self.client.post(self.url, {"apply": "1", "close_price": "150.5"})

        self.assertRedirects(
            response,
            reverse("admin:positions_position_change", args=(self.position.pk,)),
            fetch_redirect_response=False,
        )
        self.position.refresh_from_db()
        self.assertEqual(self.position.close_price, Decimal("150.5"))
        self.assertIsNotNone(self.position.closed_at)

    def test_invalid_post_rerenders_form(self):
        response = self.client.post(self.url, {"apply": "1", "close_price": "abc"})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["adminForm"].form.errors)
        self.position.refresh_from_db()
        self.assertIsNone(self.position.closed_at)

    def test_already_closed_position_is_not_changed(self):
        closed_at = utc(2023, 5, 1)
        Position.objects.filter(pk=self.position.pk).update(
            close_price=Decimal("120"), closed_at=closed_at
        )

        self.client.post(self.url, {"apply": "1", "close_price": "150"})

        self.position.refresh_from_db()
        self.assertEqual(self.position.close_price, Decimal("120"))
        self.assertEqual(self.position.closed_at, closed_at)


class OpenPositionActionTests(PositionsAdminTestCase):
    def url(self, position):
        return reverse(
            "admin:positions_position_actions",
            kwargs={"pk": position.pk, "tool": "open_position"},
        )

    def test_reopens_closed_position(self):
        position = factories.create_position(
            self.apple,
            self.broker,
            close_price=Decimal("120"),
            closed_at=utc(2023, 5, 1),
        )

        response = self.client.post(self.url(position))

        self.assertRedirects(
            response,
            reverse("admin:positions_position_change", args=(position.pk,)),
            fetch_redirect_response=False,
        )
        position.refresh_from_db()
        self.assertIsNone(position.close_price)
        self.assertIsNone(position.closed_at)

    def test_open_position_is_left_unchanged(self):
        position = factories.create_position(self.apple, self.broker)

        response = self.client.post(self.url(position))

        self.assertEqual(response.status_code, 302)
        position.refresh_from_db()
        self.assertIsNone(position.closed_at)

    def test_get_is_not_allowed(self):
        position = factories.create_position(
            self.apple,
            self.broker,
            close_price=Decimal("120"),
            closed_at=utc(2023, 5, 1),
        )

        response = self.client.get(self.url(position))

        self.assertEqual(response.status_code, 405)
        position.refresh_from_db()
        self.assertTrue(position.is_closed)

    def test_change_page_shows_the_matching_button(self):
        open_position = factories.create_position(self.apple, self.broker)
        closed_position = factories.create_position(
            self.apple,
            self.broker,
            close_price=Decimal("120"),
            closed_at=utc(2023, 5, 1),
        )
        close_url = reverse(
            "admin:positions_position_actions",
            kwargs={"pk": open_position.pk, "tool": "close_position"},
        )

        open_page = self.client.get(
            reverse("admin:positions_position_change", args=(open_position.pk,))
        )
        closed_page = self.client.get(
            reverse("admin:positions_position_change", args=(closed_position.pk,))
        )

        self.assertContains(open_page, f'href="{close_url}"')
        self.assertNotContains(open_page, self.url(open_position))
        self.assertContains(closed_page, f'formaction="{self.url(closed_position)}"')
        self.assertNotContains(closed_page, "close_position")
        # A form nested in the change form is dropped by browsers, which would
        # make the button save the position instead.
        self.assertNotContains(
            closed_page, f'<form method="post" action="{self.url(closed_position)}"'
        )


class PositionsChartActionsTests(PositionsAdminTestCase):
    def setUp(self):
        super().setUp()
        self.positions = [
            factories.create_position(
                self.apple,
                self.broker,
                units="2",
                open_price="100",
                opened_at=utc(2023, 1, 10, 9),
                close_price=Decimal("110"),
                closed_at=utc(2023, 4, 5, 9),
            ),
            factories.create_position(
                self.apple,
                self.broker,
                units="1",
                open_price="50",
                opened_at=utc(2023, 1, 10, 15),
            ),
            factories.create_position(
                self.exxon,
                self.broker,
                units="4",
                open_price="25",
                opened_at=utc(2023, 2, 20, 9),
                close_price=Decimal("30"),
                closed_at=utc(2023, 4, 6, 9),
            ),
        ]
        self.closed_positions = [self.positions[0], self.positions[2]]

    def test_daily_invested_amount(self):
        response = self.run_action("show_daily_invested_amount", self.positions)

        self.assertEqual(
            self.chart_data(response),
            {"10.1.2023": Decimal("250"), "20.2.2023": Decimal("100")},
        )

    def test_monthly_invested_amount(self):
        response = self.run_action("show_monthly_invested_amount", self.positions)

        self.assertEqual(
            self.chart_data(response),
            {"1.2023": Decimal("250"), "2.2023": Decimal("100")},
        )

    def test_quarterly_invested_amount(self):
        response = self.run_action("show_quarterly_invested_amount", self.positions)

        self.assertEqual(self.chart_data(response), {"1/2023": Decimal("350")})

    def test_daily_closed_amount(self):
        response = self.run_action("show_daily_closed_amount", self.closed_positions)

        self.assertEqual(
            self.chart_data(response),
            {"5.4.2023": Decimal("220"), "6.4.2023": Decimal("120")},
        )

    def test_monthly_closed_amount(self):
        response = self.run_action("show_monthly_closed_amount", self.closed_positions)

        self.assertEqual(self.chart_data(response), {"4.2023": Decimal("340")})

    def test_quarterly_closed_amount(self):
        response = self.run_action(
            "show_quarterly_closed_amount", self.closed_positions
        )

        self.assertEqual(self.chart_data(response), {"2/2023": Decimal("340")})

    def test_daily_opened_positions(self):
        response = self.run_action("show_daily_opened_positions", self.positions)

        self.assertEqual(self.chart_data(response), {"10.1.2023": 2, "20.2.2023": 1})

    def test_monthly_opened_positions(self):
        response = self.run_action("show_monthly_opened_positions", self.positions)

        self.assertEqual(self.chart_data(response), {"1.2023": 2, "2.2023": 1})

    def test_quarterly_opened_positions(self):
        response = self.run_action("show_quarterly_opened_positions", self.positions)

        self.assertEqual(self.chart_data(response), {"1/2023": 3})

    def test_daily_closed_positions(self):
        response = self.run_action("show_daily_closed_positions", self.closed_positions)

        self.assertEqual(self.chart_data(response), {"5.4.2023": 1, "6.4.2023": 1})

    def test_monthly_closed_positions(self):
        response = self.run_action(
            "show_monthly_closed_positions", self.closed_positions
        )

        self.assertEqual(self.chart_data(response), {"4.2023": 2})

    def test_quarterly_closed_positions(self):
        response = self.run_action(
            "show_quarterly_closed_positions", self.closed_positions
        )

        self.assertEqual(self.chart_data(response), {"2/2023": 2})

    def test_securities_by_invested_amount(self):
        response = self.run_action("show_securities_by_invested_amount", self.positions)

        self.assertEqual(
            self.chart_data(response),
            {"Apple": Decimal("250"), "Exxon": Decimal("100")},
        )
        self.assertEqual(response.context["chart_type"], "pie")

    def test_sectors_by_invested_amount_with_bonds(self):
        bond = factories.create_bond(self.admin)
        bond_position = factories.create_position(
            bond, self.broker, units="1", open_price="40"
        )

        response = self.run_action(
            "show_sectors_by_invested_amount", self.positions + [bond_position]
        )

        self.assertEqual(self.chart_data(response)["Other"], Decimal("40"))

    def test_sectors_by_invested_amount(self):
        response = self.run_action("show_sectors_by_invested_amount", self.positions)

        self.assertEqual(
            self.chart_data(response),
            {"Information Technology": Decimal("250"), "Energy": Decimal("100")},
        )
        self.assertEqual(response.context["chart_type"], "pie")


class PositionsReportActionsTests(PositionsAdminTestCase):
    def setUp(self):
        super().setUp()
        usd = factories.create_currency(code="USD")
        factories.create_exchange_rate(usd, date(2023, 1, 6), "1.80")
        factories.create_exchange_rate(usd, date(2023, 1, 11), "1.85")
        factories.create_exchange_rate(usd, date(2023, 1, 13), "1.90")

        self.closed = factories.create_position(
            self.apple,
            self.broker,
            units="2",
            open_price="100",
            opened_at=utc(2023, 1, 10, 10),
            close_price=Decimal("110"),
            closed_at=utc(2023, 1, 12, 10),
        )
        self.open = factories.create_position(
            self.exxon,
            self.broker,
            units="4",
            open_price="25",
            opened_at=utc(2023, 1, 9, 10),
        )
        self.positions = [self.closed, self.open]

    def test_aggregated_report(self):
        response = self.run_action("show_aggregated_report", self.positions)

        self.assertEqual(response.status_code, 200)
        data = response.context["data"]
        self.assertEqual(data["open_amount"], Decimal("300"))
        self.assertEqual(data["close_amount"], Decimal("220"))
        self.assertEqual(data["unrealized_amount"], Decimal("100"))
        self.assertEqual(data["profit_or_loss"], Decimal("20"))
        self.assertEqual(data["position_count"], 2)
        self.assertEqual(data["units_sum"], Decimal("6"))
        self.assertEqual(response.context["exchange_rate"], Decimal("1.90"))

    def test_position_report(self):
        response = self.run_action("show_position_report", self.positions)

        self.assertEqual(response.status_code, 200)
        rows = list(response.context["data"])
        self.assertEqual([row["security__name"] for row in rows], ["Exxon", "Apple"])
        self.assertEqual(rows[0]["unrealized_amount"], Decimal("100"))
        self.assertIsNone(rows[0]["profit_or_loss"])
        self.assertEqual(rows[1]["profit_or_loss"], Decimal("20"))
        self.assertIsNone(rows[1]["unrealized_amount"])
        self.assertIsNone(response.context["exchange_rates"])
        self.assertFalse(response.context["is_in_local_currency"])

    def test_local_currency_report_fills_missing_rates_with_previous_ones(self):
        response = self.run_action(
            "show_local_currency_position_report", self.positions
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["is_in_local_currency"])
        self.assertFalse(response.context["is_tax_report"])
        rates = {
            day: rate.rate
            for day, rate in response.context["exchange_rates"].items()
            if day >= "2023-01-09"
        }
        self.assertEqual(
            rates,
            {
                "2023-01-09": Decimal("1.80"),
                "2023-01-10": Decimal("1.80"),
                "2023-01-11": Decimal("1.85"),
                "2023-01-12": Decimal("1.85"),
            },
        )
        # Apple: 2 * 110 * 1.85 - 2 * 100 * 1.80
        self.assertContains(response, "47.00")

    def test_tax_report(self):
        response = self.run_action("show_tax_report", self.positions)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["is_in_local_currency"])
        self.assertTrue(response.context["is_tax_report"])
        # Exxon unrealized amount: 100 * 1.80
        self.assertContains(response, "180.00")

    def test_local_currency_report_covers_the_latest_close_date(self):
        # Opened before the last position but closed after it was opened.
        self.closed.opened_at = utc(2023, 1, 9, 10)
        self.closed.save()
        self.open.opened_at = utc(2023, 1, 10, 10)
        self.open.save()

        response = self.run_action(
            "show_local_currency_position_report", self.positions
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["exchange_rates"]["2023-01-12"].rate, Decimal("1.85")
        )

    def test_local_currency_report_without_earlier_rates(self):
        ExchangeRate.objects.filter(date__lt=date(2023, 1, 11)).delete()

        response = self.run_action(
            "show_local_currency_position_report", self.positions
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No exchange rate found")
