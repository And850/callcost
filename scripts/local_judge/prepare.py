"""Run from repository root. Read only saved generator checkpoints and prompt definitions."""

import hashlib
import json
from collections import Counter
from pathlib import Path

import yaml


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save(name, value):
    data = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    file = Path(__file__).with_name(name)
    if file.exists() and file.read_bytes() != data:
        raise ValueError(f"Existing manifest changed: {name}")
    file.write_bytes(data)
    return digest(data)


source = Path("prompts/summarisation.yaml").read_bytes()
prompts = {p["id"]: p for p in yaml.safe_load(source)["prompts"]}
ranked = sorted(prompts, key=lambda pid: digest(f"20261017:{pid}".encode()))
assert ranked == [f"summary-{n:02}" for n in (3, 4, 6, 2, 9, 7, 10, 8, 5, 1)]
cases = {}
index = {}
counts = Counter()
coverage = Counter()
for kind in ("local", "cloud"):
    run = Path("runs") / Path(f"runs/LATEST-{kind}").read_text().strip()
    for path in sorted((run / "checkpoints").glob("*.json")):
        data = path.read_bytes()
        row = json.loads(data)
        if row["phase"] != "measured" or row["task_type"] != "summarisation":
            continue
        pid, uid = row["prompt_id"], row["call_id"]
        prompt = prompts[pid]
        part = "development" if pid in ranked[:4] else "held-out"
        answer = row["answer"]
        assert uid not in cases and row["status"] == "completed" and answer.strip()
        assert digest(answer.encode()) == row["answer_sha256"]
        checks = {
            i["id"]: i["description"]
            for i in prompt["scoring"]["items"]
            if i.get("human")
        }
        cases[uid] = dict(
            instruction=prompt["prompt"],
            source=prompt["input"],
            answer=answer,
            criteria=checks,
        )
        index[uid] = dict(
            prompt_id=pid,
            split=part,
            checkpoint=str(path),
            checkpoint_sha256=digest(data),
            answer_sha256=row["answer_sha256"],
        )
        coverage[pid, row["configuration_id"], row["repeat"]] += 1
        counts[part, "answers"] += 1
        counts[part, "geval"] += len(checks)
        counts[part, "hallucination"] += int("faithful" in checks)
assert len(coverage) == len(cases) == 300
assert len({c for p, c, r in coverage}) == 6 and len({r for p, c, r in coverage}) == 5
for part, expected in zip(
    ("development", "held-out"), [(120, 420, 30), (180, 660, 120)]
):
    actual = tuple(counts[part, k] for k in ("answers", "geval", "hallucination"))
    assert actual == expected
    print(part, actual)
print(
    save(
        "split.json",
        dict(
            seed="20261017",
            prompts_sha256=digest(source),
            cases_sha256=save("cases.json", cases),
            records=index,
        ),
    )
)
