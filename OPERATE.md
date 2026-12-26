# 운영 안내

기본 방식은 **Reflex Cloud 웹사이트**다. PC 를 꺼도 접속된다. 이 PC 에서 직접 실행하는 방법은 예비로 둔다.

```
[회사·집·폰 브라우저] → [Reflex Cloud 앱 (도쿄)] → [Supabase 무료 DB (서울)]
이 PC: 코드 수정·배포(deploy.bat) + 매일 12:30 자동 백업
```

AI 기능(논문 분석·대화·요약)은 Anthropic API 사용료가 든다. 구조·약물 조회는 무료다.

## 배포 (코드가 바뀌었을 때)
1. 최신 코드를 받는다: `git pull`
2. `deploy.bat` 을 더블클릭한다. 브라우저가 열리면 Reflex 에 로그인한다.
3. 앱 이름이 `pdb-builder`, 지역이 `nrt`(도쿄)인지 확인하고 진행한다. 끝에 나온 주소가 웹사이트 주소다.

`reflex deploy` 는 GitHub 가 아니라 **이 폴더의 파일**을 올린다. 1번을 빠뜨리면 옛 코드가 올라간다.
미국 지역(`sjc`)이 남아 있으면 Reflex 대시보드의 앱 → Settings → Regions 에서 도쿄를 확인한 뒤 제거한다.
지역이 두 곳이면 사용량도 두 배로 잡힌다.

## 끊기지 않게 쓰는 방법
**매일 쓸 때**
- 첫 접속이 느리거나 실패하면 1분쯤 기다렸다가 새로고침한다. 쉬던 서버가 깨어나는 중이다.
- 오래 자리를 비웠다가 돌아오면 새로고침부터 한다. 서버가 쉬었다 깨면 열어 둔 화면은 처음으로 돌아가지만, 저장된 자료는 그대로다.
- 새 단백질 수집, 데이터 보완, 논문 분석을 하는 동안에는 탭을 닫지 않는다. 수집이 끊기면 **데이터 보완**을 누르면 이어서 한다.
- 작업이 끝나면 탭을 닫는다. 열린 탭은 서버를 계속 켜 두어 무료 사용량을 쓴다.

**한 달에 한 번**
- Reflex 대시보드의 Usage → Cloud 에서 무료 사용량을 확인한다. 다 쓰면 앱이 멈출 수 있다.
  앱은 잠들지 않도록 40초마다 자기 자신을 호출한다. 사용량이 모자라면 앱의 환경변수에 `KEEP_WARM=0` 을 추가한다.
  대신 쉬었다가 첫 접속이 느려진다.
- `PDB_backups\last_run.log` 의 마지막 줄이 `[완료]` 인지 확인한다. 백업은 이 PC 가 켜져 있을 때만 실행된다.
  일주일 이상 PC 를 켜지 않고 웹사이트도 쓰지 않으면 Supabase 가 정지될 수 있다.

**유료로 바꾸면** 앱의 Settings → Scale → Persistent Machine 으로 서버를 항상 켜 둘 수 있다. 가장 확실하지만 무료가 아니다.

## 보안
웹사이트에는 비밀번호가 없다. 주소를 아는 사람은 누구나 자료를 삭제하고 유료 AI 기능을 쓸 수 있으니 주소를 공개하지 않는다.

---

# 예비: 이 PC 에서 실행
**이 방법은 PC 가 꺼지면 접속할 수 없다.**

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
| 웹사이트가 아예 열리지 않는다 | Reflex 대시보드에서 앱 상태와 Logs 를 확인한다. 멈춰 있으면 다시 시작하고, 앱이 없으면 `deploy.bat` 을 실행한다. |
| "데이터베이스에 연결할 수 없습니다" | Supabase 대시보드에서 **Paused** 면 **Restore** 를 누른다. 정지는 약 7일 동안 접속이 없을 때 일어난다. |
| 백업이 되는지 확인 | `PDB_backups\last_run.log` 마지막 줄이 `[완료]` 인지 본다. 3일 넘게 백업이 없으면 앱 시작 창에도 표시된다. |
| 데이터가 사라졌거나 다른 DB 로 옮길 때 | **비어 있는** Postgres 에 복원한다. 아래 참고. |

```powershell
python -X utf8 -m ops.restore "$env:USERPROFILE\PDB_backups\pdb-날짜-시각" --url "postgresql://사용자:비밀번호@주소:5432/DB이름"
```
행 수와 내용이 백업과 모두 같을 때만 저장된다. 이미 자료가 있는 DB 에는 실행되지 않는다.
복원한 DB 를 쓰려면 `secrets.toml` 에 `DATABASE_URL` 을 추가한다. 업로드한 PDF 는 백업 폴더의 `storage` 에 있다.

연결 주소, 비밀번호, API 키는 채팅이나 GitHub 에 올리지 않는다.
