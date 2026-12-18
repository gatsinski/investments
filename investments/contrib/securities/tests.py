import json
from datetime import datetime, timezone
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from investments.contrib.securities import constants
from investments.tests import factories


class StockModelTests(TestCase):
    def setUp(self):
        self.user = factories.create_user()
        self.broker = factories.create_broker(self.user)
        self.stock = factories.create_stock(self.user, name="Apple")

    def test_str_returns_name(self):
        self.assertEqual(str(self.stock), "Apple")

    def test_default_type_is_common_stock(self):
        self.assertEqual(self.stock.type, constants.COMMON_STOCK)

    def test_units_is_none_without_positions(self):
        self.assertIsNone(self.stock.units)

    def test_units_sums_only_open_positions(self):
        factories.create_position(self.stock, self.broker, units="1.5")
        factories.create_position(self.stock, self.broker, units="2")
        factories.create_position(
            self.stock,
            self.broker,
            units="10",
            close_price=Decimal("120"),
            closed_at=datetime(2023, 3, 1, tzinfo=timezone.utc),
        )

        self.assertEqual(self.stock.units, Decimal("3.5"))


class BondModelTests(TestCase):
    def test_str_and_default_type(self):
        bond = factories.create_bond(factories.create_user(), name="US Treasury")

        self.assertEqual(str(bond), "US Treasury")
        self.assertEqual(bond.type, constants.GOVERNMENT_BOND)


class SecuritiesAdminTests(TestCase):
    def setUp(self):
        self.admin = factories.create_superuser()
        self.client.force_login(self.admin)

    def test_changelists_render(self):
        factories.create_stock(self.admin)
        factories.create_bond(self.admin)

        for name in ("security", "stock", "bond"):
            with self.subTest(name=name):
                response = self.client.get(
                    reverse("admin:securities_%s_changelist" % name)
                )
                self.assertEqual(response.status_code, 200)

    def test_add_form_defaults_user_to_current_user(self):
        response = self.client.get(reverse("admin:securities_stock_add"))

        self.assertEqual(response.context["adminform"].form["user"].initial, self.admin)

    def test_autocomplete_only_returns_securities_of_current_user(self):
        own = factories.create_stock(self.admin, name="Apple")
        factories.create_stock(factories.create_user(), name="Apple Inc")

        response = self.client.get(
            reverse("admin:autocomplete"),
            {
                "term": "Apple",
                "app_label": "positions",
                "model_name": "position",
                "field_name": "security",
            },
        )

        results = response.json()["results"]
        self.assertEqual([result["id"] for result in results], [str(own.pk)])

    def test_sectors_by_number_of_companies_action(self):
        stocks = [
            factories.create_stock(self.admin, sector=constants.ENERGY),
            factories.create_stock(self.admin, sector=constants.ENERGY),
            factories.create_stock(self.admin, sector=constants.UTILITIES),
        ]

        response = self.client.post(
            reverse("admin:securities_stock_changelist"),
            {
                "action": "get_sectors_by_number_of_companies",
                "_selected_action": [str(stock.pk) for stock in stocks],
            },
        )

        self.assertEqual(response.status_code, 200)
        data = json.loads(response.context["data"])
        self.assertEqual(
            dict(zip(data["labels"], data["datasets"][0]["data"])),
            {"Energy": 2, "Utilities": 1},
        )
