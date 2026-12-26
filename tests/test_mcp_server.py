"""Exercise the shared external-access boundary without real credentials or model calls."""
from argparse import Namespace
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from lumileaf import cli, mcp_server
from lumileaf.services import external_access as access, mcp_registration as registration


class ServerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = access.AccessStore(self.root)
        self.client = self.store.pair("Codex")
        self.key = self.store.key_path(self.client)
        env = patch.dict(os.environ, {access.ENV_FILE: str(self.key)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("LUMILEAF_TOKEN", None)
        prompt = patch.object(access, "prompt", return_value="deny")
        self.prompt = prompt.start()
        self.addCleanup(prompt.stop)

    def call(self, action="doctor", **args):
        return mcp_server.call(self.root, action, args, Event())

    def test_protocol_lifecycle(self):
        messages = [
            dict(id=1, method="tools/list"),
            dict(id=2, method="initialize", params=dict(protocolVersion="2025-06-18",
                 capabilities={}, clientInfo=dict(name="Codex", version="1"))),
            dict(method="notifications/initialized"),
            dict(id=3, method="tools/list"),
            dict(id=4, method="tools/call", params={"name": "lumileaf_install-skill"}),
            dict(id=5, method="ping"),
        ]
        source = BytesIO(b"bad json\n" + b"".join(json.dumps(dict(msg, jsonrpc="2.0")).encode() + b"\n"
                                                 for msg in messages))
        sink = BytesIO()
        mcp_server.serve(self.root, source, sink)
        bad, early, hello, listing, unknown, ping = map(json.loads, sink.getvalue().splitlines())
        self.assertEqual(bad["error"]["code"], -32700)
        self.assertIn("error", early)
        self.assertEqual(hello["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual({t["name"] for t in listing["result"]["tools"]},
                         {"lumileaf_" + k for k in access.REQUIRED})
        self.assertEqual(unknown["error"]["code"], -32602)
        self.assertEqual(ping["result"], {})
        self.assertEqual(self.store.history(), [])

    def test_no_identity_and_unpaired_cli(self):
        os.environ.pop(access.ENV_FILE)
        self.assertTrue(self.call()["isError"])
        self.prompt.assert_not_called()
        self.prompt.return_value = "once"
        self.assertEqual(cli.dispatch(Namespace(command="doctor"), self.root)["papers"], 0)
        self.assertFalse(self.prompt.call_args.args[0]["paired"])
        self.prompt.return_value = "always"
        with self.assertRaises(access.Denied):
            cli.dispatch(Namespace(command="doctor"), self.root)
        self.assertEqual(self.store.clients()[0]["rules"], {})

    def test_consent_once_always_and_separate_clients(self):
        self.prompt.side_effect = ["once", "deny", "always", "deny"]
        self.assertFalse(self.call()["isError"])
        self.assertTrue(self.call()["isError"])
        self.assertFalse(self.call()["isError"])
        self.assertFalse(self.call()["isError"])
        self.assertEqual(self.store.clients()[0]["rules"], {"catalog": "allow"})
        other = self.store.pair("Codex")
        os.environ[access.ENV_FILE] = str(self.store.key_path(other))
        self.assertTrue(self.call()["isError"])
        self.assertIn(other[:8], self.store.history()[0]["client"])
        self.assertEqual(self.prompt.call_count, 4)

    def test_revoke_invalidates_copied_token_and_in_flight_request(self):
        self.store.update(self.client, 0, {"catalog": "allow"})
        copy = self.key.read_text()
        def revoke(*args):
            self.store.revoke(self.client)
            return {"private": True}
        with patch.object(cli, "_perform", side_effect=revoke):
            result = self.call()
        self.assertTrue(result["isError"])
        self.assertNotIn("private", str(result))
        self.assertFalse(self.key.exists())
        os.environ["LUMILEAF_TOKEN"] = copy
        self.assertTrue(self.call()["isError"])
        self.prompt.assert_not_called()

    def test_gate_and_stale_consent(self):
        self.store.enable(False)
        self.assertTrue(self.call()["isError"])
        self.prompt.assert_not_called()
        self.store.enable(True)
        def change(*args):
            self.store.update(self.client, 0, {"catalog": "deny"})
            return "always"
        self.prompt.side_effect = change
        self.assertTrue(self.call()["isError"])
        self.assertTrue(self.call()["isError"])
        self.assertEqual(self.prompt.call_count, 1)
        self.assertEqual(self.store.clients()[0]["rules"], {"catalog": "deny"})

    def test_paid_requires_confirmation_and_both_scopes(self):
        paper = "a" * 64
        self.store.update(self.client, 0, {"text": "deny", "analyze": "allow", "research": "allow"})
        with patch.object(cli, "_perform") as perform:
            self.assertTrue(self.call("analyze", id=paper, use_model=True)["isError"])
            self.assertTrue(self.call("research", paper=[paper], question="private", use_model=True)["isError"])
            self.store.update(self.client, 1, {"text": "allow", "analyze": "allow"})
            for fields in ({}, {"use_model": False}, {"use_model": 1}, {"use_model": True, "client": "Codex"}):
                self.assertTrue(self.call("analyze", id=paper, **fields)["isError"])
            perform.assert_not_called()
        self.prompt.assert_not_called()
        self.assertNotIn("private", str(self.store.history()))

    def test_cancelled_call_and_usage_audit(self):
        self.store.update(self.client, 0, {"text": "allow", "analyze": "allow"})
        cancel = Event()
        cancel.set()
        def run(args, root, grant):
            grant.usage(dict(prompt_tokens=20, completion_tokens=5))
            grant.usage(dict(total_tokens=40))
            return {"report": "private"}
        with patch.object(cli, "_perform", side_effect=run) as perform:
            self.assertTrue(mcp_server.call(self.root, "doctor", {}, cancel)["isError"])
            perform.assert_not_called()
            self.assertFalse(self.call("analyze", id="b" * 64, use_model=True)["isError"])
        self.assertEqual(self.store.history()[0]["tokens"], 65)
        self.assertNotIn("private", str(self.store.history()))
        self.assertNotIn(self.key.read_text(), str(self.store.history()))

    def test_registration_does_not_overwrite_other_servers(self):
        config = registration.connection(self.store, self.client)
        self.assertNotIn(self.key.read_text(), json.dumps(config))
        with patch.object(registration.shutil, "which", return_value="codex"), \
                patch.object(registration.subprocess, "run") as invoke:
            invoke.return_value.stdout = json.dumps([dict(name="lumileaf", transport=config)])
            self.assertEqual(registration.register_codex(self.store), self.client)
            invoke.return_value.stdout = json.dumps([dict(name="lumileaf", transport={})])
            with self.assertRaises(ValueError):
                registration.register_codex(self.store)
            self.assertEqual(invoke.call_count, 2)
