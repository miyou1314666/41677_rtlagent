"""Developer Vivado CLI with explicit incident recording."""

from agent.vivado_agent import main
from scripts.incident_memory import remember_failure


if __name__ == "__main__":
    raise SystemExit(main(record_failure=remember_failure))
