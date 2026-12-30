import csv
import json
import hashlib
from pathlib import Path
from collections import defaultdict, Counter
from statistics import mean


def read(p):
    return json.loads(Path(p).read_bytes())


data = {p: read(p + ".json") for p in ("development", "held-out")}
assert [len(x) for x in data.values()] == [450, 780]
records = read("split.json")["records"]
cases = read("cases.json")
groups = defaultdict(list)
labels = {}
answers = defaultdict(dict)
rows = []
for part, predictions in data.items():
    for prediction in predictions:
        uid = prediction["uid"]
        k = prediction["criterion"]
        meta = records[uid]
        assert meta["split"] == part
        checkpoint = Path("../..") / meta["checkpoint"]
        assert (
            hashlib.sha256(checkpoint.read_bytes()).hexdigest()
            == meta["checkpoint_sha256"]
        )
        config = read(checkpoint)["configuration_id"]
        path = checkpoint.parent.parent / "human_scores.json"
        if path not in labels:
            labels[path] = read(path)["calls"]
        hall = k == "Hallucination"
        human = labels[path][uid]["checks"]["faithful" if hall else k]
        assert type(human) == bool
        judge = int(prediction["score"])
        assert judge in (0, 1) and k not in answers[uid]
        answers[uid][k] = judge
        metric = "Hallucination" if hall else "G-Eval"
        pid = meta["prompt_id"]
        rows.append(
            [part, pid, config, uid, metric, k, judge, int(human), prediction["reason"]]
        )
        for group in [
            "all",
            "cloud" if config == "cloud" else "local",
            pid,
            config if config != "cloud" else "cloud-model",
        ] + ([] if hall else ["criterion-" + k]):
            groups[part, metric, group].append((int(human), judge))
assert len(answers) == 300
summary = []
for uid, scores in answers.items():
    keys = cases[uid]["criteria"]
    assert set(scores) == set(keys) | (
        {"Hallucination"} if "faithful" in keys else set()
    )
    summary.append(
        [
            uid,
            records[uid]["split"],
            records[uid]["prompt_id"],
            len(keys),
            mean(scores[k] for k in keys),
            scores.get("Hallucination", ""),
        ]
    )


def write(path, header, rows):
    with open(path, "w") as f:
        writer = csv.writer(f)
        writer.writerow(header.split())
        writer.writerows(rows)


write(
    "answers.csv",
    "call_id split prompt checks geval_pass_fraction hallucination_pass",
    summary,
)
write(
    "checks.csv",
    "split prompt config call_id metric criterion predicted human reason",
    rows,
)
stats = []
for key, pairs in sorted(groups.items()):
    n = len(pairs)
    counts = Counter(pairs)
    tn, fp, fn, tp = [counts[p] for p in [(0, 0), (0, 1), (1, 0), (1, 1)]]
    chance = (tp + fn) * (tp + fp) + (tn + fp) * (tn + fn)
    kappa = (n * (tp + tn) - chance) / (n * n - chance) if chance != n * n else None
    row = [
        *key,
        n,
        0,
        tn,
        fp,
        fn,
        tp,
        (tp + fp) / n,
        (tp + fn) / n,
        (tp + tn) / n,
        kappa if kappa is not None else "undefined",
        kappa is not None and kappa >= 0.6,
    ]
    stats.append(row)
    if key[2] in ("all", "local", "cloud"):
        print(row)
write(
    "agreement.csv",
    "split metric group n unavailable TN FP FN TP judge_pass human_pass agreement kappa meets_0.6",
    stats,
)
