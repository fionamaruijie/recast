"""Run 24 items x 3 independent runs across two distinct models (144 raw sealed logs).
Writes prospective v2 runs separately. Never replace the archived v1 run grid."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import time
import urllib.request

from engine.config import EVAL_DIR

OLLAMA_BASE = os.environ.get("OLLAMA_HOST_URL", "http://127.0.0.1:11434")
MODELS = [
    ("qwen4-35b-a3b", "qwen4:35b-a3b"),
    ("inkling-2-mini", "inkling-2-mini:latest"),
]
RUNS_PER_ITEM = 3


def build_user_message(prompt_tpl: str, item: dict) -> str:
    change_json = json.dumps({"id": item["id"], **item["change"]}, ensure_ascii=False)
    return (
        f"{prompt_tpl.strip()}\n\n"
        f"CHANGE RECORD:\n{change_json}\n\n"
        f"EXCERPT:\n{item['excerpt']}"
    )


def call_ollama(model_tag: str, content: str, run_idx: int) -> str:
    payload = json.dumps(
        {
            "model": model_tag,
            "messages": [{"role": "user", "content": content}],
            "stream": False,
            "think": False,
            "keep_alive": "10m",
            "options": {
                "temperature": 0.2,
                "seed": 100 + run_idx,
                "num_ctx": 8192,
                "num_predict": 1024,
            },
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_BASE}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    return str(body.get("message", {}).get("content", ""))


def main() -> None:
    prompt_path = EVAL_DIR / "prompt.txt"
    items_path = EVAL_DIR / "items.jsonl"
    prompt_text = prompt_path.read_text(encoding="utf-8")
    prompt_sha = hashlib.sha256(prompt_text.encode("utf-8")).hexdigest()
    items = [
        json.loads(line)
        for line in items_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    run_root = EVAL_DIR / "runs_v2"
    run_root.mkdir(exist_ok=False)  # A new run cannot resume into a populated directory.
    for slug, model_tag in MODELS:
        out_dir = run_root / slug
        out_dir.mkdir(parents=True, exist_ok=True)
        print(f"[eval] starting model {model_tag} -> {out_dir}")
        t_model = time.time()
        jobs: list[tuple[dict, str, str, int, Path]] = []
        for item in items:
            item_line = json.dumps(item, ensure_ascii=False, sort_keys=True)
            item_sha = hashlib.sha256(item_line.encode("utf-8")).hexdigest()
            msg = build_user_message(prompt_text, item)
            for run_idx in range(1, RUNS_PER_ITEM + 1):
                dest = out_dir / f"{item['id']}_{run_idx}.json"
                if dest.exists():
                    raise FileExistsError(f"Refusing to mix or overwrite runs: {dest}")
                jobs.append((item, item_sha, msg, run_idx, dest))

        if not jobs:
            print(f"  [{slug}] all {len(items)*RUNS_PER_ITEM} cached.")
            continue

        def _exec_one(job: tuple[dict, str, str, int, Path]) -> str:
            it, i_sha, m_txt, r_idx, dst = job
            raw_text = call_ollama(model_tag, m_txt, r_idx)
            envelope = {
                "model_id": model_tag,
                "ran_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "prompt_sha256": prompt_sha,
                "item_sha256": i_sha,
                "raw_text": raw_text,
            }
            tmp = dst.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(envelope, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, dst)
            return dst.name

        # Warm model in VRAM with first job, then fan out 2 concurrent workers (100% GPU VRAM fit)
        _exec_one(jobs[0])
        done = (len(items) * RUNS_PER_ITEM) - len(jobs) + 1
        with ThreadPoolExecutor(max_workers=2) as pool:
            futs = [pool.submit(_exec_one, j) for j in jobs[1:]]
            for fut in as_completed(futs):
                fut.result()
                done += 1
                if done % 12 == 0 or done == len(items) * RUNS_PER_ITEM:
                    print(f"  [{slug}] {done}/{len(items)*RUNS_PER_ITEM} completed ({time.time()-t_model:.1f}s)", flush=True)
    print("[eval] all 144 runs completed.")


if __name__ == "__main__":
    main()
