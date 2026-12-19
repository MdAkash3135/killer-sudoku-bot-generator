"""killer_engine: killer sudoku generation and verification.

Plain Python, no Django. The rest of the system only needs:

    from killer_engine import generate, verify

    puzzle = generate("hard", seed=42)   # JSON-ready dict
    verify(puzzle)                       # True -> exactly one solution
"""

from .generator import LEVELS, generate, verify

__all__ = ["generate", "verify", "LEVELS"]
