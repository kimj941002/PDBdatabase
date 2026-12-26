"""DB·네트워크 없이 도는 테스트:  python -X utf8 -m unittest tests.test_logic"""
import asyncio
import unittest
from unittest import mock

from pdb_database import access_gate
from pdb_database.collectors import klifs as klifs_fetcher
from pdb_database.collectors import mutations as mutation_analyzer
from pdb_database.ai import paper_pipeline
from pdb_database import utils
from pdb_database.collectors.complexes import parse_branched_linkage
from ops.restore import read_pg_csv
from pdb_database.collectors.uniprot import ACCESSION_RE, normalize_gene_name


class Resp:
    def __init__(self, status, data):
        self.status_code, self._d = status, data

    def json(self):
        return self._d


class Collect(unittest.TestCase):
    def test_mutation_position_survives_classification(self):
        found = mutation_analyzer.compare_sequences("MKV", "MAV", {1: 1, 2: 2, 3: 3})
        self.assertEqual(mutation_analyzer.classify_mutations(found, "K2A"),
                         [{"mutation": "K2A", "position": 2, "type": "engineered"}])

    def test_klifs_unregistered_vs_outage(self):
        with mock.patch.object(klifs_fetcher.requests, "get",
                               return_value=Resp(400, [400, "KLIFS error: An unknown PDB-code was provided"])):
            self.assertEqual(klifs_fetcher.fetch_klifs(["1TUP"]), [])
        with mock.patch.object(klifs_fetcher.requests, "get", return_value=Resp(503, {})), \
                mock.patch.object(klifs_fetcher.time, "sleep"), \
                mock.patch.object(klifs_fetcher, "insert_klifs_structures_bulk") as save:
            with self.assertRaises(klifs_fetcher.KlifsUnavailable):
                klifs_fetcher.fetch_klifs_for_structures([{"structure_id": "4HJO"}])
            save.assert_not_called()

    def test_strict_api_distinguishes_404_from_outage(self):
        s = mock.Mock()
        s.get.return_value = Resp(404, None)
        self.assertIsNone(utils.api_call_strict("http://x", session=s))
        s.get.return_value = Resp(500, None)
        with mock.patch.object(utils.time, "sleep"), self.assertRaises(utils.ApiUnavailable):
            utils.api_call_strict("http://x", session=s)

    def test_glycan_linkage_uses_author_numbering(self):
        entry = {"polymer_entities": [{"polymer_entity_instances": [{
                    "rcsb_polymer_entity_instance_container_identifiers": {
                        "asym_id": "A", "auth_asym_id": "X", "auth_to_entity_poly_seq_mapping": ["10", "11", "12"]}}]}],
                 "branched_entities": [{"branched_entity_instances": [{
                    "rcsb_branched_entity_instance_container_identifiers": {"auth_asym_id": "C"},
                    "rcsb_branched_struct_conn": [
                        {"connect_partner": {"label_asym_id": "C", "label_comp_id": "NAG", "label_seq_id": None}},
                        {"connect_partner": {"label_asym_id": "A", "label_comp_id": "ASN", "label_seq_id": 2}}]}]}]}
        self.assertEqual(parse_branched_linkage(entry),
                         {"C": {"linked_chain": "X", "linked_position": 11, "linked_residue": "ASN"}})

    def test_rcsb_field_spelling_change(self):
        """RCSB 가 항목 표기를 바꿔도 DOI·pH·공간군이 비지 않는다."""
        from pdb_database.collectors.pdb import extract_crystal_info, extract_doi_and_date
        for doi, ph, sg in (("pdbx_database_id_doi", "p_h", "space_group_name_hm"),
                            ("pdbx_database_id_DOI", "pH", "space_group_name_H_M")):
            entry = {"citation": [{doi: "10.1/x"}], "exptl_crystal_grow": [{ph: 7.5}], "symmetry": {sg: "C 1 2 1"}}
            self.assertEqual(extract_doi_and_date(entry)[0], "10.1/x")
            info = extract_crystal_info(entry, "X-RAY DIFFRACTION")
            self.assertEqual((info["crystal_ph"], info["space_group"]), (7.5, "C 1 2 1"))

    def test_partial_chembl_download_is_an_error(self):
        """일부만 받은 활성 데이터를 '수집 완료'로 저장하지 않는다."""
        from pdb_database.collectors import chembl
        pages = [{"activities": [{"a": 1}], "page_meta": {"total_count": 3}}, None]
        with mock.patch.object(chembl, "api_call_strict", side_effect=pages), \
                mock.patch.object(chembl.time, "sleep"), self.assertRaises(chembl.ApiUnavailable):
            chembl.fetch_activities("X")

    def test_names(self):
        self.assertTrue(ACCESSION_RE.fullmatch("P08581"))
        self.assertFalse(ACCESSION_RE.fullmatch("CDK2"))
        self.assertEqual(normalize_gene_name("cMET")[0], "MET")


