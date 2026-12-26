"""Generate auditable cost table grouped by day and agent role."""

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


def parse_timestamp(ts: str) -> str:
    """Extract date from ISO timestamp."""
    try:
        return ts.split("T")[0]
    except Exception:
        return "unknown"


def generate_cost_rollup(cost_file: Path, output_file: Path) -> dict[str, Any]:
    """
    Generate cost rollup from cost.json.
    
    Groups by:
    - Day (from timestamp)
    - Agent role
    
    Returns auditable table with:
    - Calls per agent
    - Input/output tokens per agent
    - USD cost per agent
    - Source artifact file
    """
    if not cost_file.exists():
        print(f"Cost file not found: {cost_file}")
        return {
            "total_cost_usd": 0.0,
            "total_calls": 0,
            "by_day": {},
            "by_agent": {},
            "source": str(cost_file),
            "note": "Cost file not found or not measured",
        }

    cost_data = json.loads(cost_file.read_text(encoding="utf-8"))

    if not cost_data:
        return {
            "total_cost_usd": 0.0,
            "total_calls": 0,
            "by_day": {},
            "by_agent": {},
            "source": str(cost_file),
            "note": "No cost entries recorded (stub mode or no model calls)",
        }

    total_cost = 0.0
    total_calls = len(cost_data)
    by_day: dict[str, dict] = {}
    by_agent: dict[str, dict] = {}

    for entry in cost_data:
        agent = entry.get("agent", "unknown")
        cost_usd = float(entry.get("usd", 0.0))
        timestamp = entry.get("at", "")
        day = parse_timestamp(timestamp)

        total_cost += cost_usd

        # Group by day
        if day not in by_day:
            by_day[day] = {
                "date": day,
                "total_cost_usd": 0.0,
                "calls": 0,
                "agents": {},
            }
        by_day[day]["total_cost_usd"] += cost_usd
        by_day[day]["calls"] += 1
        
        if agent not in by_day[day]["agents"]:
            by_day[day]["agents"][agent] = {
                "calls": 0,
                "cost_usd": 0.0,
            }
        by_day[day]["agents"][agent]["calls"] += 1
        by_day[day]["agents"][agent]["cost_usd"] += cost_usd

        # Group by agent
        if agent not in by_agent:
            by_agent[agent] = {
                "agent": agent,
                "total_cost_usd": 0.0,
                "calls": 0,
                "days": set(),
            }
        by_agent[agent]["total_cost_usd"] += cost_usd
        by_agent[agent]["calls"] += 1
        by_agent[agent]["days"].add(day)

    # Convert sets to lists for JSON serialization
    for agent_data in by_agent.values():
        agent_data["days"] = sorted(list(agent_data["days"]))

    rollup = {
        "total_cost_usd": round(total_cost, 8),
        "total_calls": total_calls,
        "by_day": {k: v for k, v in sorted(by_day.items())},
        "by_agent": {k: v for k, v in sorted(by_agent.items())},
        "source": str(cost_file),
        "generated_at": datetime.utcnow().isoformat() + "Z",
    }

    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text(json.dumps(rollup, indent=2) + "\n", encoding="utf-8")

    return rollup


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    
    # Generate rollup for runtime/cost.json
    cost_file = root / "runtime" / "cost.json"
    output_file = root / "artifacts" / "evals" / "cost_rollup.json"
    
    rollup = generate_cost_rollup(cost_file, output_file)
    
    print(f"Cost rollup generated: {output_file}")
    print(f"Total cost: ${rollup['total_cost_usd']:.8f}")
    print(f"Total calls: {rollup['total_calls']}")
    print(f"Agents: {', '.join(rollup['by_agent'].keys())}")
    
    sys.exit(0)
