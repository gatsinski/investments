from io import StringIO

from django.contrib.staticfiles import finders
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import translation

from investments.tests import factories


class ProjectTests(SimpleTestCase):
    def test_system_checks_pass(self):
        out = StringIO()

        call_command("check", stdout=out)

        self.assertIn("no issues", out.getvalue())

    def test_wsgi_and_asgi_applications_load(self):
        from investments.asgi import application as asgi_application
        from investments.wsgi import application as wsgi_application

        self.assertTrue(callable(asgi_application))
        self.assertTrue(callable(wsgi_application))

    def test_static_files_are_found(self):
        for path in ("admin.css", "chart.min.js", "admin/css/forms.css"):
            with self.subTest(path=path):
                self.assertIsNotNone(finders.find(path))


class MigrationsTests(TestCase):
    def test_models_have_no_missing_migrations(self):
        out = StringIO()

        call_command("makemigrations", "--check", "--dry-run", stdout=out)

        self.assertIn("No changes detected", out.getvalue())


class InternationalizationTests(TestCase):
    def setUp(self):
        self.client.force_login(factories.create_superuser())

    def test_root_redirects_to_default_language(self):
        response = self.client.get("/")

        self.assertRedirects(response, "/en-us/", fetch_redirect_response=False)

    def test_admin_urls_are_prefixed_with_language(self):
        for language in ("en-us", "bg-bg"):
            with self.subTest(language=language), translation.override(language):
                url = reverse("admin:positions_position_changelist")

                response = self.client.get(url)

                self.assertTrue(url.startswith(f"/{language}/"))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.wsgi_request.LANGUAGE_CODE, language)
