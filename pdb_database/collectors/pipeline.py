# collectors/pipeline.py
# 단백질 수집 파이프라인 (서비스 계층 — UI 비종속).
# UniProt → PDB 구조 → 복합체 → mutation → KLIFS 순으로 수집/저장한다.
#
# 각 단계는 성공한 구조에만 완료 표시를 남긴다. 외부 서버 장애나 앱 종료로 끊기면
# 같은 단백질을 다시 수집할 때 남은 부분만 이어서 처리한다.
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Optional

from pdb_database.collectors.complexes import process_complex
from pdb_database.config import MAX_WORKERS, RCSB_ENTRY_API
from pdb_database.db.database import (
    ensure_collect_schema,
    get_pending_structures,
    get_structures_by_uniprot,
    save_last_selected_protein,
)
from pdb_database.collectors.klifs import KlifsUnavailable, fetch_klifs_for_structures
from pdb_database.collectors.mutations import analyze_mutations
from pdb_database.collectors.pdb import fetch_all_structures
from pdb_database.collectors.uniprot import fetch_protein
from pdb_database.utils import api_call_strict, create_cached_session

ProgressFn = Callable[[str, int, int], None]


def _run_each(ids: list[str], work: Callable[[str], None], report: Callable[[int, int], None]) -> int:
    """구조별 작업을 병렬 실행. 실패 건수를 반환(실패분은 완료 표시가 없어 다음에 재시도됨)."""
    failed = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futs = {ex.submit(work, sid): sid for sid in ids}
        for n, f in enumerate(as_completed(futs), 1):
            try:
                f.result()
            except Exception as e:
                failed += 1
                print(f"[WARN] {futs[f]} 수집 실패(다음에 재시도): {e}")
            report(n, len(ids))
    return failed


def collect_protein(query: str, progress: Optional[ProgressFn] = None) -> dict:
    """
    검색어로 전체 수집 파이프라인을 실행한다 (증분 — 끝난 단계는 건너뜀).

    Returns:
        성공: {"uniprot_id", "gene_name", "sequence_length", "n_pdb", "n_new", "failed", "message"}
              failed: 이번에 끝내지 못한 항목 {"structures", "complex", "mutations", "klifs"} (0 이면 생략)
        실패: {"error": str}
    """
    def _p(stage: str, cur: int = 0, tot: int = 0):
        if progress:
            try:
                progress(stage, cur, tot)
            except Exception:
                pass

    ensure_collect_schema()
    session = create_cached_session()

    _p("UniProt 단백질 정보 수집 중")
    protein_data, pdb_ids, message = fetch_protein(query, session=session)
    if not protein_data:
        return {"error": message or "단백질을 찾을 수 없습니다."}
    uid = protein_data["uniprot_id"]
    failed: dict[str, int] = {}

    collected, failed["structures"] = fetch_all_structures(
        pdb_ids, uid, progress_callback=lambda cur, tot: _p("PDB 구조 수집 중", cur, tot))

    pending = get_pending_structures(uid)

    def _complex(sid: str):
        s = create_cached_session()    # 스레드별 세션
        entry = api_call_strict(f"{RCSB_ENTRY_API}/{sid}", session=s)
        if entry:
            process_complex(sid, uid, entry, session=s)

    failed["complex"] = _run_each(pending["complex"], _complex,
                                  lambda c, t: _p("리간드·파트너 정보 수집 중", c, t))
    failed["mutations"] = _run_each(pending["mutations"],
                                    lambda sid: analyze_mutations(sid, uid, create_cached_session()),
                                    lambda c, t: _p("변이 분석 중", c, t))

    if pending["klifs"]:
        _p("KLIFS 키나아제 정보 수집 중")
        todo = set(pending["klifs"])
        try:
            fetch_klifs_for_structures([s for s in get_structures_by_uniprot(uid) if s["structure_id"] in todo])
        except KlifsUnavailable as e:
            print(f"[WARN] {e}")
            failed["klifs"] = len(todo)

    save_last_selected_protein(uid)
    return {
        "uniprot_id": uid,
        "gene_name": protein_data.get("gene_name", ""),
        "sequence_length": protein_data.get("sequence_length", 0),
        "n_pdb": len(pdb_ids),
        "n_new": len(collected),
        "failed": {k: v for k, v in failed.items() if v},
        "message": message or "",
    }
