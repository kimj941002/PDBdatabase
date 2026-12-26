"""Supabase(또는 임의 Postgres) 전체 백업: 모든 표(COPY) + Storage PDF + 해시 목록.

    python -X utf8 -m ops.backup [--out 폴더] [--secrets secrets.toml] [--url postgresql://...] [--keep N]

원본은 READ ONLY 트랜잭션으로만 읽는다. 완료 표시는 manifest.json (마지막에 기록) —
manifest 가 없는 폴더는 중단된 백업이므로 복원에 쓰지 않는다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

import requests

from ops import pgconn

BUCKET = "papers"


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dump_tables(params: dict, dest: Path) -> dict:
    out: dict = {}
    (dest / "tables").mkdir(parents=True)
    conn = pgconn.connect(params)
    try:
        cur = conn.cursor()
        # 모든 표를 같은 시점으로 읽는다
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cur.execute("SET LOCAL timezone = 'UTC'")
        cur.execute("SET LOCAL statement_timeout = '120s'")
        for t in pgconn.tables(cur):
            cols = pgconn.columns(cur, t)
            f = dest / "tables" / f"{t}.csv"
            collist = ",".join(f'"{c}"' for c in cols)
            with f.open("wb") as fh:
                cur.execute(f'COPY (SELECT {collist} FROM public."{t}") TO STDOUT '
                            "WITH (FORMAT csv, HEADER true)", stream=fh)
            n, h = pgconn.fingerprint(cur, t, cols)
            out[t] = {"rows": n, "content_md5": h, "columns": cols,
                      "types": pgconn.column_types(cur, t), "sha256": _sha(f)}
            print(f"  {t}: {n}행")
        conn.rollback()
    finally:
        conn.close()
    return out


def dump_storage(s: dict, dest: Path) -> dict:
    """papers 버킷의 모든 파일. 하나라도 실패하면 예외 → 백업 전체를 실패로 본다."""
    ref, key = s.get("SUPABASE_PROJECT_REF"), s.get("SUPABASE_SERVICE_KEY")
    if not ref or not key:
        raise RuntimeError("Storage 백업에는 SUPABASE_SERVICE_KEY 가 필요합니다(--no-storage 로 생략).")
    base = f"https://{ref}.supabase.co/storage/v1"
    http = requests.Session()
    http.headers.update({"Authorization": f"Bearer {key}", "apikey": key})
    files: dict = {}

    def walk(prefix: str):
        offset = 0
        while True:
            r = http.post(f"{base}/object/list/{BUCKET}", timeout=30,
                          json={"prefix": prefix, "limit": 100, "offset": offset,
                                "sortBy": {"column": "name", "order": "asc"}})
            r.raise_for_status()
            items = r.json()
            for it in items:
                path = f"{prefix}/{it['name']}" if prefix else it["name"]
                if it.get("id") is None:
                    walk(path)
                    continue
                target = (dest / "storage" / path).resolve()
                if not target.is_relative_to((dest / "storage").resolve()):
                    raise RuntimeError("비정상 Storage 경로")
                target.parent.mkdir(parents=True, exist_ok=True)
                d = http.get(f"{base}/object/{BUCKET}/{requests.utils.quote(path)}", timeout=120)
                d.raise_for_status()
                want = (it.get("metadata") or {}).get("size")
                if want is not None and int(want) != len(d.content):
                    raise RuntimeError(f"크기 불일치: {path}")
                target.write_bytes(d.content)
                files[path] = {"bytes": len(d.content), "sha256": _sha(target)}
            if len(items) < 100:
                return
            offset += 100

    r = http.get(f"{base}/bucket", timeout=30)
    r.raise_for_status()
    if BUCKET in [b["name"] for b in r.json()]:
        walk("")
    print(f"  Storage: {len(files)}개 파일, {sum(f['bytes'] for f in files.values())/1e6:.1f} MB")
    return files


def prune(root: Path, keep: int):
    """완료된 백업(manifest 있음)만 최신 keep 개 남긴다. 다른 폴더는 건드리지 않는다."""
    done = sorted(p for p in root.glob("pdb-*") if (p / "manifest.json").is_file())
    for old in done[:-keep]:
        shutil.rmtree(old)
        print(f"  오래된 백업 정리: {old.name}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path.home() / "PDB_backups"))
    ap.add_argument("--secrets")
    ap.add_argument("--url", help="Supabase 대신 백업할 Postgres 주소")
    ap.add_argument("--no-storage", action="store_true")
    ap.add_argument("--keep", type=int, default=0, help="완료된 백업을 N개만 보관(0=모두)")
    a = ap.parse_args(argv)
    s = pgconn.load_secrets(a.secrets)
    params = pgconn.url_params(a.url) if a.url else pgconn.supabase_params(s)
    root = Path(a.out)
    dest = root / datetime.now().strftime("pdb-%Y%m%d-%H%M%S")
    dest.mkdir(parents=True)
    print(f"[백업] {dest}")
    m = {"created_at": datetime.now().astimezone().isoformat(), "tables": dump_tables(params, dest)}
    m["storage"] = {} if a.no_storage else dump_storage(s, dest)
    m["storage_included"] = not a.no_storage
    shutil.copy(pgconn.ROOT / "pdb_database" / "db" / "schema.sql", dest / "schema.sql")
    (dest / "manifest.json").write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[완료] 표 {len(m['tables'])}개, {sum(t['rows'] for t in m['tables'].values())}행")
    if a.keep > 0:
        prune(root, a.keep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
