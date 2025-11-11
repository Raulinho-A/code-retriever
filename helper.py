import os, time, json, pathlib, random, time, shutil
from typing import Dict, Iterable, Optional, Any, List
import requests

DATA_DIR = pathlib.Path("codepr/data")
RAW_DIR = DATA_DIR/"raw"
PROC_DIR = DATA_DIR/"processed"
RAW_DIR.mkdir(parents=True, exist_ok=True)
PROC_DIR.mkdir(parents=True, exist_ok=True)

session = requests.Session()

def repo_dir(owner:str, repo:str)->pathlib.Path:
    d = RAW_DIR/f"{owner}__{repo}"
    d.mkdir(parents=True, exist_ok=True)
    return d

def pr_dir(owner:str, repo:str, number:int)->pathlib.Path:
    d = repo_dir(owner, repo)/f"pr_{number}"
    d.mkdir(parents=True, exist_ok=True)
    return d

def headers(token:str)->Dict[str,str]:
    return {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"
    }

def save_json_atomic(path: pathlib.Path, obj: Any, retries=3):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix+".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)

    for i in range(retries):
        try:
            shutil.move(str(tmp), str(path))
            return
        except PermissionError:
            time.sleep(0.5)
    raise

def append_jsonl_atomic(path: pathlib.Path, rows: Iterable[Dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix+".tmp")
    with tmp.open("a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False)+"\n")
    # fusiona tmp→file de forma segura
    if path.exists():
        with path.open("a", encoding="utf-8") as out, tmp.open("r", encoding="utf-8") as inp:
            for line in inp: out.write(line)
        tmp.unlink()
    else:
        tmp.replace(path)

def load_checkpoint(path: pathlib.Path)->Dict[str, Any]:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}

def save_checkpoint(path: pathlib.Path, state: Dict[str, Any]):
    save_json_atomic(path, state)

def backoff_sleep(i:int, reset_ts:Optional[int]=None):
    if reset_ts:
        # duerme hasta reset si estamos rate-limited
        delay = max(0, reset_ts - int(time.time())) + 3
    else:
        delay = min(60, (2 ** i)) + random.uniform(0, 0.5)
    print(f"[sleep {delay:.1f}s]")
    time.sleep(delay)

def gh_get(url:str, token:str, params:Dict=None, retry:int=8)->requests.Response:
    for i in range(retry):
        try:
            r = session.get(url, headers=headers(token), params=params or {})
        except requests.exceptions.RequestException as e:
            print(f"[WARN] {type(e).__name__}: {e} — retry {i+1}/{retry}")
            backoff_sleep(i)
            continue
        # Manejo de rate limit
        if r.status_code == 403 and r.headers.get("X-RateLimit-Remaining") == "0":
            reset_ts = int(r.headers.get("X-RateLimit-Reset", "0"))
            print("[RATE LIMIT] Esperando reset…")
            backoff_sleep(i, reset_ts)
            continue
        if r.status_code >= 500:
            print(f"[SERVER ERROR] {r.status_code}, retry {i+1}/{retry}")
            backoff_sleep(i)
            continue
        r.raise_for_status()
        return r
    raise ConnectionError(f"GET {url} failed after {retry} retries")
