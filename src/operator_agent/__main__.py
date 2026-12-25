from pathlib import Path

from src.registry_validator import validate_registries

from .runtime import OperatorAgent


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    validate_registries(root)
    agent = OperatorAgent(root=root, data_dir=root / "runtime")
    for row in agent.run_cycle():
        print(row.get("person_id"), row.get("status"), row.get("step") or row.get("reason"))


if __name__ == "__main__":
    main()
