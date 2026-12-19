from decimal import Decimal

from django.core import validators
from django.db import migrations, models

BGN_PER_EUR = Decimal("1.95583")
PRECISION = Decimal("0.000001")


def convert_rates(apps, convert_lev_rate, convert_euro_rate):
    ExchangeRate = apps.get_model("currencies", "ExchangeRate")
    rates = list(ExchangeRate.objects.select_related("currency"))

    for rate in rates:
        # BNB publishes in euro, and per single unit, since 2026.
        if rate.date.year < 2026:
            converted = convert_lev_rate(rate.rate)
        else:
            converted = convert_euro_rate(rate.rate, rate.currency.nominal)

        rate.rate = converted.quantize(PRECISION)

    ExchangeRate.objects.bulk_update(rates, ["rate"], batch_size=500)


def to_eur(apps, schema_editor):
    convert_rates(
        apps,
        lambda rate: rate / BGN_PER_EUR,
        lambda rate, nominal: rate * nominal,
    )


def to_bgn(apps, schema_editor):
    convert_rates(
        apps,
        lambda rate: rate * BGN_PER_EUR,
        lambda rate, nominal: rate / nominal,
    )


class Migration(migrations.Migration):
    dependencies = [
        ("currencies", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="currency",
            name="nominal",
            field=models.PositiveIntegerField(default=1, verbose_name="Nominal"),
        ),
        migrations.AlterField(
            model_name="exchangerate",
            name="rate",
            field=models.DecimalField(
                decimal_places=6,
                help_text="The price in EUR of the currency's nominal amount.",
                max_digits=15,
                validators=[validators.MinValueValidator(0)],
                verbose_name="Rate",
            ),
        ),
        migrations.RunPython(to_eur, to_bgn),
    ]
