# Oracle Cloud 무료 서버 구축 프로토콜 (앱 + PostgreSQL, 서울)

> 목표: **Oracle Always Free VM(서울)** 하나에 **앱 + PostgreSQL** 을 올려
> ① 어디서나 웹 접속 ② 자동정지 없음 ③ 빠름(서울, 앱·DB 한 곳) ④ 평생 무료.
>
> **역할**: 🧑 = 사용자(웹 콘솔 클릭 + SSH 접속) / 🤖 = Claude(명령어 전부 제공 + 데이터 이전 + 문제해결)
>
> ⚠️ 나중에 고려할 선택지다. 현재 권장은 [OPERATE.md](OPERATE.md). Oracle 은 사용량이 적은(7일간 CPU·네트워크·메모리 20% 미만)
> 무료 서버를 회수할 수 있으므로, 옮기더라도 매일 백업이 꼭 필요하다. 이 문서의 절차는 실제 서버에서 시험하지 않았다.
>
> **진행 방식**: 아래를 위→아래 순서로. **막히면 에러 메시지를 붙여넣되, 비밀번호·연결 주소·API 키는 지우고 보내세요.** 바로 잡아드립니다. 한 번에 다 하려 하지 말고 단계별로 확인하며 갑니다.

---

## 준비물
- 신용/체크카드 1개 (본인확인용, **과금 없음**)
- 이메일, 휴대폰
- Windows의 **PowerShell** (SSH 내장되어 있음 — 별도 설치 불필요)

---

## PHASE 1 🧑 — Oracle 가입 + 서울 리전
1. https://www.oracle.com/cloud/free/ → **Start for free**
2. 가입 진행:
   - 이메일/비밀번호, 휴대폰 인증
   - **Country/Territory: South Korea**
   - **Home Region: 반드시 `South Korea Central (Seoul)` 선택** ⚠️ (나중에 변경 불가, 속도의 핵심)
   - 카드 등록(본인확인용, 청구 안 됨)
3. 가입 완료 → **OCI 콘솔**(cloud.oracle.com) 로그인.

## PHASE 2 🧑 — VM(서버) 생성
1. 콘솔 좌상단 ☰ 메뉴 → **Compute → Instances → Create instance**
2. 설정:
   - **Name**: `pdb-server` (아무거나)
   - **Image and shape** → **Edit**:
     - Image: **Canonical Ubuntu 24.04** (또는 22.04)
     - Shape: **Change shape** → **Ampere (ARM)** → `VM.Standard.A1.Flex`
       - OCPU: `2`, Memory: `12 GB` (Always Free 한도 4 OCPU/24GB 내)
       - ⚠️ "Out of capacity" 뜨면 → OCPU 1 / 6GB 로 낮추거나, 그래도 안 되면
         **AMD `VM.Standard.E2.1.Micro`(1GB)** 로 시작(항상 가능, 다소 빡빡하지만 됨).
   - **Networking**: 기본값(새 VCN 자동 생성) + **Assign a public IPv4 address: 예** 확인
   - **Add SSH keys**: **Generate a key pair for me** →
     **Save private key** 클릭해 `.key` 파일을 **PC에 저장**(예: `C:\Users\jk941\.ssh\pdb.key`). ★분실 주의(접속에 필수)
3. **Create** → 몇 분 후 상태 **RUNNING**.
4. 인스턴스 상세에서 **Public IP address** 를 메모 (예: `152.x.x.x`). → 저에게 알려주세요.

## PHASE 3 — (삭제) 포트는 열지 않는다
앱은 서버 안에서만 열리고, 접속은 PHASE 8 의 Tailscale 로 한다. 8080 을 인터넷에 열면 암호화 없이 비밀번호가 오간다.

## PHASE 4 🧑 — SSH 접속 (PowerShell)
PC의 PowerShell에서 (키 경로·IP 본인 것으로):
```powershell
ssh -i C:\Users\jk941\.ssh\pdb.key ubuntu@<PUBLIC_IP>
```
- 처음이면 `yes` 입력.
- "Permissions too open" 오류 시:
  ```powershell
  icacls C:\Users\jk941\.ssh\pdb.key /inheritance:r /grant:r "$($env:USERNAME):(R)"
  ```
- 접속되면 프롬프트가 `ubuntu@pdb-server:~$` 로 바뀜. → **여기부터는 제가 드리는 명령어를 붙여넣기.**

---

