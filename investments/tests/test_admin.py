import shutil
import tempfile
from datetime import date, datetime, timezone
from decimal import Decimal

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from investments.contrib.brokers.models import Broker
from investments.contrib.currencies.models import Currency
from investments.contrib.payments import constants as payment_constants
from investments.contrib.payments.models import DividendPayment, InterestPayment
from investments.contrib.positions.models import Position
from investments.contrib.securities import constants as security_constants
from investments.contrib.securities.models import Bond, Stock
from investments.contrib.statements.models import Statement
from investments.contrib.tags.models import Tag
from investments.tests import factories


class AdminSmokeTests(TestCase):
    """Open every page of every registered model admin."""

    def setUp(self):
        media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media_root)
        settings_override = override_settings(MEDIA_ROOT=media_root)
        settings_override.enable()
        self.addCleanup(settings_override.disable)

        self.admin = factories.create_superuser()
        self.client.force_login(self.admin)

        broker = factories.create_broker(self.admin)
        stock = factories.create_stock(self.admin, notes="Tech")
        bond = factories.create_bond(self.admin)
        tag = factories.create_tag()
        position = factories.create_position(
            stock,
            broker,
            close_price=Decimal("120"),
            closed_at=datetime(2023, 3, 1, tzinfo=timezone.utc),
        )
        position.tags.add(tag)
        factories.create_position(bond, broker)
        payment = factories.create_dividend_payment(
            position, withheld_tax=Decimal("1"), withheld_tax_rate=Decimal("10")
        )
        payment.tags.add(tag)
        factories.create_interest_payment(position)
        usd = factories.create_currency(code="USD")
        factories.create_exchange_rate(usd, date(2023, 1, 2), "1.8")
        statement = Statement(name="2023", user=self.admin)
        statement.statement.save("statement.csv", ContentFile("Action,Time\n"))

    def model_admins(self):
        for model, model_admin in admin.site._registry.items():
            if model._meta.app_label in ("auth",):
                continue
            yield model, model_admin

    def url(self, model, name, *args):
        opts = model._meta
        return reverse(
            "admin:%s_%s_%s" % (opts.app_label, opts.model_name, name), args=args
        )

    def test_index_and_app_pages(self):
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 200)

        for app_label in {model._meta.app_label for model, _ in self.model_admins()}:
            with self.subTest(app_label=app_label):
                response = self.client.get(reverse("admin:app_list", args=(app_label,)))
                self.assertEqual(response.status_code, 200)

    def test_changelist_with_every_filter_choice(self):
        for model, _ in self.model_admins():
            with self.subTest(model=model.__name__):
                url = self.url(model, "changelist")
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertGreater(response.context["cl"].result_count, 0)

                for spec in response.context["cl"].filter_specs:
                    for choice in spec.choices(response.context["cl"]):
                        query_string = choice["query_string"]
                        with self.subTest(filter=spec.title, choice=query_string):
                            filtered = self.client.get(url + query_string)
                            self.assertEqual(filtered.status_code, 200)

    def test_changelist_search(self):
        for model, model_admin in self.model_admins():
            if not model_admin.search_fields:
                continue

            with self.subTest(model=model.__name__):
                response = self.client.get(self.url(model, "changelist"), {"q": "a"})
                self.assertEqual(response.status_code, 200)

    def test_changelist_sorted_by_every_column(self):
        for model, model_admin in self.model_admins():
            url = self.url(model, "changelist")
            for index in range(1, len(model_admin.list_display) + 1):
                with self.subTest(model=model.__name__, column=index):
                    response = self.client.get(url, {"o": str(index)})
                    self.assertEqual(response.status_code, 200)

    def test_date_hierarchy_drilldown(self):
        for model, model_admin in self.model_admins():
            if not model_admin.date_hierarchy:
                continue

            field = model_admin.date_hierarchy
            obj = model._default_manager.first()
            value = getattr(obj, field)
            url = self.url(model, "changelist")
            for params in (
                {f"{field}__year": value.year},
                {f"{field}__year": value.year, f"{field}__month": value.month},
                {
                    f"{field}__year": value.year,
                    f"{field}__month": value.month,
                    f"{field}__day": value.day,
                },
            ):
                with self.subTest(model=model.__name__, params=params):
                    response = self.client.get(url, params)
                    self.assertEqual(response.status_code, 200)
                    self.assertGreater(response.context["cl"].result_count, 0)

    def test_add_change_delete_and_history_pages(self):
        for model, _ in self.model_admins():
            obj = model._default_manager.first()

            for name, args in (
                ("add", ()),
                ("change", (obj.pk,)),
                ("delete", (obj.pk,)),
                ("history", (obj.pk,)),
            ):
                with self.subTest(model=model.__name__, page=name):
                    response = self.client.get(self.url(model, name, *args))
                    self.assertEqual(response.status_code, 200)

    def test_bulk_delete_confirmation(self):
        for model, _ in self.model_admins():
            with self.subTest(model=model.__name__):
                response = self.client.post(
                    self.url(model, "changelist"),
                    {
                        "action": "delete_selected",
                        "_selected_action": [
                            str(pk)
                            for pk in model._default_manager.values_list(
                                "pk", flat=True
                            )
                        ],
                    },
                )
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(
                    response, "admin/delete_selected_confirmation.html"
                )


