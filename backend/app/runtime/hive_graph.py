"""LangGraph drivers for the new bounded HIVE topologies.

The classic coordinator / parallel / review-debate flows keep their explicit
imperative loop.  Tournament, consensus and market are compiled as a small
LangGraph state graph so the shape of the optimisation loop is inspectable and
bounded by ``collaboration.max_rounds``.
"""
from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.core.utils import snippet

ADVANCED_HIVE_TOPOLOGIES = ("tournament", "consensus", "market")

_SCORE_TERMS = (
    "evidence", "risk", "recommend", "assumption", "trade-off", "tradeoff",
    "next step", "next action", "finding", "decision",
)


class HiveTopologyControl(TypedDict, total=False):
    round: int
    done: bool


def _score(task: dict[str, Any], required_sections: list[str]) -> float:
    """A deterministic quality/value proxy used for brackets and bids.

    Real reviewers still write the synthesis; this score only decides who
    advances within the configured model-call budget. It rewards coverage of
    the output contract and decision-relevant language instead of raw length.
    """
    text = str(task.get("result") or "")
    if not text:
        return 0.0
    lowered = text.lower()
    score = min(len(text) / 1500.0, 2.0)
    score += sum(0.75 for section in required_sections if section.lower() in lowered)
    score += min(sum(1 for term in _SCORE_TERMS if term in lowered) * 0.25, 2.5)
    return round(score, 3)


def _rank(tasks: list[dict[str, Any]], required_sections: list[str]) -> list[tuple[float, dict[str, Any]]]:
    return sorted(
        ((_score(task, required_sections), task) for task in tasks if task.get("result")),
        key=lambda item: (-item[0], str(item[1].get("id") or "")),
    )


