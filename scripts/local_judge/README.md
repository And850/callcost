# Exploratory local DeepEval evaluation

The 30 December checkpoint covers 214 complete summaries, one partial and 85 pending. There are 852 saved checks out of 1,230. The initial benchmark keeps its human scores. This experiment cannot establish the reliability of the proposed Gemini judge.

DeepEval 4.3.7 uses Qwen3.5-9B 4-bit through MLX. The judge shares a model family with the local generators, so self-preference is possible. Strict G-Eval evaluates 1,080 human checklist items. Hallucination separately tests 150 answers with a human faithfulness label. Both use 1 for pass. Consistency with the source may miss unsupported additions. Only six distinct prompts are held out.

## Running with private inputs

These scripts consolidate the single-request resume version. Earlier batches used six and then three requests. The private run preserves the original manifests and code. Use a fresh ignored directory for this version. Never overwrite an existing protocol.

From the repository root, copy the Python files and versions.txt into a new directory directly under runs/. Use a Python 3.14 environment with versions.txt installed. The worker expects the existing .venv-convert Python environment with mlx-lm 0.32.0, converted weights and provenance. The two original runs, pointers, checkpoints and human labels are private prerequisites.

1. Run the copied prepare.py from the repository root. It checks hashes and builds the 120/180 split without human labels.
2. Change to the private directory and run watch.py with the evaluation environment. Use --check for a single memory and power reading. Keep Python assertions enabled.
3. The monitor waits for AC power, normal memory pressure and about 7 GiB of free plus file-backed memory for two minutes. This estimate includes reclaimable pages. It checks every three seconds during inference and unloads the worker on elevated pressure, battery power or more than 64 MiB of new swap-outs per interval. It waits ten minutes after a pause before rechecking. A partially generated response may need to run again.
4. After both prediction files are complete, report.py joins labels and writes private answers.csv, checks.csv and agreement.csv. The per-answer fraction covers human-type criteria only. Review held-out Cohen's kappa separately by metric and generator group. Undefined kappa or a value below 0.6 fails the corresponding reliability check.