class AdminAccessTests(TestCase):
    def test_anonymous_user_is_redirected_to_login(self):
        url = reverse("admin:positions_position_changelist")

        response = self.client.get(url)

        self.assertRedirects(
            response,
            reverse("admin:login") + "?next=" + url,
            fetch_redirect_response=False,
        )

    def test_login_page_and_login(self):
        factories.create_superuser(email="admin@example.com", password="secret")

        self.assertEqual(self.client.get(reverse("admin:login")).status_code, 200)
        response = self.client.post(
            reverse("admin:login"),
            {
                "username": "admin@example.com",
                "password": "secret",
                "next": reverse("admin:index"),
            },
        )

        self.assertRedirects(
            response, reverse("admin:index"), fetch_redirect_response=False
        )

    def test_logout(self):
        self.client.force_login(factories.create_superuser())

        response = self.client.post(reverse("admin:logout"))

        self.assertEqual(response.status_code, 200)
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 302)

    def test_non_staff_user_is_denied(self):
        self.client.force_login(factories.create_user())

        response = self.client.get(reverse("admin:index"))

        self.assertEqual(response.status_code, 302)

    def test_staff_user_without_permissions_cannot_open_changelists(self):
        self.client.force_login(factories.create_user(is_staff=True))

        response = self.client.get(reverse("admin:positions_position_changelist"))

        self.assertEqual(response.status_code, 403)


