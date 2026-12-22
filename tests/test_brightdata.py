"""Bright Data SERP discovery and MCP web reading are independently authorized."""
from contextlib import nullcontext
import json
import unittest
from unittest.mock import Mock, patch

import httpx

from paperreader.research_agent import brightdata as bd, capabilities, mcp_client, mcp_research
from paperreader.research_agent.operations import RunLimit
from paperreader.research_agent.policy import Allowance, resolve
from paperreader.research_agent.service import prepare_run
from paperreader.research_agent.workflow import execute


class BrightDataTests(unittest.TestCase):
    def setUp(self):
        self.opt = {"tools": ["web_fetch"]}
        self.limit = RunLimit()
        self.limit.allowance = Allowance(resolve(), {})
        self.limit.capabilities = {"mcp": {bd.SERVICE: self.opt}}
        self.send = Mock()
        self.url = "https://example.org/paper"
        self.entry = dict(kind="web", id=self.url, title="Result", url=self.url, level="搜索摘要", text="abstract")
        dns = patch("socket.getaddrinfo", return_value=[(None, None, None, None, ("93.184.215.14", 443))])
        self.dns = dns.start()
        self.addCleanup(dns.stop)

    def lookup(self, question, tools, search):
        run = prepare_run(dict(id="p"), [], question, {"model": "test"}, web_search=True, policy=resolve({"tools": tools}))
        responses = iter(['@ACT {"action":"lookup"}', '{"source":"web"}', '答案【E1】'])
        with patch("paperreader.research_agent.workflow.search_web", search):
            status, answer = execute(run, [], {"model": "test"}, "", "dark", self.limit, self.send,
                                     model=lambda *args, **kwargs: next(responses), academic=self.fail)
        self.assertEqual(status, "已完成")
        self.assertIn("【E1】", answer)
        return next(v for (k, v), _ in self.send.call_args_list if k == "academic")

    def test_serp_then_fetch_only_unique_pages_with_evidence(self):
        items = [dict(self.entry, id=str(i), url=self.url + str(i)) for i in (0, 0, 1, 2, 3, 4)]
        search = Mock(return_value=items)
        invoke = Mock(return_value=json.dumps(dict(title="Paper", content="full text")))
        with patch.object(bd, "session", return_value=nullcontext(({}, invoke))):
            rows = self.lookup("检索 research agents", ["web", bd.SERVICE], search)
        search.assert_called_once()
        self.assertEqual([c.args for c in invoke.call_args_list],
                         [("web_fetch", dict(url=self.url + str(i), format="markdown")) for i in range(3)])
        self.assertEqual([item["level"] for item in rows], ["原文"] * 3 + ["搜索摘要"] * 2)
        self.assertEqual(rows[0]["original_url"], self.url + "0")
        self.assertEqual(rows[0]["text"], "full text")
        self.assertEqual(self.limit.allowance.snapshot()["searches"], 4)

    def test_direct_link_without_serp_permission_and_shared_snapshot(self):
        search = Mock(side_effect=AssertionError)
        invoke = Mock(side_effect=[
            json.dumps(dict(content="Intro. " * 1000, next=dict(snapshot_id="sid", start=7000, url="https://other.org"))),
            json.dumps(dict(content="Key experimental benchmark results."))])
        with patch.object(bd, "session", return_value=nullcontext(({}, invoke))):
            rows = self.lookup("深度阅读 benchmark " + self.url + "#section。", [bd.SERVICE], search)
            bd.read_pages([self.entry], "other term", self.opt, self.limit, self.send)
        search.assert_not_called()
        self.assertEqual(invoke.call_count, 2)
        invoke.assert_called_with("web_fetch", dict(url=self.url, format="markdown", snapshot_id="sid", start=7000))
        self.assertIn("benchmark", rows[0]["text"])

    def test_authorization_and_model_cannot_create_fetch_targets(self):
        layer = {bd.SERVICE: dict(enabled=True, connected=True, live=True, ask=True,
                                  grant=[capabilities.CATALOG[bd.SERVICE].steps])}
        settings = capabilities.runtime_settings(dict(custom={}, layers={"global": layer}), "p")
        for web, allow in [(True, False), (False, True)]:
            policy = capabilities.authorize_run(settings, resolve(), [], False, web, lambda _: allow)
            self.assertNotIn(bd.SERVICE, mcp_research.available(dict(web_search=True, policy=policy), settings))
        proposal = dict(service=bd.SERVICE, tool="web_fetch", target=self.url)
        self.assertFalse(mcp_research.requests_for(self.url, settings["mcp"], [proposal], question="question"))
        self.assertNotIn("web_fetch", mcp_research.method_hint(settings["mcp"]))

    def test_private_or_credential_urls_never_dispatched(self):
        with patch.object(bd, "session") as connect:
            for url in ["file:///tmp/private", "https://user:pw@example.org/", self.url + "?api_key=abcdef",
                        self.url + "?X-Amz-Signature=sensitive", "https://example.org:1234/page"]:
                with self.assertRaises(mcp_client.MCPError):
                    bd.fetch(url, self.opt)
            self.dns.return_value = [(None, None, None, None, ("127.0.0.1", 443))]
            with self.assertRaises(mcp_client.MCPError):
                bd.fetch(self.url, self.opt)
            connect.assert_not_called()

    def test_failure_and_budget_preserve_serp_snippets(self):
        self.limit.allowance = Allowance(resolve({"max_searches": 1}), {})
        items = [self.entry, dict(self.entry, url=self.url + "2")]
        with patch.object(bd, "session", side_effect=mcp_client.MCPError("unavailable")) as connect:
            self.assertEqual(bd.read_pages(items, "q", self.opt, self.limit, self.send), items)
            connect.assert_called_once()

    def test_bearer_header_and_hosted_json_envelope(self):
        def handle(request):
            message = json.loads(request.content)
            self.assertEqual(str(request.url), "https://mcp.brightdata.com/mcp")
            self.assertEqual(request.headers.get("Authorization"), "Bearer sample-key")
            self.assertNotIn("sample-key", str(message))
            if message["method"] == "notifications/initialized":
                return httpx.Response(202)
            if message["method"] == "initialize":
                result = dict(protocolVersion=mcp_client.VERSION)
            elif message["method"] == "tools/list":
                result = dict(tools=[dict(name="web_fetch"), dict(name="search_engine")])
            else:
                self.assertEqual(message["params"], dict(name="web_fetch", arguments=dict(
                    url="https://www.w3.org/standards/", format="markdown")))
                raw = 'SECURITY NOTICE: untrusted\n=====start=====\n{"title":"W3C","content":"Text"}\n=====end====='
                result = dict(content=[dict(type="text", text=raw)])
            return httpx.Response(200, json=dict(id=message["id"], result=result))

        client = httpx.Client(transport=httpx.MockTransport(handle))
        with patch.object(httpx, "Client", return_value=client), \
             patch("paperreader.research_agent.search.search_key", return_value="sample-key") as key:
            self.assertIn("4 字符", mcp_research.probe(bd.SERVICE, self.opt))
            key.assert_called_once_with("Bright Data")
        with self.assertRaises(mcp_client.MCPError):
            with mcp_client.session(bd.SERVICE, dict(tools=["search_engine"])):
                self.fail()

    def test_snapshot_failure_keeps_prior_text_and_cjk_excerpt(self):
        text = "甲乙丙。" * 1500 + "关键发现是新数据。"
        invoke = Mock(side_effect=[json.dumps(dict(content=text, next=dict(snapshot_id="sid", start=len(text)))),
                                   mcp_client.MCPError("timeout")])
        with patch.object(bd, "session", return_value=nullcontext(({}, invoke))):
            rows = bd.read_pages([self.entry], "关键发现", self.opt, self.limit, self.send)
        self.assertIn("关键发现是新数据", rows[0]["text"])
        self.assertLess(len(rows[0]["text"].encode()), 3700)

    def test_empty_response_does_not_pass_verification(self):
        with patch.object(bd, "session", return_value=nullcontext(({}, lambda *_: '{"content":""}'))):
            with self.assertRaises(mcp_client.MCPError):
                mcp_research.probe(bd.SERVICE, self.opt)
