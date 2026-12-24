"""Fine-tunes Laya on build/train.jsonl with the official trainer, without cooking the laptop.

    python training/finetune.py build/train.jsonl models/laya-base models/laya-dive-hf

Only the top encoder layers and the decision head are trained, the GPU rests twice as long as it
works (--rest 2.0, so about a third of full load), and it waits while the Mac is on battery or charging up to 60%
(--battery skips that).
"""

import argparse
import re
import subprocess
import sys
import time

import laya.train as trainer
import torch

p = argparse.ArgumentParser()
p.add_argument("data")
p.add_argument("base")
p.add_argument("out")
p.add_argument("--epochs", type=int, default=2)
p.add_argument("--layers", type=int, default=8, help="encoder layers to train, counted from the top")
p.add_argument("--rest", type=float, default=2.0, help="idle time per unit of work; 0 is full speed")
p.add_argument("--charge", type=int, default=60, help="battery percentage to reach first")
p.add_argument("--battery", action="store_true", help="also run on battery")
a = p.parse_args()


def not_yet():
    """Why training should wait, or None. Charging already warms the battery, so it charges first."""
    if a.battery or sys.platform != "darwin":
        return None
    out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout
    if "Battery Power" in out:
        return "on battery"
    level = re.search(r"(\d+)%", out)
    return f"battery at {level.group(1)}%, waiting for {a.charge}%" if level and int(level.group(1)) < a.charge else None


def wait_for_power():
    told = False
    while reason := not_yet():
        if not told:
            print(f"Waiting: {reason}", flush=True)
            told = True
        time.sleep(20)
    if told:
        print("Carrying on", flush=True)


load, forward = trainer.load_checkpoint, trainer._forward
state = {"steps": 0, "last": None, "start": None}


def load_partly_frozen(path):
    model, tok, cfg = load(path)
    for q in model.encoder.parameters():
        q.requires_grad_(False)
    for layer in list(model.encoder.layers)[-a.layers :]:
        for q in layer.parameters():
            q.requires_grad_(True)
    for q in model.encoder.final_norm.parameters():
        q.requires_grad_(True)
    n = sum(q.numel() for q in model.parameters() if q.requires_grad)
    print(f"training {n / 1e6:.0f}M of {sum(q.numel() for q in model.parameters()) / 1e6:.0f}M weights", flush=True)
    return model, tok, cfg


def paced_forward(*args, **kw):
    now = time.monotonic()
    if state["last"] and a.rest:
        time.sleep(min(5.0, (now - state["last"]) * a.rest))
    if state["steps"] % 20 == 0:
        wait_for_power()
    state["steps"] += 1
    state["last"] = time.monotonic()
    return forward(*args, **kw)


trainer.load_checkpoint, trainer._forward = load_partly_frozen, paced_forward
wait_for_power()
start = time.time()
torch.mps.set_per_process_memory_fraction(0.6) if torch.backends.mps.is_available() else None
trainer.finetune(
    a.data, a.base, a.out,
    trainer.TrainConfig(epochs=a.epochs, micro_batch=4, grad_accum=4, loss="soft-ce", shuffle_options=("choice",),
                        encoder_lr=5e-5, head_lr=2e-4, label_smoothing=0.02, calib_frac=0.08, log_every=25),
)  # fmt: skip
print(f"done in {time.time() - start:.0f} s")