class AdminFormsTests(TestCase):
    """Create, edit and delete objects through the admin forms."""

    def setUp(self):
        self.admin = factories.create_superuser()
        self.client.force_login(self.admin)
        self.broker = factories.create_broker(self.admin)
        self.stock = factories.create_stock(self.admin)

    def post(self, url_name, data, *args):
        url = reverse(url_name, args=args)
        form = self.client.get(url).context["adminform"].form

        # UUID primary keys are editable fields the browser submits prefilled.
        if "uuid" in form.fields and "uuid" not in data:
            data = {**data, "uuid": form["uuid"].value()}

        response = self.client.post(url, data)
        if response.status_code != 302:
            errors = response.context["adminform"].form.errors
            self.fail(f"Form was not saved: {errors}")
        return response

    def test_add_broker(self):
        self.post("admin:brokers_broker_add", {"name": "IBKR", "user": self.admin.pk})

        self.assertTrue(Broker.objects.filter(name="IBKR").exists())

    def test_add_stock(self):
        self.post(
            "admin:securities_stock_add",
            {
                "name": "Exxon",
                "user": self.admin.pk,
                "symbol": "XOM",
                "aliases": "",
                "sector": security_constants.ENERGY,
                "type": security_constants.PREFERRED_STOCK,
                "notes": "",
            },
        )

        stock = Stock.objects.get(symbol="XOM")
        self.assertEqual(stock.type, security_constants.PREFERRED_STOCK)

    def test_add_bond(self):
        self.post(
            "admin:securities_bond_add",
            {
                "name": "Bund",
                "user": self.admin.pk,
                "type": security_constants.GOVERNMENT_BOND,
                "notes": "",
            },
        )

        self.assertTrue(Bond.objects.filter(name="Bund").exists())

    def test_add_and_edit_position(self):
        tag = factories.create_tag()
        data = {
            "position_id": "P-1",
            "units": "1.5",
            "open_price": "100.25",
            "close_price": "",
            "security": self.stock.pk,
            "broker": self.broker.pk,
            "tags": [tag.pk],
            "opened_at_0": "2023-01-10",
            "opened_at_1": "12:30:00",
            "closed_at_0": "",
            "closed_at_1": "",
            "notes": "",
        }

        self.post("admin:positions_position_add", data)

        position = Position.objects.get(position_id="P-1")
        self.assertEqual(position.open_price, Decimal("100.25"))
        self.assertEqual(
            position.opened_at, datetime(2023, 1, 10, 12, 30, tzinfo=timezone.utc)
        )
        self.assertEqual(list(position.tags.all()), [tag])

        data.update(close_price="110", closed_at_0="2023-02-01", closed_at_1="10:00:00")
        self.post("admin:positions_position_change", data, position.pk)

        position.refresh_from_db()
        self.assertTrue(position.is_closed)

    def test_add_dividend_and_interest_payments(self):
        position = factories.create_position(self.stock, self.broker)
        data = {
            "recorded_on": "2023-03-15",
            "amount": "1.50",
            "withheld_tax": "0.15",
            "withheld_tax_rate": "10",
            "position": position.pk,
            "notes": "",
        }

        self.post(
            "admin:payments_dividendpayment_add",
            {**data, "type": payment_constants.QUARTERLY},
        )
        self.post("admin:payments_interestpayment_add", data)

        dividend = DividendPayment.objects.get()
        self.assertEqual(dividend.type, payment_constants.QUARTERLY)
        self.assertEqual(dividend.withheld_tax, Decimal("0.15"))
        self.assertEqual(InterestPayment.objects.get().amount, Decimal("1.50"))

    def test_add_currency_and_exchange_rate(self):
        self.post(
            "admin:currencies_currency_add",
            {"name": "US Dollar", "code": "USD", "nominal": "1"},
        )
        currency = Currency.objects.get(code="USD")

        self.post(
            "admin:currencies_exchangerate_add",
            {"currency": currency.pk, "date": "2023-01-02", "rate": "1.80123"},
        )

        self.assertEqual(currency.exchange_rates.get().rate, Decimal("1.80123"))

    def test_duplicate_exchange_rate_is_rejected(self):
        currency = factories.create_currency()
        factories.create_exchange_rate(currency, date(2023, 1, 2), "1.8")

        response = self.client.post(
            reverse("admin:currencies_exchangerate_add"),
            {"currency": currency.pk, "date": "2023-01-02", "rate": "1.9"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["adminform"].form.errors)

    def test_add_tag(self):
        self.post("admin:tags_tag_add", {"name": "Growth"})

        self.assertTrue(Tag.objects.filter(name="Growth").exists())

    def test_add_and_edit_user(self):
        self.post(
            "admin:users_user_add",
            {
                "email": "new@example.com",
                "first_name": "New",
                "last_name": "User",
                "password1": "a-Strong-passw0rd",
                "password2": "a-Strong-passw0rd",
            },
        )

        user = get_user_model().objects.get(email="new@example.com")
        self.assertTrue(user.check_password("a-Strong-passw0rd"))

        response = self.client.get(reverse("admin:users_user_change", args=(user.pk,)))
        form = response.context["adminform"].form
        data = {
            name: value
            for name, value in form.initial.items()
            if name in form.fields and value is not None
        }
        data.update(
            {
                "first_name": "Renamed",
                "date_joined_0": user.date_joined.strftime("%Y-%m-%d"),
                "date_joined_1": user.date_joined.strftime("%H:%M:%S"),
                "groups": [],
                "user_permissions": [],
            }
        )
        data.pop("date_joined", None)
        data.pop("last_login", None)
        data.pop("password", None)
        self.post("admin:users_user_change", data, user.pk)

        user.refresh_from_db()
        self.assertEqual(user.first_name, "Renamed")

    def test_upload_statement(self):
        media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media_root)

        with override_settings(MEDIA_ROOT=media_root):
            self.post(
                "admin:statements_statement_add",
                {
                    "name": "2023",
                    "user": self.admin.pk,
                    "statement": SimpleUploadedFile(
                        "statement.csv", b"Action,Time\n", "text/csv"
                    ),
                },
            )

            with Statement.objects.get().statement.open() as file:
                self.assertEqual(file.read(), b"Action,Time\n")

    def test_delete_position_cascades_to_payments(self):
        position = factories.create_position(self.stock, self.broker)
        factories.create_dividend_payment(position)

        response = self.client.post(
            reverse("admin:positions_position_delete", args=(position.pk,)),
            {"post": "yes"},
        )

        self.assertEqual(response.status_code, 302)

        self.assertFalse(Position.objects.exists())
        self.assertFalse(DividendPayment.objects.exists())

    def test_bulk_delete_stocks(self):
        other = factories.create_stock(self.admin, name="Exxon", symbol="XOM")

        response = self.client.post(
            reverse("admin:securities_stock_changelist"),
            {
                "action": "delete_selected",
                "post": "yes",
                "_selected_action": [str(self.stock.pk), str(other.pk)],
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(Stock.objects.exists())
