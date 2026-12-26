# ops/serve.py — 앱 실행기. 화면·서버를 한 포트로 띄운다.
#
#   python -X utf8 -m ops.serve            내 PC 에서만 (http://localhost:8060)
#   python -X utf8 -m ops.serve --share    Cloudflare 터널로 공개할 때 (APP_PASSWORD 필수)
#
# `reflex run` 대신 쓰는 이유
#   - 화면 빌드를 코드가 바뀐 때만 한다(평소에는 몇 초 만에 시작).
#   - 순수 파이썬 서버(uvicorn)를 쓴다. Reflex 기본 서버(granian)는 Windows 스마트 앱 컨트롤에 막힌다.
#   - 화면이 접속한 주소를 그대로 따라가므로 localhost/Tailscale/터널 주소가 바뀌어도 다시 빌드하지 않는다.
from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_STAMP = ROOT / ".web" / ".pdb_build"


def _alive(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/ping", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def _fingerprint(port: int) -> str:
    """화면 빌드에 영향을 주는 것: 화면 코드, 설정, 스타일, Reflex 버전, 포트."""
    h = hashlib.sha256(f"{version('reflex')}:{port}".encode())
    files = [ROOT / "rxconfig.py", *sorted((ROOT / "pdb_database").rglob("*.py")),
             *sorted(p for p in (ROOT / "assets").rglob("*") if p.is_file() and "external" not in p.parts)]
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode() + f.read_bytes())
    return h.hexdigest()


def _build(port: int) -> None:
    mark = _fingerprint(port)
    if (_STAMP.exists() and _STAMP.read_text() == mark
            and (ROOT / ".web" / "build" / "client" / "index.html").exists()):
        return
    print("[*] 화면을 새로 빌드합니다 (코드가 바뀐 뒤 처음 한 번, 1~2분)...", flush=True)
    _STAMP.unlink(missing_ok=True)
    subprocess.run([sys.executable, "-X", "utf8", "-m", "reflex", "export",
                    "--frontend-only", "--no-zip", "--env", "prod"], cwd=ROOT, check=True)
    _STAMP.write_text(mark)


def _open_when_ready(port: int) -> None:
    for _ in range(120):
        if _alive(port):
            webbrowser.open(f"http://localhost:{port}")
            return
        time.sleep(1)


def _backup_notice() -> None:
    """백업이 끊긴 것을 알아채도록 시작할 때 마지막 백업 시점을 알린다."""
    done = sorted((Path.home() / "PDB_backups").glob("pdb-*/manifest.json"), key=lambda p: p.stat().st_mtime)
    days = (time.time() - done[-1].stat().st_mtime) / 86400 if done else None
    if days is None or days > 3:
        print(f"[!] {'백업이 없습니다' if days is None else f'마지막 백업이 {days:.0f}일 전입니다'}. "
              "지금 백업: python -X utf8 -m ops.backup  (매일 자동: docs/OPERATE.md 참고)", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8060)
    ap.add_argument("--share", action="store_true", help="공개용: 비밀번호 문을 켠다")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()

    if _alive(a.port):
        print(f"[*] 이미 실행 중입니다: http://localhost:{a.port}")
        if not a.no_browser:
            webbrowser.open(f"http://localhost:{a.port}")
        return 0

    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    os.environ.pop("API_URL", None)
    os.environ.update(REFLEX_API_URL=f"http://localhost:{a.port}", REFLEX_USE_GRANIAN="false",
                      PDB_SHARE="1" if a.share else "", PDB_LOCAL_SERVE="1")
    if a.share:
        from pdb_database.access_gate import required_password
        required_password()          # 비밀번호가 비어 있으면 빌드 전에 바로 알린다
    _build(a.port)
    _backup_notice()

    from reflex_base import constants
    from reflex_base.environment import environment
    import uvicorn
    environment.REFLEX_ENV_MODE.set(constants.Env.PROD)
    environment.REFLEX_SKIP_COMPILE.set(True)
    environment.REFLEX_MOUNT_FRONTEND_COMPILED_APP.set(True)
    if not a.no_browser:
        threading.Thread(target=_open_when_ready, args=(a.port,), daemon=True).start()
    print(f"[*] 시작합니다: http://localhost:{a.port}  (종료: Ctrl+C)", flush=True)
    # 외부 접속은 Tailscale/터널이 이 주소로 넘겨준다. 공유기 네트워크에는 직접 열지 않는다.
    uvicorn.run("pdb_database.pdb_database:app", factory=True, host="127.0.0.1", port=a.port,
                log_level="warning", timeout_graceful_shutdown=5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
