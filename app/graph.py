from typing import TypedDict
from langgraph.graph import END, START, StateGraph
import pandas as pd
from app.analytics import compare_two_groups, detect_anomalies, period_comparison, segment_contribution
from app.llm import generate_summary


class State(TypedDict, total=False):
    question: str
    profile: dict
    df: pd.DataFrame
    evidence: dict
    critic_ok: bool
    report: dict


def analyze_node(state: State) -> State:
    df = state["df"]
    profile = state["profile"]
    dates = profile.get("candidate_date_columns") or []
    metrics = profile.get("candidate_metrics") or []
    dims = profile.get("candidate_dimensions") or []

    evidence = {"period_comparison": {}, "segments": [], "anomalies": {}, "group_test": {}}
    if dates and metrics:
        evidence["period_comparison"] = period_comparison(df, dates[0], metrics[0])
        if dims:
            evidence["segments"] = segment_contribution(df, dates[0], metrics[0], dims[0])
    if metrics:
        evidence["anomalies"] = detect_anomalies(df, metrics[0])
        if dims:
            evidence["group_test"] = compare_two_groups(df, dims[0], metrics[0])
    return {"evidence": evidence}


def critic_node(state: State) -> State:
    ev = state.get("evidence", {})
    comp = ev.get("period_comparison", {})
    has_signal = comp.get("pct_change") is not None or bool(ev.get("segments"))
    return {"critic_ok": has_signal}


def synthesize_node(state: State) -> State:
    ev = state.get("evidence", {})
    summary = generate_summary(state["question"], ev)
    report = {
        "question": state["question"],
        "critic_ok": state.get("critic_ok", False),
        "summary": summary,
        "evidence": ev,
    }
    return {"report": report}


def build_graph():
    g = StateGraph(State)
    g.add_node("analyze", analyze_node)
    g.add_node("critic", critic_node)
    g.add_node("synthesize", synthesize_node)
    g.add_edge(START, "analyze")
    g.add_edge("analyze", "critic")
    g.add_edge("critic", "synthesize")
    g.add_edge("synthesize", END)
    return g.compile()


workflow = build_graph()


def run_investigation(question: str, profile: dict, df: pd.DataFrame) -> tuple[dict, dict]:
    result = workflow.invoke({"question": question, "profile": profile, "df": df})
    return result["evidence"], result["report"]