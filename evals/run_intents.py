"""Scores Laya on commands it was never trained on, asked exactly as the app asks.

    python3 evals/run_intents.py                                   # the model the app would use
    python3 evals/run_intents.py models/Laya-Q8_0.gguf models/laya-dive-q8.gguf
"""

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "core"))
from layadive.engines import Engines  # noqa: E402
from layadive.intents import intent_request  # noqa: E402

rows = [x.split("\t") for x in (ROOT / "evals/intents.tsv").read_text().splitlines() if x]
for model in sys.argv[1:] or [None]:
    engines = Engines(ROOT / "vendor/llama", ROOT / "models", {})
    if model:
        engines.laya_model = Path(model).resolve()
    try:
        engines._warm_laya()
        right, wrong, times = {"dev": 0, "test": 0}, [], []
        for split, text, want in rows:
            start = time.perf_counter()
            got, p = next(iter(engines.decide(intent_request(text))["intent"].items()))
            times.append((time.perf_counter() - start) * 1000)
            right[split] += got == want
            if got != want:
                wrong.append(f"  {split:4} {text!r}: {want}, got {got} ({p:.2f})")
        of = {s: sum(r[0] == s for r in rows) for s in right}
        print(f"{engines.laya_model.name}: dev {right['dev']}/{of['dev']}, test {right['test']}/{of['test']}, median {sorted(times)[len(times) // 2]:.0f} ms")
        print("\n".join(wrong), flush=True)
    finally:
        engines.stop()
