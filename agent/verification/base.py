"""Verification interface uses the core tool observation contract.

The solver consumes this interface; tools and platform backends use the same
lightweight value type without depending on verification organization.
"""

from agent.tools.types import Status as Status, ToolResult as ToolResult
