# PDB database

단백질 이름을 검색하면 PDB 구조, KLIFS, 변이, 약물, 임상, 논문 정보를 모아 보여주는 웹 앱.
화면과 서버는 Reflex, 데이터베이스는 Supabase(Postgres)를 쓴다.

| 위치 | 내용 |
|---|---|
| `pdb_database/pdb_database.py` | 화면과 화면 동작 |
| `pdb_database/collectors/` | 외부 자료 수집(UniProt, PDB, KLIFS, ChEMBL 등). 전체 순서는 `pipeline.py` |
| `pdb_database/db/` | DB 연결, 조회·저장, 테이블 정의(`schema.sql`) |
| `pdb_database/ai/` | 논문 분석과 대화(Claude API) |
| `ops/` | 백업·복원, 이 PC 에서 실행 |
| `sequences/` | 단백질 서열 파일 |
| `tests/` | 자동 시험: `python -m unittest tests.test_logic` |

- 배포: `deploy.bat` (설정 `cloud.yml`)
- 이 PC 에서 실행: `start.bat`
- 운영과 끊김 방지: [docs/OPERATE.md](docs/OPERATE.md)
- 값의 출처와 계산 기준: [docs/DATA_PROVENANCE.md](docs/DATA_PROVENANCE.md)
