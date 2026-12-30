import os
import sys
import json
import hashlib
import subprocess
import time
from pathlib import Path
from queue import Queue, Empty
from concurrent.futures import Future, ThreadPoolExecutor

os.environ.update(DEEPEVAL_TELEMETRY_OPT_OUT="YES", DEEPEVAL_UPDATE_WARNING_OPT_IN="0")


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise PermissionError("offline")


sys.addaudithook(offline)
from deepeval.models import DeepEvalBaseLLM
from deepeval.metrics import GEval, HallucinationMetric
from deepeval.test_case import LLMTestCase, SingleTurnParams as P


def sha(b):
    return hashlib.sha256(b).hexdigest()


def freeze(file, data):
    b = json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    if file.exists():
        assert file.read_bytes() == b, file
    else:
        file.write_bytes(b)
    return sha(b)


queue = Queue()


class Judge(DeepEvalBaseLLM):
    def load_model(self):
        return None

    def get_model_name(self):
        return "Qwen3.5-9B-4bit-MLX"

    async def a_generate(self, *a, **kw):
        return self.generate(*a, **kw)

    def generate(self, prompt, schema=None, **kw):
        file = Path("raw") / (self.key + "-" + str(self.n) + ".json")
        self.n += 1
        assert self.n <= self.limit
        if not file.exists():
            future = Future()
            queue.put((prompt, future))
            result = future.result()
            freeze(file, dict(prompt=prompt, sha256=sha(prompt.encode()), **result))
        result = json.loads(file.read_bytes())
        assert result["prompt"] == prompt
        s = (
            result["text"]
            .strip()
            .removeprefix("```json")
            .removeprefix("```")
            .removesuffix("```")
            .strip()
        )
        obj = json.loads(s)
        if "verdicts" in obj:
            assert len(obj["verdicts"]) == 1
        if "score" in obj:
            assert float(obj["score"]) in (0, 1)
        return schema.model_validate(obj) if schema else s


def measure(job):
    uid, k = job
    c = cases[uid]
    j = Judge()
    j.key = uid + "-" + k
    j.n = 0
    hall = k == "Hallucination"
    j.limit = 2 if hall else 1
    opts = dict(model=j, strict_mode=True, async_mode=False)
    if hall:
        m = HallucinationMetric(include_reason=True, **opts)
    else:
        m = GEval(
            name="Checklist",
            evaluation_params=[P.INPUT, P.CONTEXT, P.ACTUAL_OUTPUT],
            evaluation_steps=[
                "Read the task and source context.",
                "Test only this exact criterion, preserving negation, conditions and scope: "
                + c["criteria"][k],
                "Score 1 only if fully satisfied, otherwise 0. Give a concise reason.",
            ],
            **opts,
        )
    tc = LLMTestCase(
        input=c["instruction"], context=[c["source"]], actual_output=c["answer"]
    )
    m.measure(tc, _show_indicator=False)
    assert m.score in (0, 1) and m.reason and j.n == j.limit
    freeze(
        Path("scores") / (j.key + ".json"),
        dict(uid=uid, criterion=k, score=m.score, reason=m.reason),
    )


cases = json.loads(Path("cases.json").read_bytes())
split = json.loads(Path("split.json").read_bytes())
assert sha(Path("cases.json").read_bytes()) == split["cases_sha256"]
for folder in ("scores", "raw"):
    Path(folder).mkdir(exist_ok=True)
files = [
    "limited_infer.py",
    "steady.py",
    "versions.txt",
    "split.json",
    "../../models/provenance/4bit-files.json",
]
manifest = {f: sha(Path(f).read_bytes()) for f in files}
freeze(Path("local-protocol.json"), manifest)


def swaps():
    return int(
        subprocess.check_output(["vm_stat"], text=True)
        .split("Swapouts:")[1]
        .strip()
        .split(".")[0]
    )


base = swaps()
last = base
first = True
worker = subprocess.Popen(
    ["../../.venv-convert/bin/python", "limited_infer.py"],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    text=True,
)
for part in ("development", "held-out"):
    jobs = [
        (uid, k)
        for uid, c in cases.items()
        if split["records"][uid]["split"] == part
        for k in list(c["criteria"])
        + (["Hallucination"] if "faithful" in c["criteria"] else [])
    ]
    if "sample" in sys.argv:
        jobs = jobs[:6]
    with ThreadPoolExecutor(1) as pool:
        pending = [pool.submit(measure, x) for x in jobs]
        while pending:
            batch = []
            while len(batch) < 1:
                try:
                    batch.append(queue.get(timeout=0.25))
                except Empty:
                    break
            if batch:
                current = swaps()
                if current - base > 65536 or (not first and current - last > 4096):
                    print("Swap guard", swaps() - base, flush=True)
                    worker.stdin.close()
                    os._exit(3)
                last = current
                time.sleep(8)
                while True:
                    pressure = subprocess.check_output(
                        ["sysctl", "-n", "kern.memorystatus_vm_pressure_level"],
                        text=True,
                    )
                    free = int(pressure.split()[-1].strip("%"))
                    battery = subprocess.check_output(
                        ["pmset", "-g", "batt"], text=True
                    )
                    if free == 1 and "AC Power" in battery:
                        break
                    print(
                        time.ctime(),
                        "paused",
                        free,
                        battery.splitlines()[0],
                        flush=True,
                    )
                    time.sleep(60)
                print(
                    time.ctime(),
                    swaps() - base,
                    free,
                    part,
                    len(jobs) - len(pending),
                    "of",
                    len(jobs),
                    "batch",
                    len(batch),
                    flush=True,
                )
                print(json.dumps([p for p, f in batch]), file=worker.stdin, flush=True)
                line = worker.stdout.readline()
                if first:
                    time.sleep(10)
                    last = swaps()
                    first = False
                if not line:
                    os._exit(2)
                for (_, f), result in zip(batch, json.loads(line), strict=True):
                    f.set_result(result)
            for future in pending.copy():
                if future.done():
                    if future.exception():
                        import traceback

                        traceback.print_exception(future.exception())
                        os._exit(1)
                    pending.remove(future)
    if "sample" in sys.argv:
        break
    print(
        part,
        freeze(
            Path(part + ".json"),
            [json.loads(Path(f"scores/{u}-{k}.json").read_bytes()) for u, k in jobs],
        ),
        flush=True,
    )
worker.stdin.close()
worker.wait()
