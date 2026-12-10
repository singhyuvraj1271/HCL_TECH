"""Multi-source conflict resolution following authority and timestamp rules."""

from datetime import datetime
from typing import Any, Dict, List, Tuple

from supplyguard.schemas import ConflictAlert


def _parse_timestamp(ts: str) -> datetime:
    """Parse ISO-8601 timestamp string safely."""
    try:
        return datetime.fromisoformat(ts)
    except (TypeError, ValueError):
        return datetime.min


def resolve_source_conflicts(
    sources: List[Dict[str, Any]],
    base_confidence: float,
    conflict_penalty: float = 0.15,
) -> Tuple[Dict[str, Any], List[ConflictAlert], float]:
    """
    Resolve multiple disruption sources deterministically:
    - Highest `authority` wins.
    - If `authority` ties, latest `published_at` timestamp wins.
    - If sources report conflicting `delay_days`, log a ConflictAlert and lower confidence.

    Returns: (winning_source, conflict_alerts, adjusted_confidence)
    """
    if not sources:
        return {}, [], base_confidence

    ranked = sorted(
        sources,
        key=lambda s: (int(s.get("authority", 0)), _parse_timestamp(s.get("published_at", ""))),
        reverse=True,
    )
    winner = ranked[0]
    alerts: List[ConflictAlert] = []
    adjusted_confidence = base_confidence

    distinct_delays = {s.get("delay_days") for s in sources if s.get("delay_days") is not None}
    if len(distinct_delays) > 1:
        # Determine whether authority or timestamp broke the tie
        top_auth = int(winner.get("authority", 0))
        second_auth = int(ranked[1].get("authority", 0)) if len(ranked) > 1 else -1
        if top_auth > second_auth:
            rule = (
                f"Selected higher-authority source '{winner.get('source_id')}' "
                f"(authority={top_auth}, type={winner.get('type')}) over lower-authority source."
            )
        else:
            rule = (
                f"Authority tied ({top_auth}); selected newer source '{winner.get('source_id')}' "
                f"(published_at={winner.get('published_at')})."
            )

        adjusted_confidence = round(max(0.0, min(1.0, base_confidence - conflict_penalty)), 2)
        alerts.append(
            ConflictAlert(
                field="delay_days",
                sources_compared=[
                    {
                        "source_id": s.get("source_id"),
                        "type": s.get("type"),
                        "authority": s.get("authority"),
                        "published_at": s.get("published_at"),
                        "delay_days": s.get("delay_days"),
                    }
                    for s in sources
                ],
                chosen_value=winner.get("delay_days"),
                resolution_rule=rule,
                confidence_penalty=conflict_penalty,
            )
        )

    return winner, alerts, adjusted_confidence
