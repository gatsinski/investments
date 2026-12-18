from django.test import TestCase

from investments.tests import factories


class TagModelTests(TestCase):
    def test_str_returns_name(self):
        self.assertEqual(str(factories.create_tag(name="Growth")), "Growth")
