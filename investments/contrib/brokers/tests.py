from django.test import TestCase

from investments.tests import factories


class BrokerModelTests(TestCase):
    def test_str_returns_name(self):
        broker = factories.create_broker(factories.create_user(), name="eToro")

        self.assertEqual(str(broker), "eToro")
