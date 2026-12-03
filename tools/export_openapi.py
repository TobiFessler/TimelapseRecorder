"""Write the web API's OpenAPI schema to web/openapi.json.

Usage: poetry run python tools/export_openapi.py (or ./tool.sh openapi)

The frontend's TypeScript types are generated from this file, so it is
committed; the same code always gives the same bytes.
"""

import json
import sys
from pathlib import Path

from zeitmaschine.config import Config
from zeitmaschine.web.app import create_app
from zeitmaschine.web.system import LinuxSystem

OUTPUT = Path(__file__).resolve().parents[1] / "web" / "openapi.json"


def main() -> int:
    """Export the schema; the app is built but never started."""
    app = create_app(Config(Path("unused")), LinuxSystem())
    text = json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