def build_hive_topology_graph(
    engine: Any, run: Any, state: dict[str, Any], snapshot: dict[str, Any],
    reviewer_slug: str | None, reviewer_agent: dict[str, Any],
    member_briefs: list[dict[str, Any]],
):
    """Compile the topology loop into a StateGraph.

    Nodes share ``hive_state`` (task board, messages, artifacts) through the
    closure; the graph state itself only carries the bounded control-flow
    values (round/done) so no in-process objects need serialising.
    """
    topology = str(state.get("topology") or "tournament")
    tasks: list[dict[str, Any]] = state["tasks"]
    required_sections = list(state.get("required_sections") or [])
    max_rounds = max(1, int(state.get("max_rounds") or 1))

    def touch_phase(phase: str) -> None:
        state["phase"] = phase
        state["topology_state"]["phase"] = phase
        engine._touch(run, state)

    async def propose(control: HiveTopologyControl) -> HiveTopologyControl:
        round_no = max(1, int(control.get("round") or 1))
        state["round_index"] = round_no
        pending = [task for task in tasks if task.get("status") == "pending"]
        if pending:
            touch_phase(topology)
            engine._emit_hive(
                run, "hive.phase.started",
                f"{topology.title()} round {round_no}: running {len(pending)} candidate(s)",
                {"phase": topology, "round_index": round_no, "pending": len(pending), "topology": topology},
            )
            await engine._run_task_batch(run, state, snapshot, pending)
            engine._touch(run, state)
        return {"round": round_no, "done": False}

    async def evaluate(control: HiveTopologyControl) -> HiveTopologyControl:
        round_no = max(1, int(control.get("round") or 1))
        state["round_index"] = round_no
        state["rounds_completed"] = max(int(state.get("rounds_completed") or 0), round_no)
        completed = [task for task in tasks if task.get("result") and task.get("status") in ("review", "done")]
        ranked = _rank(completed, required_sections)
        seen = state["topology_state"].setdefault("seen", {})
        state["topology_state"]["engine"] = "langgraph"
        state["topology_state"]["rounds"].append({
            "round": round_no,
            "scores": [{"task_id": task.get("id"), "assignee": task.get("assignee"), "score": score}
                       for score, task in ranked],
        })
        for score, task in ranked:
            seen[str(task.get("id"))] = score
        state["topology_state"]["scores"] = seen
        if not ranked:
            state["limitations"].append(
                f"{topology.title()} round {round_no} had no usable candidate result; stopping the optimisation loop."
            )
            touch_phase(topology)
            return {"done": True}

        if topology == "consensus":
            voted = False
            verdict = "not_reviewed"
            if state.get("review_required") and reviewer_slug:
                can_review, reason = engine._can_call(run, state, reserve=1)
                to_review = [task for task in tasks if task.get("status") == "review" and task.get("result")]
                if not can_review:
                    state["limitations"].append(
                        f"Consensus review in round {round_no} was skipped: {reason}."
                    )
                elif to_review:
                    verdict, review_text, issues = await engine._review_round(
                        run, state, snapshot, reviewer_slug, reviewer_agent, to_review, member_briefs,
                    )
                    voted = True
                    state["topology_state"]["last_vote"] = {
                        "round": round_no, "verdict": verdict, "reviewer": reviewer_slug,
                        "issues": issues[:12],
                    }
                    if verdict == "needs_revision" and round_no < max_rounds:
                        for task in to_review:
                            task["status"] = "pending"
                            task["round"] = round_no + 1
                            task["review_verdict"] = "needs_revision"
                            task["updated_at"] = engine._now()
                            task["description"] = (
                                str(task.get("description") or "")
                                + "\n\n## Consensus replan\n"
                                + f"Round {round_no} review requested revision. Address these issues and return "
                                  "a complete revised contribution:\n"
                                + ("\n".join(f"- {issue}" for issue in issues[:12]) or "- strengthen the weakest claim")
                            )[:12000]
                            engine._add_message(
                                run, state,
                                sender=reviewer_slug, sender_name=reviewer_agent.get("name", "Reviewer"),
                                sender_type="agent", recipient=task["assignee"],
                                recipient_name=task.get("assignee_name"), mtype="revision",
                                task_id=task.get("id"), round_index=round_no + 1,
                                content=f"**Consensus replan — round {round_no + 1}.**\n\n{snippet(review_text, 1400)}",
                            )
                        state["topology_state"]["replans"] = int(state["topology_state"].get("replans") or 0) + 1
                        engine._refresh_assignments(state)
                        touch_phase("revision")
                        engine._emit_hive(
                            run, "hive.replan", f"Consensus requested revisions; replanning round {round_no + 1}",
                            {"round": round_no + 1, "topology": topology,
                             "tasks": [task.get("id") for task in to_review]},
                        )
                        return {"round": round_no + 1, "done": False}
                    if verdict == "needs_revision":
                        state["limitations"].append(
                            f"Consensus still requested changes after the maximum {max_rounds} round(s); "
                            "the remaining tasks are marked blocked."
                        )
                        for task in to_review:
                            task["status"] = "blocked"
                            task["review_verdict"] = "needs_revision"
                            task["block_reason"] = "Consensus did not converge; round limit reached."
                            task["updated_at"] = engine._now()
                        engine._refresh_assignments(state)
                        state["topology_state"]["outcome"] = "diverged"
                        touch_phase(topology)
                        return {"done": True}
            for task in completed:
                if task.get("status") == "review":
                    task["status"] = "done"
                    task["review_verdict"] = verdict if voted else "not_required"
                    task["updated_at"] = engine._now()
            state["topology_state"]["outcome"] = "consensus" if voted else "completed"
            engine._refresh_assignments(state)
            touch_phase(topology)
            return {"done": True}

        # Tournament and market both narrow the field, bounded by max_rounds.
        if round_no < max_rounds and len(ranked) >= 2:
            # Keep at least half (and at least two) finalists. A market funds
            # fewer bidders than the full roster; a tournament keeps the top
            # half until a final round.
            if topology == "market":
                keep = max(1, len(ranked) // 2)
            else:
                keep = max(2, (len(ranked) + 1) // 2)
            keep = min(len(ranked), keep)
            finalists = [task for _score_value, task in ranked[:keep]]
            bids: list[dict[str, Any]] = []
            for score, task in ranked:
                funded = task in finalists
                if topology == "market":
                    bids.append({
                        "task_id": task.get("id"), "assignee": task.get("assignee"),
                        "score": score, "funded": funded,
                        "decision": "funded" if funded else "outbid",
                    })
                if funded:
                    task["status"] = "pending"
                    task["round"] = round_no + 1
                    task["review_verdict"] = "funded" if topology == "market" else "finalist"
                    task["description"] = (
                        str(task.get("description") or "")
                        + f"\n\n## {topology.title()} final — round {round_no + 1}\n"
                        + "Your contribution advanced. Use the reviewers' ranking signal to sharpen the "
                          "evidence, trade-offs and the recommended next step in a complete revision."
                    )[:12000]
                else:
                    task["status"] = "done"
                    task["review_verdict"] = "outbid" if topology == "market" else "eliminated"
                    task["updated_at"] = engine._now()
            if topology == "market":
                state["topology_state"]["bids"] = bids
            state["topology_state"]["bracket"].append({
                "round": round_no,
                "advanced": [task.get("id") for task in finalists],
                "scores": [{"task_id": task.get("id"), "score": score} for score, task in ranked],
            })
            state["topology_state"]["replans"] = int(state["topology_state"].get("replans") or 0) + 1
            engine._refresh_assignments(state)
            touch_phase("revision")
            engine._emit_hive(
                run, "hive.replan", f"{topology.title()} advanced {len(finalists)} candidate(s) to round {round_no + 1}",
                {"round": round_no + 1, "topology": topology,
                 "advanced": [task.get("id") for task in finalists]},
            )
            return {"round": round_no + 1, "done": False}

        winner = ranked[0][1]
        state["topology_state"]["winner"] = winner.get("id")
        state["topology_state"]["winner_assignee"] = winner.get("assignee")
        if topology == "market":
            state["topology_state"]["bids"] = [
                {"task_id": task.get("id"), "assignee": task.get("assignee"), "score": score,
                 "funded": task is winner, "decision": "awarded" if task is winner else "outbid"}
                for score, task in ranked
            ]
        for _score_value, task in ranked:
            if task.get("status") == "review" or task.get("status") == "pending":
                task["status"] = "done"
            if task.get("status") == "done":
                task["review_verdict"] = (
                    "winner" if task is winner else task.get("review_verdict") or "runner_up"
                )
                task["updated_at"] = engine._now()
        state["topology_state"]["outcome"] = "selected"
        engine._refresh_assignments(state)
        touch_phase(topology)
        return {"done": True}

    graph = StateGraph(HiveTopologyControl)
    graph.add_node("propose", propose)
    graph.add_node("evaluate", evaluate)
    graph.add_edge(START, "propose")
    graph.add_edge("propose", "evaluate")
    graph.add_conditional_edges(
        "evaluate",
        lambda control: END if control.get("done") else "propose",
        {"propose": "propose", END: END},
    )
    return graph.compile()


async def run_hive_topology_graph(
    engine: Any, run: Any, state: dict[str, Any], snapshot: dict[str, Any],
    reviewer_slug: str | None, reviewer_agent: dict[str, Any],
    member_briefs: list[dict[str, Any]],
) -> dict[str, Any]:
    state.setdefault("topology_state", {
        "topology": state.get("topology"), "rounds": [], "bracket": [],
        "replans": 0, "scores": {},
    })
    app = build_hive_topology_graph(engine, run, state, snapshot, reviewer_slug, reviewer_agent, member_briefs)
    result = await app.ainvoke({"round": 1, "done": False})
    state["topology_state"]["graph_compiled"] = True
    state["topology_state"]["rounds_run"] = int(result.get("round") or 1)
    engine._touch(run, state)
    return state
