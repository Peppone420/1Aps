"""Unit economics gate for AI-assisted digital products and services.

All monetary inputs are EUR. Revenue is probability-adjusted and estimates are
hypotheses, never guarantees. This module does not spend money or call an LLM.
"""
from dataclasses import dataclass, asdict


@dataclass
class ProjectEconomics:
    price_eur: float
    expected_sales_30d: float
    probability_of_sale: float
    platform_fee_pct: float = 0.10
    payment_fee_eur_per_sale: float = 0.35
    other_variable_cost_eur_per_sale: float = 0.0
    fixed_cost_eur: float = 0.0
    human_build_minutes: float = 0.0
    human_ops_minutes_30d: float = 0.0
    human_support_minutes_per_sale: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    input_eur_per_million_tokens: float = 0.0
    output_eur_per_million_tokens: float = 0.0
    target_hourly_eur: float = 15.0


def evaluate_project(data):
    """Return conservative expected net, effective hourly return and go/no-go."""
    x = ProjectEconomics(**data) if isinstance(data, dict) else data
    if x.price_eur < 0 or x.expected_sales_30d < 0 or x.fixed_cost_eur < 0:
        raise ValueError("Prezzi, vendite e costi non possono essere negativi")
    if not 0 <= x.probability_of_sale <= 1:
        raise ValueError("probability_of_sale deve essere compresa tra 0 e 1")
    if not 0 <= x.platform_fee_pct < 1:
        raise ValueError("platform_fee_pct deve essere tra 0 e 1")
    numeric = asdict(x)
    for key, value in numeric.items():
        if isinstance(value, (int, float)) and value < 0:
            raise ValueError(f"{key} non può essere negativo")

    expected_sales = x.expected_sales_30d * x.probability_of_sale
    token_cost = (
        x.input_tokens * x.input_eur_per_million_tokens
        + x.output_tokens * x.output_eur_per_million_tokens
    ) / 1_000_000
    net_per_sale = (
        x.price_eur * (1 - x.platform_fee_pct)
        - x.payment_fee_eur_per_sale
        - x.other_variable_cost_eur_per_sale
    )
    expected_net = expected_sales * net_per_sale - x.fixed_cost_eur - token_cost
    total_minutes = (
        x.human_build_minutes + x.human_ops_minutes_30d
        + expected_sales * x.human_support_minutes_per_sale
    )
    hours = total_minutes / 60
    net_per_hour = expected_net / hours if hours > 0 else None
    break_even_sales = (
        (x.fixed_cost_eur + token_cost) / net_per_sale
        if net_per_sale > 0 else None
    )
    worthwhile = (
        expected_net > 0 and net_per_hour is not None
        and net_per_hour >= x.target_hourly_eur
    )
    if expected_sales <= 0:
        decision = "NEEDS_DEMAND_EVIDENCE"
    elif expected_net <= 0:
        decision = "REJECT_OR_REDESIGN"
    elif net_per_hour is None or net_per_hour < x.target_hourly_eur:
        decision = "REWORK_TIME_OR_PRICE"
    else:
        decision = "PILOT_WITH_APPROVAL"

    return {
        "expected_sales_30d": round(expected_sales, 3),
        "net_per_sale_eur": round(net_per_sale, 6),
        "token_cost_eur": round(token_cost, 6),
        "expected_net_30d_eur": round(expected_net, 6),
        "human_hours_30d": round(hours, 2),
        "net_eur_per_human_hour": round(net_per_hour, 4) if net_per_hour is not None else None,
        "break_even_sales": round(break_even_sales, 4) if break_even_sales is not None else None,
        "target_hourly_eur": x.target_hourly_eur,
        "worthwhile": worthwhile,
        "decision": decision,
        "assumption": "Stima probabilistica su 30 giorni; ricavi e probabilità non verificati. Non autorizza spese o pubblicazione.",
    }
