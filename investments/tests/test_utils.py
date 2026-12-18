from django.test import SimpleTestCase

from investments import chart_constants
from investments.utils import admin as utils


class FakeQuerySet(list):
    def first(self):
        return self[0]

    def last(self):
        return self[-1]


class GetChartDataTests(SimpleTestCase):
    def test_builds_single_dataset(self):
        queryset = [{"label": "A", "value": 1}, {"label": "B", "value": 2}]

        self.assertEqual(
            utils.get_chart_data(queryset, label="Amount", colors=["#fff"]),
            {
                "labels": ["A", "B"],
                "datasets": [
                    {"label": "Amount", "data": [1, 2], "backgroundColor": ["#fff"]}
                ],
            },
        )

    def test_maps_labels(self):
        queryset = [{"label": 10, "value": 1}]

        data = utils.get_chart_data(
            queryset, label="Amount", colors=[], label_map={10: "Energy"}
        )

        self.assertEqual(data["labels"], ["Energy"])


class GetAllPeriodsTests(SimpleTestCase):
    def test_get_all_days_spans_month_boundary(self):
        queryset = FakeQuerySet([{"label": "30.1.2023"}, {"label": "2.2.2023"}])

        self.assertEqual(
            list(utils.get_all_days(queryset)),
            ["30.1.2023", "31.1.2023", "1.2.2023", "2.2.2023"],
        )

    def test_get_all_months_spans_year_boundary(self):
        queryset = FakeQuerySet([{"label": "11.2022"}, {"label": "2.2023"}])

        self.assertEqual(
            list(utils.get_all_months(queryset)),
            ["11.2022", "12.2022", "1.2023", "2.2023"],
        )

    def test_get_all_quarters_spans_year_boundary(self):
        queryset = FakeQuerySet([{"label": "3/2022"}, {"label": "2/2023"}])

        self.assertEqual(
            list(utils.get_all_quarters(queryset)),
            ["3/2022", "4/2022", "1/2023", "2/2023"],
        )

    def test_get_all_years(self):
        queryset = FakeQuerySet([{"label": 2020}, {"label": 2023}])

        self.assertEqual(list(utils.get_all_years(queryset)), [2020, 2021, 2022, 2023])

    def test_periods_start_empty(self):
        queryset = FakeQuerySet([{"label": 2020}, {"label": 2021}])

        self.assertEqual(utils.get_all_years(queryset), {2020: None, 2021: None})


class GetColorTests(SimpleTestCase):
    def test_wraps_around(self):
        colors_count = len(chart_constants.COLORS)

        self.assertEqual(utils.get_color(0), chart_constants.COLORS[0])
        self.assertEqual(utils.get_color(colors_count + 1), chart_constants.COLORS[1])
