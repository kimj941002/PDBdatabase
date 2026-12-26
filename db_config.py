# db_config.py
# Supabase(Postgres) 연결 단일 진입점.
# secrets(Streamlit st.secrets → 로컬 .streamlit/secrets.toml → 환경변수) 에서
# 컴포넌트를 읽어 SQLAlchemy Engine 을 안전하게 조립한다.
# UNIFIED_MIGRATION_PLAN.md §3.
from __future__ import annotations

import contextlib
import contextvars
import functools
import os
import ssl
import threading
import time
from pathlib import Path

from sqlalchemy import create_engine, URL
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError

_SECRETS_FILE = Path(__file__).parent / ".streamlit" / "secrets.toml"
# 기본 pooler 호스트(리전) — secrets 에 SUPABASE_POOLER_HOST 가 있으면 그 값을 우선.
_DEFAULT_POOLER_HOST = "aws-0-ap-northeast-2.pooler.supabase.com"


def _load_secrets() -> dict:
    """Streamlit st.secrets → 로컬 secrets.toml → 환경변수 순으로 설정을 읽는다."""
    # 1) Streamlit 런타임
    try:
        import streamlit as st
        keys = list(st.secrets.keys())
        if keys:
            return {k: st.secrets[k] for k in keys}
    except Exception:
        pass
    # 2) 로컬 secrets.toml
    if _SECRETS_FILE.exists():
        try:
            import tomllib  # py3.11+
        except ModuleNotFoundError:  # pragma: no cover
            import tomli as tomllib  # type: ignore
        return tomllib.loads(_SECRETS_FILE.read_text(encoding="utf-8"))
    # 3) 환경변수
    return dict(os.environ)


def _require(secrets: dict, key: str) -> str:
    val = str(secrets.get(key, "") or "")
    if not val or "여기에" in val or "PASTE" in val:
        raise RuntimeError(f"secrets 에 {key} 가 설정되지 않았습니다. .streamlit/secrets.toml 확인.")
    return val


def _database_url_override() -> str:
    """DATABASE_URL 이 설정돼 있으면 그 표준 Postgres 연결 문자열을 그대로 사용.
    (Neon / 로컬 PostgreSQL / Oracle VM 등 — Supabase 컴포넌트 방식 대신). 없으면 빈 문자열."""
    s = _load_secrets()
    return str(s.get("DATABASE_URL") or os.environ.get("DATABASE_URL") or "").strip()


@functools.lru_cache(maxsize=1)
def _driver() -> str:
    """psycopg2 가 있으면 사용, 없거나 OS 정책(Windows 스마트 앱 컨트롤 등)이 DLL 을 막으면
    순수 파이썬 드라이버 pg8000 으로 대체한다."""
    try:
        import psycopg2  # noqa: F401
        return "psycopg2"
    except ImportError:
        _pg8000_single_trip()
        return "pg8000"


def _pg8000_single_trip() -> None:
    """pg8000 이 쿼리 하나를 한 번에 보내게 한다.

    원래는 Parse / Describe / Execute 를 세 번 나눠 보내고 매번 Sync 한다. 트랜잭션 풀러(Supabase 6543)는
    AUTOCOMMIT 에서 Sync 마다 뒤쪽 서버를 바꿀 수 있어, 동시 접속이 있으면
    'unnamed prepared statement does not exist' 가 나거나 남의 쿼리가 실행될 수 있다. 왕복도 3배로 든다.
    """
    from pg8000 import core
    if getattr(core.CoreConnection, "_single_trip", False):
        return
    original = core.CoreConnection.execute_unnamed

    def execute_unnamed(self, statement, vals=(), oids=(), stream=None):
        if stream is not None or self._sock is None:
            return original(self, statement, vals=vals, oids=oids, stream=stream)
        context = core.Context(statement)
        params = core.make_params(self.py_types, vals)
        self.send_PARSE(core.NULL_BYTE, statement, oids)
        self.send_BIND(core.NULL_BYTE, params)
        self._send_message(core.DESCRIBE, core.PORTAL + core.NULL_BYTE)
        self.send_EXECUTE()
        core._write(self._sock, core.SYNC_MSG)
        core._flush(self._sock)
        self.handle_messages(context)
        return context

    core.CoreConnection.execute_unnamed = execute_unnamed
    core.CoreConnection._single_trip = True


