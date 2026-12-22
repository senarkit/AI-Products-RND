"""Allow running the package via `python3 -m ai_scoring_evals`."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
