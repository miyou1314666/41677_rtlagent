"""Full-flow verification without developer incident bookkeeping."""

from agent.tools.vivado import flow


def check_design(**kwargs):
    return flow.run_flow(**kwargs)
