from decimal import Decimal

import pandas
from django.contrib import admin
from django.shortcuts import render
from django.utils.translation import gettext_lazy as _

from investments.utils.admin import get_exchange_rates

from .models import Statement


def read_statement(statement, actions):
    df = pandas.read_csv(statement)
    # Newer exports name the column "Time (UTC)" and include the offset.
    df = df.rename(columns={"Time (UTC)": "Time"})
    df = df[df["Action"].isin(actions)].copy()
    df["Time"] = pandas.to_datetime(df["Time"], utc=True)
    return df


def get_dates_range(df):
    if df.empty:
        return None
    return df["Time"].min().date(), df["Time"].max().date()


@admin.register(Statement)
class StatementsAdmin(admin.ModelAdmin):
    list_filter = ("user", "created_at", "updated_at")
    list_display = ("uuid", "name", "user", "statement", "created_at", "updated_at")
    list_per_page = 15
    date_hierarchy = "created_at"
    actions = [
        "show_sales_report",
        "show_payment_report",
    ]

    @admin.action(description=_("Show sales report"))
    def show_sales_report(self, request, queryset):
        df = read_statement(queryset.first().statement, ["Market sell", "Limit sell"])

        total_buy_price = 0
        total_sell_price = 0
        profit = 0
        loss = 0

        dates_range = get_dates_range(df)
        exchange_rates_usd = (
            get_exchange_rates("USD", *dates_range) if dates_range else {}
        )
        exchange_rate_eur = Decimal("1.95583")

        for index, row in df.iterrows():
            date = row["Time"].date()

            def to_eur(column):
                return self.get_value_in_eur(
                    value=Decimal(str(row[column])),
                    currency=row["Currency (%s)" % column],
                    date=date,
                    exchange_rates_usd=exchange_rates_usd,
                    exchange_rate_eur=exchange_rate_eur,
                )

            # "Total" is the sale proceeds and "Result" the profit on them.
            sell_price = to_eur("Total")
            result = to_eur("Result")

            total_sell_price += sell_price
            total_buy_price += sell_price - result

            if result > 0:
                profit += result
            else:
                loss += result

        return render(
            request,
            "admin/reports/sales_report.html",
            context={
                **self.admin_site.each_context(request),
                "opts": self.model._meta,
                "total_buy_price": total_buy_price,
                "total_sell_price": total_sell_price,
                "profit": profit,
                "loss": loss,
                "result": profit + loss,
                "exchange_rate_eur": exchange_rate_eur,
            },
        )

    @admin.action(description=_("Show payment report"))
    def show_payment_report(self, request, queryset):
        df = read_statement(queryset.first().statement, ["Dividend (Dividend)"])

        processed_data = []

        dates_range = get_dates_range(df)
        exchange_rates_usd = (
            get_exchange_rates("USD", *dates_range) if dates_range else {}
        )
        exchange_rate_eur = Decimal("1.95583")

        for index, row in df.iterrows():
            date = row["Time"].date()
            received_amount = Decimal(str(row["Total"]))  # EUR

            def get_total():
                raw_result = Decimal(str(row["Result"]))  # EUR or BGN
                currency = row["Currency (Result)"]

                return self.get_value_in_eur(
                    value=raw_result,
                    currency=currency,
                    date=date,
                    exchange_rates_usd=exchange_rates_usd,
                    exchange_rate_eur=exchange_rate_eur,
                )

            # pandas reads an empty cell as NaN
            if pandas.isna(row["Withholding tax"]):
                withheld_tax = Decimal(0)
            else:
                withheld_tax = self.get_value_in_eur(
                    Decimal(str(row["Withholding tax"])),
                    row["Currency (Withholding tax)"],
                    date,
                    exchange_rates_usd,
                    exchange_rate_eur,
                )
            gross_amount = received_amount + withheld_tax  # EUR

            processed_row = {
                "date": date,
                "symbol": row["Ticker"],
                "name": row["Name"],
                "gross_amount": gross_amount,
                "withhold_tax": withheld_tax,
                "tax_to_pay": (0 if withheld_tax else received_amount * Decimal("0.1")),
            }
            processed_data.append(processed_row)

        return render(
            request,
            "admin/reports/payment_report.html",
            context={
                **self.admin_site.each_context(request),
                "opts": self.model._meta,
                "data": processed_data,
                "exchange_rates_usd": exchange_rates_usd,
                "exchange_rate_eur": exchange_rate_eur,
            },
        )

    def get_value_in_eur(
        self, value, currency, date, exchange_rates_usd, exchange_rate_eur
    ):
        if currency == "EUR":
            return value
        elif currency == "USD":
            us_rate = exchange_rates_usd.get(date.isoformat()).rate
            in_bgn = value * us_rate
            in_eur = in_bgn / exchange_rate_eur
            return in_eur
        elif currency == "BGN":
            return value / exchange_rate_eur
