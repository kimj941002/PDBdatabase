# collectors/klifs.py
# KLIFS (Kinase-Ligand Interaction Fingerprints and Structures) API를 통해
# 키나아제 구조 정보를 수집합니다.
# 비키나아제 단백질의 경우 데이터가 없으므로 graceful skip 처리됩니다.
#
# API 문서: https://klifs.net/swagger/
# 엔드포인트: GET https://klifs.net/api/structures/pdb_complexes?pdb-codes={pdb_id}

from __future__ import annotations

import time

import requests

from pdb_database.db.database import insert_klifs_structures_bulk

KLIFS_URL     = "https://klifs.net/api/structures_pdb_list"
KLIFS_TIMEOUT = 20  # seconds
BATCH         = 40  # 한 번에 조회할 PDB 수


class KlifsUnavailable(RuntimeError):
    """KLIFS 장애 — '미등록(비키나아제)'과 구분한다."""


def fetch_klifs(pdb_ids: list[str]) -> list[dict]:
    """여러 PDB 를 한 번에 조회. 등록된 것만 돌아온다. 장애면 KlifsUnavailable."""
    err = ""
    for attempt in range(3):
        try:
            resp = requests.get(KLIFS_URL, params={"pdb-codes": ",".join(pdb_ids)}, timeout=KLIFS_TIMEOUT)
            data = resp.json()
            if resp.status_code == 200 and isinstance(data, list):
                return data
            # 전부 미등록이면 400 + [400, "KLIFS error: An unknown PDB-code was provided"]
            if resp.status_code == 400 and "unknown PDB-code" in str(data):
                return []
            err = f"HTTP {resp.status_code}"
        except (requests.RequestException, ValueError) as e:
            err = type(e).__name__
        time.sleep(2 * (attempt + 1))
    raise KlifsUnavailable(f"KLIFS 응답 없음 ({err})")


def _pick(entries: list[dict], chain: str | None) -> dict:
    """타겟 체인과 일치하는 항목 우선, 없으면 첫 번째."""
    for e in entries:
        if chain and (e.get("chain") or "").upper() == chain.upper():
            return e
    return entries[0]


def fetch_klifs_for_structures(structures: list[dict]) -> int:
    """
    structures(structure_id, chain_id)의 KLIFS 정보를 묶어서 수집·저장한다.
    미등록이 '확인된' 구조만 빈 행(sentinel)으로 남기고, 장애 때는 아무것도 저장하지 않아
    다음 수집에서 다시 시도된다.

    Returns: KLIFS 에 등록된 구조 수
    """
    found = 0
    for i in range(0, len(structures), BATCH):
        batch = structures[i:i + BATCH]
        by_pdb: dict[str, list[dict]] = {}
        for e in fetch_klifs([s["structure_id"] for s in batch]):
            by_pdb.setdefault((e.get("pdb") or "").upper(), []).append(e)
        rows = []
        for s in batch:
            hit = by_pdb.get(s["structure_id"].upper())
            e = _pick(hit, s.get("chain_id")) if hit else {}
            found += bool(hit)
            rows.append({"structure_id": s["structure_id"], "dfg": e.get("DFG"), "ac_helix": e.get("aC_helix")})
        insert_klifs_structures_bulk(rows)
    return found