## PHASE 5 🤖 — 서버 세팅 (SSH 창에 순서대로 붙여넣기)
> 아래는 표준 절차입니다. 실제 진행 시 제가 사용자님 환경(포트·비번 등)에 맞춰 확정본을 드립니다.

**(1) 시스템 + 필수 패키지 + PostgreSQL 설치**
```bash
sudo apt update && sudo apt -y upgrade
sudo apt -y install python3 python3-venv python3-pip git postgresql postgresql-contrib
```

**(2) pgvector 확장** (의미검색용 — 없으면 복원할 때 그 표만 건너뜀)
```bash
PGVER=$(ls /usr/lib/postgresql/ | head -1)
sudo apt -y install postgresql-$PGVER-pgvector || echo "pgvector 없음 - 그대로 진행"
```

**(3) DB·사용자 생성** (`STRONGPASS` 는 직접 정한 긴 값으로 바꾼다)
```bash
sudo -u postgres psql -c "CREATE USER pdbuser WITH PASSWORD 'STRONGPASS';"
sudo -u postgres psql -c "CREATE DATABASE pdb OWNER pdbuser;"
sudo -u postgres psql -d pdb -c "CREATE EXTENSION IF NOT EXISTS vector;" || true
```

**(4) 코드 내려받기 + 파이썬 패키지**
```bash
cd ~ && git clone https://github.com/kimj941002/protein-construct-builder.git
cd protein-construct-builder && git checkout supabase-migration
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-reflex.txt
```

**(5) 접속 정보 파일** — 서버에서 `nano .streamlit/secrets.toml` 로 직접 입력한다(채팅에 붙여넣지 않는다).
```toml
DATABASE_URL = "postgresql://pdbuser:STRONGPASS@localhost:5432/pdb"
ANTHROPIC_API_KEY = "sk-ant-..."
SUPABASE_PROJECT_REF = "..."        # 업로드한 PDF 저장소(Supabase Storage)를 계속 쓸 때만
SUPABASE_SERVICE_KEY = "..."
```

## PHASE 6 — 데이터 옮기기 (PC 의 백업에서)
PC PowerShell 에서 최신 백업을 서버로 보낸다.
```powershell
python -X utf8 -m ops.backup
scp -i C:\Users\jk941\.ssh\pdb.key -r "$env:USERPROFILE\PDB_backups\pdb-날짜-시각" ubuntu@<PUBLIC_IP>:~/backup
```
서버에서 복원한다. 행 수와 내용이 백업과 같을 때만 저장된다.
```bash
python -X utf8 -m ops.restore ~/backup --url "postgresql://pdbuser:STRONGPASS@localhost:5432/pdb"
```

## PHASE 7 — 앱을 24시간 서비스로 등록 (systemd)
```bash
sudo tee /etc/systemd/system/pdb.service >/dev/null <<EOF
[Unit]
Description=PDB database app
After=network.target postgresql.service

[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/protein-construct-builder
ExecStart=/home/ubuntu/protein-construct-builder/.venv/bin/python -X utf8 -m ops.serve --no-browser
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now pdb
```

## PHASE 8 — 접속
```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
sudo tailscale serve --bg 8060
```
나온 `https://....ts.net` 주소를 같은 Tailscale 계정으로 로그인한 PC·폰에서 연다.

---

## 완료 후 그림
```
[Oracle VM · 서울 · 24시간]  Reflex 앱 + PostgreSQL   ← 앱·DB 한 곳 = 빠름
        │ Tailscale https 주소
[노트북 / 회사 / 폰 어디서나]  브라우저 접속
```
- 집 PC 안 켜도 됨 · 자동정지 없음 · 구독료 0원 · 데이터는 내 서버 소유.

## 되돌리기 / 이중 사용
- 데스크탑 로컬 실행도 계속 가능(그때는 secrets 의 DATABASE_URL 을 서버가 아닌 원하는 DB로).
- 문제 시 Supabase 로 복귀도 가능(원본 안 건드림).

---

## 자주 막히는 곳 (미리 안내)
- **ARM 인스턴스 "Out of capacity"**: 흔합니다. OCPU 낮추거나 시간 두고 재시도, 또는 AMD Micro(1GB)로 시작.
- **SSH 접속 안 됨**: 키 경로/IP 확인, `icacls` 로 키 권한 조정(위 PHASE 4).
- **화면이 안 열림**: `sudo systemctl status pdb`, `tailscale status` 확인.
- **pgvector 설치 실패**: 무시하고 진행해도 된다.


