"""The render agent: pulls leased tasks from a Recce server and runs stages."""

from ..stages import STAGES
from .runner import Agent

__all__ = ["STAGES", "Agent"]
