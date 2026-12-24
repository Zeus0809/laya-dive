# Training Laya for spoken commands

Out of the box, Laya put 28 of 38 unseen commands in the right group. This fine-tunes it on made-up
examples. It is needed once, and again only when a command group is added to
`core/layadive/intents.py`. Nothing personal goes into the data.

    scripts/setup-mac.sh --training
    vendor/train-venv/bin/python training/make_data.py build/train.jsonl          # about 1,500 examples
    vendor/train-venv/bin/python training/finetune.py build/train.jsonl models/laya-base models/laya-dive-hf
    scripts/convert-model.sh                                # -> models/laya-dive-q8.gguf

`finetune.py` is paced for a laptop: it trains the top 8 of 28 layers, rests the GPU twice as long
as it works, and waits while the Mac is on battery or charging up to 60%. `--rest 0` runs flat out.

`evals/intents.tsv` holds the commands used for scoring. `make_data.py` leaves all of them out of
the training data. Compare models with `python3 evals/run_intents.py <a.gguf> <b.gguf>`.
