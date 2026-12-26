"""운영 도구(백업·복원)용 Postgres 연결. 순수 파이썬 드라이버 pg8000 을 쓴다.

앱(db/connection.py)과 달리 SQLAlchemy 를 거치지 않는다: COPY 스트리밍이 필요하기 때문.
비밀번호 등 접속 정보는 절대 출력하지 않는다.
"""
from __future__ import annotations

import ssl
import tomllib
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SECRETS = ROOT / ".secrets" / "secrets.toml"


def load_secrets(path: str | None = None) -> dict:
    p = Path(path) if path else DEFAULT_SECRETS
    return tomllib.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def supabase_params(s: dict) -> dict:
    """Supabase 접속값. DATABASE_URL 은 일부러 보지 않는다(원본/대상 혼동 방지)."""
    missing = [k for k in ("SUPABASE_PROJECT_REF", "SUPABASE_DB_PASSWORD") if not s.get(k)]
    if missing:
        raise SystemExit(f"secrets 에 값이 없습니다: {missing}")
    return {
        "user": "postgres." + s["SUPABASE_PROJECT_REF"],
        "password": s["SUPABASE_DB_PASSWORD"],
        "host": s.get("SUPABASE_POOLER_HOST") or "aws-0-ap-northeast-2.pooler.supabase.com",
        "port": 6543, "database": "postgres", "ssl": True,
    }


def url_params(url: str) -> dict:
    u = urlsplit(url)
    mode = parse_qs(u.query).get("sslmode", [""])[0]
    local = u.hostname in ("localhost", "127.0.0.1", "::1")
    return {
        "user": unquote(u.username or ""), "password": unquote(u.password or ""),
        "host": u.hostname, "port": u.port or 5432,
        "database": u.path.lstrip("/") or "postgres",
        "ssl": mode not in ("disable",) and not (local and not mode),
    }


def connect(params: dict, timeout: int = 60):
    import pg8000.dbapi as pg
    p = dict(params)
    ctx = None
    if p.pop("ssl"):
        # libpq 의 sslmode=require 와 동일: 암호화는 하되 인증서 체인은 검증하지 않음
        # (Supabase 풀러는 자체 CA 를 쓴다).
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return pg.connect(ssl_context=ctx, timeout=timeout, **p)


def tables(cur) -> list[str]:
    cur.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY 1")
    return [r[0] for r in cur.fetchall()]


def columns(cur, table: str) -> list[str]:
    cur.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position", (table,))
    return [r[0] for r in cur.fetchall()]


def column_types(cur, table: str) -> dict[str, str]:
    cur.execute("SELECT a.attname, format_type(a.atttypid, a.atttypmod) FROM pg_attribute a "
                "JOIN pg_class c ON c.oid=a.attrelid "
                "WHERE c.relnamespace='public'::regnamespace AND c.relname=%s "
                "AND a.attnum>0 AND NOT a.attisdropped", (table,))
    return dict(cur.fetchall())


def fingerprint(cur, table: str, cols: list[str]) -> tuple[int, str]:
    """(행 수, 내용 해시). 컬럼 순서를 고정해 원본과 복원본을 직접 비교할 수 있다."""
    row = "ROW(" + ",".join(f'"{c}"' for c in cols) + ")::text"
    cur.execute(f"SELECT count(*), md5(coalesce(string_agg(h, '' ORDER BY h), '')) "
                f'FROM (SELECT md5({row}) AS h FROM public."{table}") x')
    n, h = cur.fetchone()
    return int(n), h
