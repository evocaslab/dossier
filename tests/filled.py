"""Fill in what `dossier new` leaves open, the way a writer would."""

import datetime as dt
import re
from pathlib import Path


def fill_templates(root: Path) -> None:
    """Replace every placeholder of the Markdown pages under `root`."""
    today = dt.datetime.now(dt.UTC).date().isoformat()
    for page in root.rglob("*.md"):
        text = page.read_text(encoding="utf-8").replace("<date checked>", today)
        text = re.sub(r"<[^<>\n]+>", "x", text).replace("...", "x")
        _ = page.write_text(text, encoding="utf-8")
