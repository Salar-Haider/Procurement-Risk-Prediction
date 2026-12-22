"""Grounded executive reports: LLM may choose ordering/style, never author facts."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from src.enterprise.schemas import AssessmentResult

Style = Literal["executive","concise","technical"]


class ReportPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    style: Style
    factors: list[str] = Field(max_length=10)
    actions: list[str] = Field(max_length=20)


SYSTEM = """Choose an appropriate presentation style and order the exact factor and action IDs.
Return only the JSON plan, with all IDs exactly once and no invented IDs or prose.
The application renders all facts and approved actions directly from the stored ML result."""


def report(result, llm=None, style="executive"):
    r = AssessmentResult.model_validate(result).model_dump()
    explanation = r["probability_explanation"] or {}
    contributions = explanation.get("contributions", {})
    actions = r["recommendations"]
    # Older test doubles/records may have no IDs: never fabricate a factual action,
    # assign internal positional IDs only for deterministic ordering.
    by_id = {str(i):a for i,a in enumerate(actions)}
    factor_order=sorted(contributions,key=lambda k:(-abs(contributions[k]),k))
    action_order=sorted(by_id,key=lambda k:by_id[k].get("priority")!="first")
    source="template"; language_status="disabled"
    if llm:
        reply=llm.ask(ReportPlan,SYSTEM,{"requested_style":style,
                "status":r["status"],"factors":[{"id":k,"direction":"positive" if v>0 else "nonpositive"} for k,v in contributions.items()],
                "actions":[{"id":k,"priority":a.get("priority","standard")} for k,a in by_id.items()]})
        language_status=reply.status
        if reply.status=="ok":
            p=reply.data
            if (p.style==style and len(p.factors)==len(factor_order) and set(p.factors)==set(factor_order)
                    and len(p.actions)==len(action_order) and set(p.actions)==set(action_order)):
                factor_order=p.factors
                action_order=sorted(p.actions,key=lambda k:by_id[k].get("priority")!="first")
                source="ollama_plan"
            else:
                language_status="rejected_plan"
    p=r["conditional_after30_probability"]; duration=r["conditional_receipt_duration"]
    if p is None:
        headline="Insufficient evidence for a conditional receipt estimate"
        summary="No predictive probability or duration is available. Review the evidence requirements before using this assessment."
    else:
        headline="Experimental procurement receipt analysis"
        core=f"Estimated probability of a first recorded ERP goods receipt after 30 days: {100*p:.2f}%."
        days=f"Conditional receipt-duration estimate: {duration['days']:.2f} days."
        summary={"executive":f"{core} {days} Review the approved actions and the limitations before making procurement decisions.",
                 "concise":f"{core} {days}",
                 "technical":f"{core} {days} These are conditional research outputs, not contractual or physical-delivery forecasts."}[style]
    factors=[{"id":k,"contribution_probability":contributions[k],
              "contribution_percentage_points":100*contributions[k],
              "statement":f"{k.replace('_',' ').capitalize()}: {100*contributions[k]:+.2f} percentage points versus the training reference (association, not causation)."} for k in factor_order]
    ordered=[by_id[k] for k in action_order]
    # Include every limitation and unavailable dimension, even in concise mode.
    sections=[headline,summary,"Condition: "+r["conditional_definition"],
              "Key factors",*(f["statement"] for f in factors),
              "Approved review actions",*(a["action"]+" "+a.get("rationale","") for a in ordered),
              "Unavailable risk dimensions",*(k+": "+v for k,v in r["unavailable"].items()),
              "Limitations",*r["limitations"]]
    return {"headline":headline,"executive_summary":summary,"condition":r["conditional_definition"],
            "status":r["status"],"numbers":{"conditional_after30_probability":p,
                "conditional_receipt_duration":duration,
                "reference_probability":explanation.get("reference_probability")},
            "key_factors":factors,"actions":ordered,"support":r["support"],"unavailable":r["unavailable"],
            "limitations":r["limitations"],"model_version":r["model_version"],"rule_version":r["rule_version"],
            "style":style,"report_source":source,"language_status":language_status,"report_text":"\n".join(sections)}