class Analysis(unittest.TestCase):
    def test_bad_llm_output_is_error_not_blank_result(self):
        for raw, stop in (("죄송합니다", ""), ('{"topic": "a', ""), ("{}", ""), ('{"topic":"a"}', "max_tokens")):
            self.assertIn("error", paper_pipeline.parse_conditions(raw, stop), raw)
        ok = paper_pipeline.parse_conditions('```json\n{"topic":"T"}\n```')["conditions"]
        self.assertEqual((ok["topic"], ok["assay"]), ("T", "정보 없음"))


class Backup(unittest.TestCase):
    def test_csv_null_vs_empty(self):
        self.assertEqual(list(read_pg_csv('a,b\n1,\n,""\n"x""y,\nz",2\n')),
                         [["a", "b"], ["1", None], [None, ""], ['x"y,\nz', "2"]])


class Gate(unittest.TestCase):
    def call(self, scope, body=b""):
        sent, reached = [], []

        async def app(*_):
            reached.append(True)

        async def receive():
            return {"type": "http.request", "body": body}

        async def send(m):
            sent.append(m)
        with mock.patch.object(access_gate.asyncio, "sleep", new=mock.AsyncMock()):
            asyncio.run(self.gate(app)(scope, receive, send))
        return sent, bool(reached)

    def gate(self, app):
        self._g = getattr(self, "_g", None) or access_gate.PasswordGate(app, "비밀-pw")
        self._g.app = app
        return self._g

    @staticmethod
    def http(path="/", method="GET", cookie=""):
        return {"type": "http", "path": path, "method": method,
                "headers": [(b"accept", b"text/html"), (b"cookie", cookie.encode())]}

    def test_blocks_everything_without_login(self):
        for sc in (self.http(), self.http("/_upload/3CCN.pdf"), {"type": "websocket", "path": "/_event", "headers": []}):
            self.assertFalse(self.call(sc)[1], sc["path"])
        self.assertFalse(self.call(self.http(cookie="pdb_gate=9999999999.abc"))[1])
        self.assertFalse(self.call(self.http(cookie="pdb_gate=²³.é"))[1])

    def test_login_flow(self):
        from urllib.parse import urlencode
        sent, _ = self.call(self.http("/_gate", "POST"), urlencode({"password": "wrong"}).encode())
        self.assertEqual(sent[0]["status"], 401)
        sent, _ = self.call(self.http("/_gate", "POST"), urlencode({"password": "비밀-pw"}).encode())
        self.assertEqual(sent[0]["status"], 303)
        cookie = dict(sent[0]["headers"])[b"set-cookie"].decode().split(";")[0]
        self.assertTrue(self.call(self.http(cookie=cookie))[1])
        ws = {"type": "websocket", "path": "/_event", "headers": [(b"cookie", cookie.encode())]}
        self.assertTrue(self.call(ws)[1])

    def test_lockout(self):
        for _ in range(20):
            self.call(self.http("/_gate", "POST"), b"password=x")
        self.assertEqual(self.call(self.http("/_gate", "POST"), b"password=x")[0][0]["status"], 429)

    def test_public_without_password_refuses_to_start(self):
        with mock.patch.dict("os.environ", {"PDB_SHARE": "1"}), \
                mock.patch("pdb_database.db.connection._load_secrets", return_value={"APP_PASSWORD": ""}):
            with self.assertRaises(RuntimeError):
                access_gate.required_password()

    def test_cloud_deploy_is_not_blocked(self):
        app = object()
        with mock.patch.dict("os.environ", {"PDB_LOCAL_SERVE": "", "PDB_SHARE": ""}):
            self.assertIs(access_gate.protect(app), app)
        with mock.patch.dict("os.environ", {"PDB_LOCAL_SERVE": "1", "PDB_SHARE": ""}):
            self.assertIsInstance(access_gate.protect(app), access_gate.LocalOnly)


class MutationMapping(unittest.TestCase):
    """결실이 있거나 단백질이 여러 조각으로 나뉜 구조에서 가짜 변이가 생기지 않아야 한다."""
    WT = "MKTAYIAKQRQISFVKSHFSRQLEERLGLIEVQAPILSRVGDGTQDNLSGAEKAVQ"

    def test_deletion_does_not_shift(self):
        from pdb_database.collectors import mutations as M
        pdb = self.WT[:20] + self.WT[23:40] + "A" + self.WT[41:]     # 21~23 결실 + 41번 치환
        seg = [{"entity_id": "1", "pdb_start": 1, "pdb_end": len(pdb), "unp_start": 1, "unp_end": len(self.WT)}]
        got = M.compare_sequences(self.WT, pdb, M.build_pdb_to_unp_map(seg, pdb, self.WT))
        self.assertEqual([m["mutation"] for m in got], [f"{self.WT[40]}41A"])

    def test_same_length_segment_is_one_to_one(self):
        from pdb_database.collectors import mutations as M
        seg = [{"entity_id": "1", "pdb_start": 3, "pdb_end": 5, "unp_start": 10, "unp_end": 12}]
        self.assertEqual(M.build_pdb_to_unp_map(seg, "GGQIS", self.WT), {3: 10, 4: 11, 5: 12})


if __name__ == "__main__":
    unittest.main()
