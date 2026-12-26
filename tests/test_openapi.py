"""GET tools use real request construction with isolated transport and credentials."""
from dataclasses import asdict, replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from lumileaf.services.identity import KEYRING_SERVICE
from lumileaf.research_agent import capabilities as cap, openapi_client as client, openapi_tools as api
from lumileaf.research_agent.operations import RunLimit
from lumileaf.research_agent.policy import Allowance, resolve
from lumileaf.research_agent.service import prepare_run
from lumileaf.research_agent.workflow import execute

SAMPLE = Path(__file__).resolve().parents[1] / "docs/research_agent/crossref-get.yaml"


def sample():
    return api.make_entry(*api.parse_document(SAMPLE.read_bytes())[0][0])


class OpenAPITests(unittest.TestCase):
    def test_document_selects_get_and_resolves_relative_server_and_reference(self):
        doc = json.loads(api.export_document(sample()))
        doc["servers"] = [{"url": "/v1"}]
        op = doc["paths"]["/works"]["get"]
        doc["components"] = {"parameters": {"title": op["parameters"][0]}}
        op["parameters"][0] = {"$ref": "#/components/parameters/title"}
        doc["paths"].update({"/post": {"post": {}}, "/body": {"get": {"requestBody": {}}},
                             "/bad": {"get": {"parameters": [{"$ref": "https://example.org/param"}]}},
                             "/loop": {"$ref": "#/paths/~1loop"},
                             "/bad-header": {"get": {"parameters": [{"in": "header", "name": "Host"}]}}})
        operations, skipped = api.parse_document(json.dumps(doc), "https://example.org/spec.json")
        self.assertEqual((len(operations), len(skipped)), (1, 5))
        entry = api.make_entry(*operations[0])
        self.assertEqual(entry.address, "https://example.org/v1/works")
        self.assertTrue(entry.operation["params"][0]["required"])
        self.assertFalse(entry.default)
        for yaml in (False, True):
            self.assertEqual(api.parse_document(api.export_document(entry, yaml))[0], operations)

    def test_refuses_malformed_or_unsupported_inputs(self):
        for value in (b"!!!", b'{"swagger":"2.0","paths":{}}', b"bad: &var foo\nother: *var",
                      b"x" * (api.MAX_BYTES + 1), b"\xff"):
            with self.assertRaises(api.ToolError):
                api.parse_document(value)
        for url in ("http://example.org", "https://a@b", "https://host/?token=secret",
                    "https://a:8000", "https://a/#x", "https://a/../x", "https://a/\r"):
            with self.assertRaises(api.ToolError):
                api.manual(url, "", "JSON", {})
        for name in ("Host", "X-HTTP-Method-Override", "Cookie"):
            with self.assertRaises(api.ToolError):
                api.manual("https://example.org", "", "JSON", dict(type="apiKey", name=name, **{"in": "header"}))

    def test_only_declared_parameters_and_safe_paths(self):
        spec = api.manual("https://example.org/v1/{id}", "q", "text", {})
        self.assertEqual(api.request_parts(spec, {"id": "a b", "q": "a&b"}),
                         ("https://example.org/v1/a%20b", {"q": "a&b"}))
        for values in ({"id": "../x"}, {"id": ".."}, {"id": "a%2fb"}, {"id": "a", "extra": 1}, {}):
            with self.assertRaises(api.ToolError):
                api.request_parts(spec, values)
        for rows in ("a", 0, 11, True, {}, ["b"]):
            with self.assertRaises(api.ToolError):
                api.request_parts(sample().operation, {"rows": rows, "query.title": "a"})

    def test_credentials_scoped_and_redacted_for_all_supported_schemes(self):
        for auth in ({"type": "bearer"}, {"type": "apiKey", "in": "header", "name": "X-Key"},
                     {"type": "apiKey", "in": "query", "name": "api_key"}):
            spec = api.manual("https://example.org/books", "q", "json", auth)
            entry = api.make_entry("Books", "book search", spec)
            secret = "private+123"
            with patch.object(client, "keyring") as ring, patch.object(client, "_PublicConnection") as conn:
                client.credential(entry, secret)
                ring.set_password.assert_called_once_with(KEYRING_SERVICE, client.account(entry), secret)
                ring.get_password.return_value = secret
                response = conn.return_value.getresponse.return_value.__enter__.return_value
                response.status = 200
                response.getheader.return_value = "identity"
                response.read1.side_effect = [b'{"echo":"private+123 private%2B123"}', b""]
                result = client.invoke(entry, {"q": "title&x=0"})
                args, kwargs = conn.return_value.request.call_args
                self.assertEqual(args[0], "GET")
                self.assertIn("q=title%26x%3D0", args[1])
                if auth.get("in") == "query":
                    self.assertIn("&api_key=private%2B123", args[1])
                else:
                    self.assertIn(secret, kwargs["headers"][auth.get("name", "Authorization")])
                self.assertNotIn("private", str(result))
                self.assertEqual(result["url"], entry.address)
                self.assertNotEqual(client.account(entry), client.account(replace(entry, address="https://other.org")))
                for yaml in (False, True):
                    doc = api.export_document(entry, yaml)
                    self.assertNotIn(secret, doc)
                    self.assertEqual(api.parse_document(doc)[0][0][2], spec)
                ring.get_password.return_value = ""
                with self.assertRaises(api.ToolError):
                    client.invoke(entry, {})
                conn.assert_called_once()

    def test_public_only_no_redirects_or_oversized_body(self):
        with patch.object(client.socket, "getaddrinfo") as dns, patch.object(client.socket, "create_connection") as connect:
            for addr in ("127.0.0.1", "10.0.0.1", "::1", "169.254.169.254", "::ffff:127.0.0.1"):
                dns.return_value = [(0, 0, 0, "", (v, 443)) for v in ("1.1.1.1", addr)]
                with self.assertRaises(api.ToolError):
                    client.online_document("https://example.org/one")
            connect.assert_not_called()
        with patch.object(client, "_PublicConnection") as conn:
            response = conn.return_value.getresponse.return_value.__enter__.return_value
            response.getheader.return_value = "identity"
            response.status = 302
            with self.assertRaisesRegex(api.ToolError, "重定向"):
                client.online_document("https://example.org/two")
            response.read1.assert_not_called()
            response.status = 200
            response.read1.return_value = b"x" * (api.MAX_BYTES + 1)
            with self.assertRaisesRegex(api.ToolError, "2 MiB"):
                client.online_document("https://example.org/three")


