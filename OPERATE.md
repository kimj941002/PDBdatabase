# 무료 운영 안내

```
[이 PC]  앱 (start.bat)  ──→  Supabase 무료 DB (서울)
   │
   ├─ 이 PC 브라우저        http://localhost:8060
   ├─ 내 폰·노트북          Tailscale (나만 접속)
   └─ 다른 사람에게 공유    Cloudflare 임시 주소 + 비밀번호
매일 12:30  자동 백업 → 내 PC 의 PDB_backups 폴더
```

비용이 드는 것은 AI 기능(논문 분석·대화·요약)의 Anthropic API 사용료뿐이다. 구조·약물 조회는 무료다.
**PC 가 꺼져 있으면 앱에 접속할 수 없다.**

## 처음 한 번
1. `.streamlit/secrets.toml` 이 있는지 확인한다(형식은 `.streamlit/secrets.toml.example`).
2. `start.bat` 을 더블클릭한다. 필요한 패키지를 설치하고 화면을 빌드한 뒤 브라우저가 열린다.
3. 자동 백업을 등록한다.
   ```powershell
   powershell -ExecutionPolicy Bypass -File ops\setup_backup_task.ps1
   ```

## 평소
- 실행: `start.bat`. 종료: 그 창을 닫거나 Ctrl+C.
- PC 를 켤 때 자동 실행: `Win+R` → `shell:startup` → 열린 폴더에 `start.bat` 의 바로가기를 넣는다.
- 새 구조나 빠진 정보 채우기: 단백질 화면의 **데이터 보완**. 중간에 끊겨도 다시 누르면 이어서 한다.

## 폰·다른 PC 에서 (나만)
1. 이 PC 와 폰에 Tailscale 을 설치하고 같은 계정으로 로그인한다.
2. 이 PC 에서 한 번만 실행하면 `https://<PC이름>.<tailnet>.ts.net` 주소가 나온다.
   ```powershell
   tailscale serve --bg 8060
   ```
   처음에는 HTTPS 를 켜라는 링크가 나올 수 있다. 해제는 `tailscale serve reset`.

`tailscale funnel` 은 쓰지 않는다. 비밀번호 없이 인터넷 전체에 공개된다.

## 다른 사람에게 공유
`secrets.toml` 의 `APP_PASSWORD` 를 DB 비밀번호와 다른 값으로 채우고, `start.bat` 창을 닫은 뒤 실행한다.
```powershell
powershell -ExecutionPolicy Bypass -File deploy\start_selfhost.ps1
```
나온 주소와 비밀번호를 알려준다. 주소는 실행할 때마다 바뀌고, 창을 닫으면 공유가 끝난다.
접속한 사람은 AI 기능(유료)과 삭제 기능도 쓸 수 있으니 믿을 수 있는 사람에게만 알려준다.

## 문제가 생겼을 때
| 증상 | 할 일 |
|---|---|
| "데이터베이스에 연결할 수 없습니다" | Supabase 대시보드에서 **Paused** 면 **Restore** 를 누른다. 정지는 약 7일 동안 접속이 없을 때 일어난다. |
| 백업이 되는지 확인 | `PDB_backups\last_run.log` 마지막 줄이 `[완료]` 인지 본다. 3일 넘게 백업이 없으면 앱 시작 창에도 표시된다. |
| 데이터가 사라졌거나 다른 DB 로 옮길 때 | **비어 있는** Postgres 에 복원한다. 아래 참고. |

```powershell
python -X utf8 -m ops.restore "$env:USERPROFILE\PDB_backups\pdb-날짜-시각" --url "postgresql://사용자:비밀번호@주소:5432/DB이름"
```
행 수와 내용이 백업과 모두 같을 때만 저장된다. 이미 자료가 있는 DB 에는 실행되지 않는다.
복원한 DB 를 쓰려면 `secrets.toml` 에 `DATABASE_URL` 을 추가한다. 업로드한 PDF 는 백업 폴더의 `storage` 에 있다.

연결 주소, 비밀번호, API 키는 채팅이나 GitHub 에 올리지 않는다.
