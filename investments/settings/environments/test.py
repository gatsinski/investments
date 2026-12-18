from os import environ

DEBUG = False
ALLOWED_HOSTS = ["*"]
SECRET_KEY = "SECRET_KEY"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# SQLite by default; set POSTGRES_HOST to run against Postgres like production.
if environ.get("POSTGRES_HOST"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": environ.get("POSTGRES_DB", "investments"),
            "USER": environ.get("POSTGRES_USER", "investments"),
            "PASSWORD": environ.get("POSTGRES_PASSWORD", "investments"),
            "HOST": environ["POSTGRES_HOST"],
            "PORT": environ.get("POSTGRES_PORT", "5432"),
        }
    }
