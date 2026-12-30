from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


def _money(value, field):
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a non-negative number")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"{field} must be a valid number") from None
    if not result.is_finite() or result < 0:
        raise ValueError(f"{field} must be a non-negative finite number")
    return result


@dataclass(frozen=True, slots=True)
class FinancialScenario:
    name: str
    monthly_revenue: Decimal
    monthly_fixed_costs: Decimal
    monthly_variable_costs: Decimal
    one_time_costs: Decimal = Decimal("0")

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Scenario name must not be empty")
        for field in (
            "monthly_revenue",
            "monthly_fixed_costs",
            "monthly_variable_costs",
            "one_time_costs",
        ):
            object.__setattr__(
                self, field, _money(getattr(self, field), field)
            )


@dataclass(frozen=True, slots=True)
class FinancialPlan:
    currency: str
    initial_investment: Decimal
    starting_cash: Decimal
    scenarios: tuple[FinancialScenario, ...]

    def __post_init__(self):
        if not isinstance(self.currency, str) or not self.currency.strip():
            raise ValueError("Currency must not be empty")
        for field in ("initial_investment", "starting_cash"):
            object.__setattr__(
                self, field, _money(getattr(self, field), field)
            )
        if not isinstance(self.scenarios, tuple) or not self.scenarios:
            raise ValueError("At least one scenario is required")
        if any(not isinstance(s, FinancialScenario) for s in self.scenarios):
            raise TypeError("Every scenario must be a FinancialScenario")
        names = [s.name.strip().lower() for s in self.scenarios]
        if len(names) != len(set(names)):
            raise ValueError("Scenario names must be unique")


def analyze_financial_plan(plan: FinancialPlan) -> dict:
    """Calculate projections only; this does not record actual transactions."""
    if not isinstance(plan, FinancialPlan):
        raise TypeError("plan must be a FinancialPlan")

    results = []
    available_cash = plan.starting_cash - plan.initial_investment

    for scenario in plan.scenarios:
        operating_costs = (
            scenario.monthly_fixed_costs
            + scenario.monthly_variable_costs
        )
        monthly_profit = scenario.monthly_revenue - operating_costs
        first_month_cash_flow = monthly_profit - scenario.one_time_costs

        contribution_ratio = (
            (scenario.monthly_revenue - scenario.monthly_variable_costs)
            / scenario.monthly_revenue
            if scenario.monthly_revenue > 0
            else None
        )

        break_even_revenue = (
            scenario.monthly_fixed_costs / contribution_ratio
            if contribution_ratio is not None and contribution_ratio > 0
            else None
        )

        roi_percent = (
            monthly_profit / plan.initial_investment * Decimal("100")
            if plan.initial_investment > 0
            else None
        )

        payback_months = (
            plan.initial_investment / monthly_profit
            if monthly_profit > 0
            else None
        )

        cash_runway_months = (
            available_cash / abs(monthly_profit)
            if monthly_profit < 0 and available_cash > 0
            else None
        )

        results.append({
            "scenario": scenario.name,
            "currency": plan.currency,
            "monthly_revenue": scenario.monthly_revenue,
            "monthly_operating_costs": operating_costs,
            "monthly_profit_or_loss": monthly_profit,
            "first_month_cash_flow": first_month_cash_flow,
            "break_even_monthly_revenue": break_even_revenue,
            "monthly_roi_percent": roi_percent,
            "payback_months": payback_months,
            "cash_available_after_investment": available_cash,
            "cash_runway_months": cash_runway_months,
            "is_profitable": monthly_profit > 0,
            "is_projection": True,
        })

    return {
        "currency": plan.currency,
        "initial_investment": plan.initial_investment,
        "starting_cash": plan.starting_cash,
        "results": tuple(results),
        "is_projection": True,
        "actual_transactions_recorded": False,
    }
