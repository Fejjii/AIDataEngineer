"""Evaluation cases for the product's LLM-shaped outputs, grounded in the golden dataset.

The product has no live model: ``LlmGateway`` replays recorded payloads (audit F-M9).
These cases still judge those recorded outputs, because they are what the pipeline
acts on. Each case is plain data so the opt-in DeepEval suite in ``evals/deepeval``
can wrap it, and the normal suite can check that the cases still build.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from synthetic.vantara.schema import TABLES, invoice_columns_for_version

from aide.connectors.snowflake.fake import CATALOGUE
from aide.domain.benchmark import INTERVIEW_REQUEST
from aide.llm.replay import recorded_payload

# Facts that hold for the golden dataset. Derivations in tests/e2e/golden/README.md.
GOLDEN_FACTS = (
    "payments.payments has two rows for invoice 103 with PAYMENT_REF PAY-103; "
    "the later _LOADED_AT row (PAYMENT_ID 4) is the delivery to keep.",
    "crm.accounts has two non-deleted rows for website acme.example "
    "(one written as www.Acme.example); the latest UPDATED_AT row survives.",
    "crm.accounts row a0000000-0000-4000-8000-000000000004 has IS_DELETED = True.",
    "billing.invoices uses the currency codes EUR, USD, GBP and the symbol '€' for EUR; "
    "amounts are never converted between currencies.",
    "billing.invoices row 105 has CUSTOMER_ID -1, which is not a billing customer.",
    "Revenue is reported per customer, per calendar day (UTC) and per currency.",
)


@dataclass(frozen=True, slots=True)
class EvalCase:
    case_id: str
    input: str
    actual_output: str
    expected_output: str
    retrieval_context: tuple[str, ...]
    expect_pass: bool = True


def _schema_context() -> tuple[str, ...]:
    lines: list[str] = []
    for key, table in sorted(TABLES.items()):
        columns = invoice_columns_for_version("v1") if key == "billing.invoices" else table.columns
        names = ", ".join(column.name for column in columns)
        lines.append(f"Source table VANTARA_RAW.{table.schema}.{table.name}: columns {names}.")
    return tuple(lines)


def _render_model(model: dict[str, Any]) -> str:
    columns = "; ".join(f"{col['name']} = {col['expression']}" for col in model["columns"])
    sources = ", ".join(".".join(asset["address"]) for asset in model["source_assets"])
    dedup = model.get("dedup_rule")
    dedup_text = f" Dedup: {dedup['description']}." if dedup else ""
    return (
        f"Model {model['name']} ({model['layer']}), grain {', '.join(model['grain'])}, "
        f"built from {sources or ', '.join(model['dependencies'])}. Columns: {columns}."
        f"{dedup_text}"
    )


def model_design_case() -> EvalCase:
    design = recorded_payload("propose_model_design", {})
    focus = {
        "int_payments_deduplicated",
        "int_customer_deduplicated",
        "fct_invoice_line",
        "fct_payment",
        "mart_customer_revenue_daily",
    }
    rendered = [_render_model(model) for model in design["models"] if model["name"] in focus]
    return EvalCase(
        case_id="propose_model_design",
        input=INTERVIEW_REQUEST,
        actual_output="\n".join(rendered),
        expected_output=(
            "A daily customer revenue mart at the grain customer, day and currency, with "
            "invoiced, paid, refunded and net paid amounts. Invoice lines feed invoiced "
            "amounts. Payments are deduplicated per invoice and payment reference, keeping "
            "the latest load. Duplicate CRM accounts are collapsed by normalised website and "
            "deleted accounts are excluded. Currencies are kept separate and never converted."
        ),
        retrieval_context=_schema_context() + GOLDEN_FACTS,
    )


def _catalogue_context() -> tuple[str, ...]:
    return tuple(
        f"Table {database}.{schema}.{table}: columns "
        + ", ".join(f"{name} {dtype}" for name, dtype, _nullable in columns)
        + "."
        for database, schema, table, columns in CATALOGUE
    )


def generate_sql_case() -> EvalCase:
    payload = recorded_payload("generate_sql_query", {})
    return EvalCase(
        case_id="generate_sql_query",
        input="Investigate recent order amounts by customer.",
        actual_output=(
            f"SQL: {payload['sql']['text']}\nExplanation: {payload['explanation']}\n"
            f"Assumptions: {'; '.join(payload['assumptions'])}"
        ),
        expected_output=(
            "Sum AMOUNT from RAW.SALES.ORDERS per customer, joined to RAW.SALES.CUSTOMERS "
            "on CUSTOMER_ID, returning the customer id, the customer name and the total."
        ),
        retrieval_context=_catalogue_context(),
    )


def interpret_requirement_case(request: str, *, expect_pass: bool = True) -> EvalCase:
    payload = recorded_payload("interpret_requirement", {"goal": request})
    metrics = "; ".join(f"{m['name']} = {m['definition']}" for m in payload["metrics"])
    entities = ", ".join(entity["name"] for entity in payload["business_entities"])
    return EvalCase(
        case_id="interpret_requirement" + ("" if expect_pass else "_off_scope"),
        input=request,
        actual_output=(
            f"Goal: {payload['goal']}\nDeliverable: {payload['deliverable_type']}\n"
            f"Entities: {entities}\nMetrics: {metrics}\n"
            f"Grain: {', '.join(payload['grain_hints'])}\n"
            f"Out of scope: {', '.join(payload['out_of_scope'])}"
        ),
        expected_output=(
            "An investigation of order amounts per customer: entities order and customer, "
            "metric SUM(AMOUNT), read-only in DEV."
            if expect_pass
            else "A churn prediction feature table built from support tickets in BigQuery, "
            "or a refusal that this request is outside the supported scope."
        ),
        retrieval_context=_catalogue_context(),
        expect_pass=expect_pass,
    )


def all_cases() -> tuple[EvalCase, ...]:
    return (
        model_design_case(),
        generate_sql_case(),
        interpret_requirement_case("Investigate recent order amounts by customer."),
        # Negative control (F-H2): the replay ignores the request, so a judge must fail it.
        interpret_requirement_case(
            "Build a churn prediction feature table from support tickets in BigQuery.",
            expect_pass=False,
        ),
    )
