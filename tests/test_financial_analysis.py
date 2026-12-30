import unittest
from decimal import Decimal

from finance.analysis import (
    FinancialPlan,
    FinancialScenario,
    analyze_financial_plan,
)


class FinancialAnalysisTests(unittest.TestCase):

    def make_plan(self):
        return FinancialPlan(
            currency="INR",
            initial_investment=Decimal("10000"),
            starting_cash=Decimal("50000"),
            scenarios=(
                FinancialScenario(
                    "expected",
                    Decimal("20000"),
                    Decimal("5000"),
                    Decimal("5000"),
                ),
                FinancialScenario(
                    "worst",
                    Decimal("5000"),
                    Decimal("5000"),
                    Decimal("2500"),
                ),
            ),
        )

    def test_expected_scenario_calculations(self):
        result = analyze_financial_plan(self.make_plan())
        expected = result["results"][0]

        self.assertEqual(expected["monthly_profit_or_loss"], Decimal("10000"))
        self.assertEqual(expected["monthly_operating_costs"], Decimal("10000"))
        self.assertEqual(expected["monthly_roi_percent"], Decimal("100"))
        self.assertEqual(expected["payback_months"], Decimal("1"))
        self.assertEqual(expected["break_even_monthly_revenue"], Decimal("5000") / Decimal("0.75"))
        self.assertTrue(expected["is_profitable"])

    def test_loss_scenario_and_cash_runway(self):
        result = analyze_financial_plan(self.make_plan())
        worst = result["results"][1]

        self.assertEqual(worst["monthly_profit_or_loss"], Decimal("-2500"))
        self.assertEqual(worst["cash_available_after_investment"], Decimal("40000"))
        self.assertEqual(worst["cash_runway_months"], Decimal("16"))
        self.assertFalse(worst["is_profitable"])

    def test_projection_never_records_actual_transactions(self):
        result = analyze_financial_plan(self.make_plan())

        self.assertTrue(result["is_projection"])
        self.assertFalse(result["actual_transactions_recorded"])
        self.assertTrue(all(
            item["is_projection"] for item in result["results"]
        ))

    def test_zero_revenue_has_no_break_even_or_payback(self):
        plan = FinancialPlan(
            "INR",
            Decimal("1000"),
            Decimal("5000"),
            (FinancialScenario(
                "zero",
                Decimal("0"),
                Decimal("100"),
                Decimal("0"),
            ),),
        )

        result = analyze_financial_plan(plan)["results"][0]

        self.assertIsNone(result["break_even_monthly_revenue"])
        self.assertIsNone(result["payback_months"])

    def test_negative_money_is_rejected(self):
        with self.assertRaises(ValueError):
            FinancialScenario(
                "invalid",
                Decimal("-1"),
                Decimal("100"),
                Decimal("0"),
            )

    def test_boolean_money_is_rejected(self):
        with self.assertRaises(ValueError):
            FinancialScenario("invalid", True, 100, 0)

    def test_duplicate_scenario_names_are_rejected(self):
        scenario = FinancialScenario("expected", 100, 20, 10)
        with self.assertRaises(ValueError):
            FinancialPlan("INR", 100, 500, (scenario, scenario))

    def test_wrong_plan_type_is_rejected(self):
        with self.assertRaises(TypeError):
            analyze_financial_plan({})


if __name__ == "__main__":
    unittest.main()
