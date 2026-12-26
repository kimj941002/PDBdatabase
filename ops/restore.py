"""백업을 '비어 있는' Postgres 에 복원한다. (구 migrate_to_neon.py 대체)

    python -X utf8 -m ops.restore <백업폴더> --url postgresql://user:pw@host:5432/db

- 대상은 반드시 --url 로 명시한다(설정 파일에서 추측하지 않음 → 원본/대상 혼동 불가).
- 대상에 데이터가 있으면 거부한다. TRUNCATE/DROP 으로 지우지 않는다.
- 외래키 순서대로 넣으므로 관리자 권한이 필요 없다(Neon·일반 계정 가능).
- 전체가 한 트랜잭션: 행 수와 내용 해시가 모두 일치할 때만 커밋한다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from ops import pgconn


def _verify_files(src: Path, m: dict):
    items = [(src / "tables" / f"{t}.csv", v["sha256"]) for t, v in m["tables"].items()]
    items += [(src / "storage" / p, v["sha256"]) for p, v in m["storage"].items()]
    for f, want in items:
        if not f.is_file() or hashlib.sha256(f.read_bytes()).hexdigest() != want:
            raise SystemExit(f"[중단] 백업 파일이 없거나 손상됨: {f.name}")


def read_pg_csv(text: str):
    """Postgres CSV → 행(list). 파이썬 csv 모듈은 NULL(빈칸)과 빈 문자열("")을 구분하지 못해 직접 읽는다."""
    row, i, n = [], 0, len(text)
    while i < n:
        if text[i] == '"':
            i += 1
            parts = []
            while True:
                j = text.index('"', i)
                parts.append(text[i:j])
                i = j + 1
                if i < n and text[i] == '"':
                    parts.append('"')
                    i += 1
                else:
                    break
            row.append("".join(parts))
        else:
            j = i
            while j < n and text[j] not in ",\n":
                j += 1
            row.append(text[i:j] or None)
            i = j
        if i < n and text[i] == ",":
            i += 1
            if i >= n or text[i] == "\n":      # 마지막 칸이 NULL
                row.append(None)
                i += 1
                yield row
                row = []
            continue
        i += 1
        yield row
        row = []


def insert_rows(cur, table: str, cols: list[str], rows, max_bytes: int = 4_000_000):
    """모든 값을 텍스트로 보내고 서버가 컬럼 타입으로 변환한다(COPY 와 같은 입력 규칙)."""
    types = pgconn.column_types(cur, table)
    collist = ",".join(f'"{c}"' for c in cols)
    sql = (f'INSERT INTO public."{table}" ({collist}) SELECT '
           + ",".join(f'r."{c}"::{types[c]}' for c in cols)
           + " FROM json_to_recordset(CAST(%s AS json)) AS r("
           + ",".join(f'"{c}" text' for c in cols) + ")")
    batch, size = [], 0
    for r in rows:
        if len(r) != len(cols):
            raise SystemExit(f"[중단] {table}: CSV 칸 수 불일치")
        batch.append(dict(zip(cols, r)))
        size += sum(len(v) for v in r if v)
        if size >= max_bytes or len(batch) >= 2000:
            cur.execute(sql, (json.dumps(batch, ensure_ascii=False),))
            batch, size = [], 0
    if batch:
        cur.execute(sql, (json.dumps(batch, ensure_ascii=False),))


def _fk_order(cur, names: list[str]) -> list[str]:
    cur.execute("SELECT c.relname, p.relname FROM pg_constraint k "
                "JOIN pg_class c ON c.oid=k.conrelid JOIN pg_class p ON p.oid=k.confrelid "
                "WHERE k.contype='f' AND k.connamespace='public'::regnamespace")
    parents: dict[str, set] = {n: set() for n in names}
    for child, parent in cur.fetchall():
        if child in parents and parent in parents and child != parent:
            parents[child].add(parent)
    order: list[str] = []
    while parents:
        ready = sorted(n for n, ps in parents.items() if not ps - set(order))
        if not ready:
            raise SystemExit("[중단] 외래키가 순환합니다.")
        order += ready
        for n in ready:
            del parents[n]
    return order


def restore(src: Path, params: dict) -> bool:
    mf = src / "manifest.json"
    if not mf.is_file():
        raise SystemExit("[중단] manifest.json 없음 — 완료되지 않은 백업입니다.")
    m = json.loads(mf.read_text(encoding="utf-8"))
    _verify_files(src, m)
    conn = pgconn.connect(params, timeout=300)
    try:
        cur = conn.cursor()
        cur.execute("SET LOCAL timezone = 'UTC'")
        for t in pgconn.tables(cur):
            cur.execute(f'SELECT EXISTS(SELECT 1 FROM public."{t}")')
            if cur.fetchone()[0]:
                raise SystemExit(f"[중단] 대상 DB 의 '{t}' 표에 이미 데이터가 있습니다. 빈 DB 를 지정하세요.")

        ddl = (src / "schema.sql").read_text(encoding="utf-8")
        names = list(m["tables"])
        cur.execute("SELECT count(*) FROM pg_available_extensions WHERE name='vector'")
        if not cur.fetchone()[0]:
            # 의미검색(embeddings)은 현재 앱이 쓰지 않는다. 확장이 없으면 그 표만 제외하고 알린다.
            ddl = re.sub(r"CREATE EXTENSION[^;]*vector;", "", ddl)
            ddl = re.sub(r"CREATE TABLE IF NOT EXISTS embeddings.*?\);", "", ddl, flags=re.S)
            ddl = re.sub(r"CREATE INDEX[^;]*ON embeddings[^;]*;", "", ddl)
            if "embeddings" in names:
                names.remove("embeddings")
                print(f"[알림] pgvector 없음 → embeddings {m['tables']['embeddings']['rows']}행은 복원하지 않음")
        cur.execute(ddl)

        missing = set(names) - set(pgconn.tables(cur))
        if missing:
            raise SystemExit(f"[중단] schema.sql 에 없는 표가 백업에 있습니다: {sorted(missing)}")

        ok = True
        for t in _fk_order(cur, names):
            info = m["tables"][t]
            # 운영 DB 에만 있던 컬럼(schema.sql 미반영)도 빠짐없이 복원
            for c in [c for c in info["columns"] if c not in pgconn.column_types(cur, t)]:
                cur.execute(f'ALTER TABLE public."{t}" ADD COLUMN "{c}" {info["types"][c]}')
                print(f"  [알림] schema.sql 에 없는 컬럼 추가: {t}.{c}")
            text = (src / "tables" / f"{t}.csv").read_bytes().decode("utf-8")
            rows = read_pg_csv(text)
            if next(rows) != info["columns"]:
                raise SystemExit(f"[중단] {t}: CSV 머리글 불일치")
            insert_rows(cur, t, info["columns"], rows)
            n, h = pgconn.fingerprint(cur, t, info["columns"])
            good = n == info["rows"] and h == info["content_md5"]
            ok &= good
            print(f"  {'OK  ' if good else 'DIFF'} {t}: {info['rows']} -> {n}")

        cur.execute("SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE table_schema='public' AND is_identity='YES'")
        for t, c in cur.fetchall():
            cur.execute(f"SELECT setval(pg_get_serial_sequence('public.\"{t}\"','{c}'), "
                        f'coalesce(max("{c}"), 1), max("{c}") IS NOT NULL) FROM public."{t}"')
            cur.fetchall()
        if ok:
            conn.commit()
            print("[완료] 모든 표의 행 수와 내용이 백업과 일치 — 저장했습니다.")
        else:
            conn.rollback()
            print("[실패] 불일치가 있어 전부 취소했습니다(대상 DB 는 그대로).")
        return ok
    finally:
        try:
            conn.close()
        except Exception:
            pass    # 이미 끊긴 연결 — 원래 오류를 가리지 않는다


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("backup")
    ap.add_argument("--url", required=True)
    a = ap.parse_args(argv)
    return 0 if restore(Path(a.backup), pgconn.url_params(a.url)) else 1


if __name__ == "__main__":
    sys.exit(main())
