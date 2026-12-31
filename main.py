"""GestureOS entry point."""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    # Make sure project root is importable when launched from elsewhere.
    project_root = Path(__file__).resolve().parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

    from ui.dashboard import run_app

    config_path = project_root / "config" / "gestures.json"
    return run_app(config_path)


if __name__ == "__main__":
    raise SystemExit(main())