class OpenAPIRunTests(unittest.TestCase):
    def setUp(self):
        self.entry = sample()
        key = self.entry.id
        self.data = {"custom": {key: asdict(self.entry)}, "layers": {"global": {key: {"enabled": True}}}}
        self.settings = cap.runtime_settings(self.data, "p")
        self.limit = RunLimit()
        self.limit.capabilities = self.settings
        self.policy = cap.authorize_run(self.settings, resolve({"tools": ["openapi"]}), [], False, True, lambda _: True)
        self.request = {"id": key, "params": {"query.title": "Transformers"}}

    def test_inactive_or_unapproved_cannot_dispatch(self):
        for web, allow, ceiling in ((False, True, {}), (True, False, {}), (True, True, {"get_tools": []})):
            policy = cap.authorize_run(self.settings, resolve(ceiling), [], False, web, lambda _: allow)
            self.assertNotIn("openapi", policy["tools"])
            self.assertFalse(client.available(dict(web_search=True, policy=policy), self.settings))
        legacy = replace(self.entry, operation=None)
        self.assertFalse(cap.effective(legacy, [self.data["layers"]["global"]])["enabled"])
        self.data["custom"][legacy.id] = asdict(legacy)
        self.assertFalse(cap.runtime_settings(self.data, "p")["get_tools"])

    def test_guard_stops_on_edit(self):
        with TemporaryDirectory() as root:
            cap.save_profiles(root, self.data)
            guard = cap.live_guard(root, "p", {}, self.settings, lambda: True)
            self.assertTrue(guard())
            self.data["custom"][self.entry.id]["description"] = "changed"
            cap.save_profiles(root, self.data)
            self.assertFalse(guard())

    def test_dispatch_deduplication_and_question_boundary(self):
        self.limit.allowance = Allowance(self.policy, {})
        run = dict(workflow={"openapi": self.request}, policy=self.policy, web_search=True, question="title")
        with patch.object(client, "invoke", return_value=dict(url=self.entry.address, text="books")) as invoke:
            self.assertEqual(client.retrieve(run, self.settings, self.limit, Mock()), [])
            invoke.assert_not_called()
            run["question"] = "Find Transformers"
            for _ in range(2):
                self.assertTrue(client.retrieve(run, self.settings, self.limit, Mock()))
            invoke.assert_called_once()
            self.assertEqual(self.limit.allowance.snapshot()["searches"], 1)

    def test_research_end_to_end_with_isolated_model_and_network(self):
        run = prepare_run(dict(id="p"), [], "查询 Transformers", {"model": "test"}, web_search=True, policy=self.policy)
        responses = iter(['@ACT {"action":"lookup"}', json.dumps({"source": "web", "openapi": self.request}), '答案【E1】'])
        send = Mock()
        with patch.object(client, "invoke", return_value=dict(url=self.entry.address, text="book info")) as invoke, \
                patch("lumileaf.research_agent.workflow.search_web", self.fail):
            status, answer = execute(run, [], {"model": "test"}, "", "dark", self.limit, send,
                                     model=lambda *args, **kwargs: next(responses), academic=self.fail)
        invoke.assert_called_once_with(self.entry, self.request["params"], self.limit.before_dispatch)
        self.assertEqual(status, "已完成")
        self.assertIn("【E1】", answer)
        self.assertIn("book info", str(send.call_args_list))
