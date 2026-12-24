"""Entry point inside the app bundle: only the sealed copies of the code are importable."""

import sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parent / "site")]
import runpy  # noqa: E402

runpy.run_module("layadive", run_name="__main__", alter_sys=False)
