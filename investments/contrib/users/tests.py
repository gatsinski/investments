from django.contrib.auth import get_user_model
from django.test import TestCase

UserModel = get_user_model()


class UserManagerTests(TestCase):
    def test_create_user_normalizes_email_and_hashes_password(self):
        user = UserModel.objects.create_user("john@EXAMPLE.com", "secret")

        self.assertEqual(user.email, "john@example.com")
        self.assertTrue(user.check_password("secret"))
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_create_user_requires_email(self):
        with self.assertRaises(ValueError):
            UserModel.objects.create_user("", "secret")

    def test_create_superuser_sets_flags(self):
        user = UserModel.objects.create_superuser("admin@example.com", "secret")

        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)

    def test_create_superuser_rejects_non_staff(self):
        with self.assertRaises(ValueError):
            UserModel.objects.create_superuser(
                "admin@example.com", "secret", is_staff=False
            )

    def test_create_superuser_rejects_non_superuser(self):
        with self.assertRaises(ValueError):
            UserModel.objects.create_superuser(
                "admin@example.com", "secret", is_superuser=False
            )


class UserModelTests(TestCase):
    def test_str_returns_email(self):
        user = UserModel.objects.create_user("john@example.com", "secret")

        self.assertEqual(str(user), "john@example.com")

    def test_username_is_optional(self):
        first = UserModel.objects.create_user("first@example.com", "secret")
        second = UserModel.objects.create_user("second@example.com", "secret")

        self.assertIsNone(first.username)
        self.assertIsNone(second.username)

    def test_users_are_ordered_by_newest_first(self):
        first = UserModel.objects.create_user("first@example.com", "secret")
        second = UserModel.objects.create_user("second@example.com", "secret")

        self.assertEqual(list(UserModel.objects.all()), [second, first])
