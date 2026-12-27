import json
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

from conftest import make_env
from agecs.canonical import canonical_json
from agecs.evidence.ingest import ingest_text
from agecs.ledger import verify_ledger
from agecs.mcax.records import export_ndjson, import_ndjson
from agecs.orchestration.state_machine import run_query
from agecs.validator import is_valid, load_schema

REPO = Path(__file__).resolve().parent.parent


class TestE2E(unittest.TestCase):
    def test_library_e2e(self):
        tmp, root, config, clock, conn, store = make_env()
        try:
            ingest_text(store, "The pendulum period depends on length "
                               "and gravitational acceleration.",
                        source_id="field-note-1")
            ingest_text(store, "Photosynthesis converts sunlight and "
                               "carbon dioxide in plant species.",
                        source_id="field-note-2")
            answer = run_query(conn, clock, config,
                               "What does the pendulum period depend on?")
            public = {k: v for k, v in answer.items()
                      if k not in ("inference_fallback",
                                   "committed_record_id")}
            self.assertTrue(is_valid(public, load_schema("answer")))
            self.assertFalse(answer["abstained"])
            self.assertTrue(answer["citations"])
            for citation in answer["citations"]:
                row = conn.execute("SELECT id FROM evidence WHERE id = ?",
                                   (citation["evidence_id"],)).fetchone()
                self.assertIsNotNone(row, citation)
            self.assertEqual(verify_ledger(conn), (True, None))
            exported = export_ndjson(store)
            for line in exported.splitlines():
                self.assertEqual(line, canonical_json(json.loads(line)))
            tmp2, root2, config2, clock2, conn2, store2 = make_env()
            try:
                import_ndjson(store2, exported)
                self.assertEqual(export_ndjson(store2), exported)
            finally:
                conn2.close()
                tmp2.cleanup()
        finally:
            conn.close()
            tmp.cleanup()

    def test_cli_e2e(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = str(Path(tmp) / "data")

            def run(*argv):
                return subprocess.run(
                    [sys.executable, "-m", "agecs", *argv],
                    cwd=REPO, capture_output=True, text=True, timeout=60)

            result = run("init", "--root", root, "--deterministic")
            self.assertEqual(result.returncode, 0, result.stderr)
            result = run("ingest-text", "--root", root, "--deterministic",
                         "--text", "Pendulum period depends on gravity.",
                         "--source-id", "note-1")
            self.assertEqual(result.returncode, 0, result.stderr)
            result = run("query", "--root", root, "--deterministic",
                         "--question", "pendulum period gravity", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            answer = json.loads(result.stdout)
            self.assertTrue(is_valid(answer, load_schema("answer")))
            self.assertFalse(answer["abstained"])
            result = run("verify-ledger", "--root", root, "--deterministic")
            self.assertEqual(result.returncode, 0, result.stderr)
            result = run("sync", "--root", root, "--deterministic")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("offline", result.stdout)
            result = run("query", "--root", root, "--deterministic",
                         "--question", "pendulum period",
                         "--model", "gemma-3-4b", "--json")
            self.assertEqual(result.returncode, 2)

    def test_server_read_endpoints(self):
        tmp, root, config, clock, conn, store = make_env()
        try:
            ingest_text(store, "Pendulum period depends on gravity.",
                        source_id="note-1")
            from agecs.server import make_server
            server = make_server(root, config, clock, port=0)
            port = server.server_address[1]
            import threading
            thread = threading.Thread(target=server.serve_forever,
                                      daemon=True)
            thread.start()
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/api/v1/health",
                        timeout=10) as resp:
                    health = json.loads(resp.read())
                self.assertEqual(health["status"], "ok")
                self.assertFalse(health["writes_enabled"])
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/v1/memory/search",
                    data=json.dumps({"query": "pendulum period"}).encode(),
                    headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(request, timeout=10) as resp:
                    search = json.loads(resp.read())
                self.assertTrue(search["results"])
                # Writes are refused in read-only mode.
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/v1/memory/records",
                    data=json.dumps({"content": "x"}).encode(),
                    headers={"Content-Type": "application/json"})
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(request, timeout=10)
                self.assertEqual(ctx.exception.code, 403)
            finally:
                server.shutdown()
                server.server_close()
        finally:
            conn.close()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