def build_url() -> URL:
    """
    연결 URL 조립. DATABASE_URL 이 있으면 그것을 우선 사용(표준 Postgres),
    없으면 Supabase 컴포넌트(REF/HOST/PW)로 transaction pooler(6543) 주소를 조립.
    """
    dburl = _database_url_override()
    if dburl:
        u = make_url(dburl.replace("postgres://", "postgresql://", 1))
        return u.set(drivername=f"postgresql+{_driver()}") if u.drivername == "postgresql" else u

    s = _load_secrets()
    return URL.create(
        f"postgresql+{_driver()}",
        username=f"postgres.{_require(s, 'SUPABASE_PROJECT_REF')}",
        password=_require(s, "SUPABASE_DB_PASSWORD"),
        host=str(s.get("SUPABASE_POOLER_HOST") or _DEFAULT_POOLER_HOST),
        port=6543,
        database="postgres",
        query={"sslmode": "require"},
    )


def _connect_args(url: URL) -> tuple[URL, dict]:
    """드라이버별 제한 시간·SSL 옵션. 제한 시간이 없으면 DB 장애 때 화면이 무한정 멈춘다."""
    if "pg8000" not in url.drivername:
        return url, {"connect_timeout": 8, "keepalives": 1, "keepalives_idle": 30,
                     "keepalives_interval": 10, "keepalives_count": 3}
    # pg8000 은 sslmode 등 libpq 쿼리 옵션을 모른다 → ssl_context 로 변환
    mode = str(url.query.get("sslmode", ""))
    args: dict = {"timeout": 30, "tcp_keepalive": True}
    if mode and mode != "disable":
        ctx = ssl.create_default_context()
        if mode in ("allow", "prefer", "require"):   # libpq 와 동일: 암호화만, 인증서 검증 없음
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        args["ssl_context"] = ctx
    return url.set(query={}), args


_engine_lock = threading.Lock()


def get_engine() -> Engine:
    """쓰기용 SQLAlchemy Engine (프로세스당 하나). get_engine().begin() 으로 쓴다."""
    with _engine_lock:      # 시작 직후 여러 스레드가 동시에 만들면 드라이버 로딩이 충돌한다
        return _make_engine()


def _read_engine() -> Engine:
    """읽기용 Engine. 처음부터 AUTOCOMMIT 으로 연결한다.
    쓰기 풀의 연결을 빌려 AUTOCOMMIT 으로 바꾸면, 그 전에 실행된 연결 점검(ping)이 열어 둔 트랜잭션이
    남아서 같은 화면의 다른 연결과 서로 기다리다 멈출 수 있다."""
    with _engine_lock:
        return _make_engine(isolation_level="AUTOCOMMIT")


@functools.lru_cache(maxsize=2)
def _make_engine(**options) -> Engine:
    url, args = _connect_args(build_url())
    return create_engine(
        url,
        connect_args=args,
        pool_pre_ping=True,
        pool_recycle=300,     # 풀러/방화벽이 먼저 끊는 유휴 연결을 재사용하지 않음
        pool_timeout=10,
        pool_size=5,
        max_overflow=5,
        **options,
    )


# ── 읽기 연결 공유 ─────────────────────────────────────────
# 함수마다 연결을 새로 꺼내면 매번 (ping + BEGIN + 쿼리 + ROLLBACK) 4회 왕복이 든다.
# shared_read() 안에서는 모든 read_conn() 이 연결 하나를 함께 쓰고, AUTOCOMMIT 이라
# 쿼리당 1회 왕복만 든다.
_shared: contextvars.ContextVar[Connection | None] = contextvars.ContextVar("shared_read", default=None)


def _open_read() -> Connection:
    """읽기 연결. 일시적인 연결 실패는 짧게 재시도한다."""
    for attempt in range(3):
        try:
            return _read_engine().connect()
        except (OperationalError, InterfaceError):
            if attempt == 2:
                raise
            time.sleep(0.5 * (attempt + 1))
    raise AssertionError


@contextlib.contextmanager
def read_conn():
    """SELECT 전용 연결. shared_read() 안이면 그 연결을 재사용한다."""
    conn = _shared.get()
    if conn is not None:
        yield conn
        return
    with _open_read() as conn:
        yield conn


@contextlib.contextmanager
def shared_read():
    """화면 하나를 구성하는 여러 조회를 연결 1개로 묶는다. (같은 스레드 안에서만 사용)"""
    if _shared.get() is not None:
        yield
        return
    with _open_read() as conn:
        token = _shared.set(conn)
        try:
            yield
        finally:
            _shared.reset(token)


def is_connection_error(e: BaseException) -> bool:
    """쿼리 오류가 아니라 '연결' 문제인가 (사용자 안내 문구 구분용)."""
    from sqlalchemy.exc import TimeoutError as PoolTimeout
    if isinstance(e, (OperationalError, InterfaceError, PoolTimeout, OSError)):
        return True
    return isinstance(e, DBAPIError) and bool(e.connection_invalidated)
