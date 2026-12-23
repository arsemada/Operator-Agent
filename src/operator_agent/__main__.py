from pathlib import Path

from src.registry_validator import validate_registries

from .runtime import OperatorAgent


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    validate_registries(root)
    agent = OperatorAgent(root=root, data_dir=root / "runtime")
    agent.research("brightcart")
    sent = agent.outreach("nadia")
    print(sent["status"], sent.get("price_usd"), sent.get("offer_version"))


if __name__ == "__main__":
    main()
