"""Offline checks for desktop MCP policy, transport and retrieval."""
from contextlib import contextmanager
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import httpx

from paperreader.research_agent import capabilities as cap, mcp_client, mcp_research, openalex_auth
from paperreader.research_agent.operations import RunLimit
from paperreader.research_agent.policy import Allowance, resolve
from paperreader.research_agent.service import prepare_run
from paperreader.research_agent.workflow import execute


class MCPTests(unittest.TestCase):
    def setUp(self):
        self.config = dict(custom={}, layers={"global": {}})
        self.settings = cap.runtime_settings(self.config, "p")

    def test_live_allowlist_and_migration(self):
        self.assertEqual(set(self.settings["mcp"]), {"mcp.arx", "mcp.ctx", "mcp.hf"})
        self.assertFalse(set(self.settings["skills"]) & cap.MCP)
        self.assertNotIn("mcp.zot", cap.CATALOG)
        self.assertFalse(any(cap.CATALOG[k].preview for k in cap.MCP))
        self.config["layers"]["global"].update({
            "mcp.zot": {"enabled": True},
            "mcp.hf": {"enabled": True, "connected": True, "grant": ["读取资源详情~hub_repo_details"]}})
        with TemporaryDirectory() as root:
            cap.save_profiles(root, self.config)
            saved = cap.load_profiles(root)
            self.assertNotIn("mcp.zot", str(saved))
            self.assertNotIn("mcp.hf", cap.runtime_settings(saved, "p")["tools"])

    def test_scopes_revoke_and_confirm(self):
        self.config["layers"]["global"]["mcp.ctx"] = dict(live=True, ask=True)
        one = cap.CATALOG["mcp.ctx"].steps.split("|")[:1]
        self.config["layers"]["project:p"] = {"mcp.ctx": {"grant": one}}
        settings = cap.runtime_settings(self.config, "p")
        self.assertEqual(settings["mcp"]["mcp.ctx"]["tools"], ["resolve-library-id"])
        confirm = Mock(return_value=False)
        policy = cap.authorize_run(settings, resolve(), [], False, True, confirm)
        confirm.assert_called_once_with(cap.CATALOG["mcp.ctx"])
        self.assertFalse({"mcp.arx", "mcp.ctx"} & set(policy["tools"]))
        for paper, web, catalog in [(False, False, False), (True, True, True)]:
            policy = cap.authorize_run(settings, resolve(), [], paper, web, self.fail, catalog=catalog)
            self.assertFalse(cap.MCP.intersection(policy["tools"]))
        with TemporaryDirectory() as root:
            cap.save_profiles(root, self.config)
            guard = cap.live_guard(root, "p", {}, self.settings, lambda: True)
            self.assertFalse(guard())

    def test_json_and_stream_with_session_id(self):
        calls = []
        def handle(request):
            payload = json.loads(request.content)
            calls.append(payload["method"])
            if len(calls) == 1:
                return httpx.Response(200, headers={"mcp-session-id": "sid"},
                                      json={"id": 1, "result": {"protocolVersion": mcp_client.VERSION}})
            self.assertEqual(request.headers["mcp-session-id"], "sid")
            if len(calls) == 2:
                return httpx.Response(202)
            if len(calls) == 3:
                return httpx.Response(200, json={"id": 2, "result": {"tools": [
                    {"name": "hub_repo_details"}, {"name": "write"}]}})
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                content=b': ping\r\n\r\ndata: {"id":4,"result":{}}\n\ndata: {"id":3,"result":{"content":[{"text":"ok"}]}}\n\n')

        client = httpx.Client(transport=httpx.MockTransport(handle))
        with patch.object(httpx, "Client", return_value=client):
            with mcp_client.session("mcp.hf", dict(tools=["write", "hub_repo_details"])) as (tools, call):
                self.assertEqual(set(tools), {"hub_repo_details"})
                with self.assertRaises(mcp_client.MCPError):
                    call("write", {})
                self.assertEqual(call("hub_repo_details", {}), "ok")
        self.assertEqual(calls, ["initialize", "notifications/initialized", "tools/list", "tools/call"])

    def test_no_custom_endpoint_or_private_repository(self):
        with self.assertRaises(mcp_client.MCPError):
            with mcp_client.session("user.any", dict(tools=["example"])):
                self.fail()
        client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"private":True})))
        with patch.object(httpx, "Client", return_value=client), patch.object(mcp_client, "_github_token") as token:
            with self.assertRaises(mcp_client.MCPError):
                with mcp_client.session("mcp.git", dict(repo="owner/repo", tools=["get_file_contents"])):
                    self.fail()
            token.assert_not_called()
        with self.assertRaises(mcp_client.MCPError):
            mcp_research._github("owner/repo", "get_file_contents", "../secret")

    def test_github_repository_comes_only_from_current_question(self):
        grants = cap.CATALOG["mcp.git"].steps.split("|")
        self.config["layers"]["global"]["mcp.git"] = dict(
            live=True, enabled=True, connected=True, repo="old/project", grant=grants)
        with TemporaryDirectory() as root:
            cap.save_profiles(root, self.config)
            loaded = cap.load_profiles(root)
        self.assertNotIn("repo", loaded["layers"]["global"]["mcp.git"])
        options = cap.runtime_settings(loaded, "p")["mcp"]["mcp.git"]
        self.assertNotIn("repo", options)
        self.assertNotIn("old/project", mcp_research.method_hint({"mcp.git": options}))
        limit = RunLimit()
        limit.allowance = Allowance(resolve(), {})
        run = dict(workflow={}, web_search=True, policy=resolve())
        calls = []

        @contextmanager
        def connect(key, opt, check):
            def invoke(name, args):
                mcp_client._check_github_scope(name, args, opt["repo"])
                calls.append((opt["repo"], name, args))
                return "evidence"
            yield dict.fromkeys(opt["tools"]), invoke

        with patch.object(mcp_research, "session", connect):
            for question in ("查看 https://github.com/owner/demo/blob/main/src/model.py",
                             "在 another/demo 搜索源码 MyClass", "在 GitHub 搜索 github-mcp-server"):
                run["question"] = question
                rows = mcp_research.retrieve("rewritten/repo README.md", run,
                    {"mcp": {"mcp.git": options}}, limit, lambda *_: None)
                self.assertEqual(len(rows), 1)
        self.assertEqual(calls[0], ("owner/demo", "get_file_contents",
                                     dict(owner="owner", repo="demo", path="src/model.py")))
        self.assertEqual(calls[1], ("another/demo", "search_code",
                                     dict(query='repo:another/demo "MyClass"', perPage=5)))
        self.assertEqual(calls[2][:2], ("", "search_repositories"))
        self.assertIn("is:public", calls[2][2]["query"])
        self.assertIn("github-mcp-server", calls[2][2]["query"])
        self.assertNotIn("repo", options)

    def test_github_public_search_and_read_permissions_are_independent(self):
        for query in ("查找 Hugging Face google-bert/bert-base-uncased", "src/model.py",
                      "https://example.org/owner/project", "DOI 10.1038/nature14539", "比较 AI/ML"):
            self.assertFalse(mcp_research.github_repo(query), query)
        query = "在 GitHub 查找《Attention Is All You Need》的开源实现"
        permissions = {"mcp.git": {"tools": ["search_repositories"]}}
        self.assertEqual(mcp_research.requests_for(query, permissions, []),
                         [("mcp.git", ("search_repositories", "Attention Is All You Need"))])
        permissions["mcp.git"]["tools"] = ["get_file_contents"]
        self.assertEqual(mcp_research.requests_for(query, permissions, []), [])
        with patch.object(mcp_client, "_remote") as remote:
            with self.assertRaises(mcp_client.MCPError):
                with mcp_client.session("mcp.git", permissions["mcp.git"]):
                    self.fail()
            remote.assert_not_called()
        for tool, args, repo in [
            ("search_repositories", dict(query="is:private"), ""),
            ("search_repositories", dict(query="is:public repo:another/project"), "owner/project"),
            ("search_code", dict(query='repo:other/repo "x"'), "owner/project"),
            ("get_file_contents", dict(owner="other", repo="project"), "owner/project"),
        ]:
            with self.assertRaises(mcp_client.MCPError):
                mcp_client._check_github_scope(tool, args, repo)

    def test_github_probe_uses_fixed_example_without_repo_setting(self):
        for tool in ("search_repositories", "search_code", "get_file_contents", "list_commits"):
            with patch.object(mcp_research, "session") as connect:
                invoke = Mock(return_value="example")
                connect.return_value.__enter__.return_value = ({tool: {}}, invoke)
                self.assertIn("example", mcp_research.probe("mcp.git", {"tools": [tool]}))
                repo = connect.call_args.args[1]["repo"]
                self.assertEqual(repo, "" if tool == "search_repositories" else "github/github-mcp-server")
                mcp_client._check_github_scope(*invoke.call_args.args, repo)

    def test_openalex_reopens_same_request_then_accepts_local_callback(self):
        from http.client import HTTPConnection
        from urllib.parse import parse_qs, urlencode, urlsplit

        attempt = openalex_auth.LoginAttempt()
        urls = []
        callbacks = []
        stages = []

        def browser(url):
            urls.append(url)
            if len(urls) == 1:
                attempt.reopen.set()  # First-time signup landed on the account page.
                return True
            params = parse_qs(urlsplit(url).query)
            local = urlsplit(params["redirect_uri"][0])
            for state in ("stale", params["state"][0]):
                conn = HTTPConnection(local.hostname, local.port, timeout=2)
                conn.request("GET", local.path + "?" + urlencode(dict(
                    state=state, code="sample", iss=openalex_auth.HOST)))
                callbacks.append(conn)
            return True

        with patch.object(openalex_auth.webbrowser, "open", side_effect=browser), \
             patch.object(openalex_auth, "_post", return_value={"client_id": "desktop"}) as register, \
             patch.object(openalex_auth, "_exchange") as exchange:
            openalex_auth.login(attempt, stages.append)
        self.assertEqual(len(urls), 2)
        self.assertEqual(urls[0], urls[1])
        self.assertEqual(stages, ["waiting", "waiting", "received"])
        register.assert_called_once()
        exchange.assert_called_once()
        self.assertEqual(exchange.call_args.kwargs["code"], "sample")
        for conn, expected in zip(callbacks, (400, 200)):
            response = conn.getresponse()
            self.assertEqual(response.status, expected)
            response.read()
            conn.close()

    def test_openalex_cancel_stops_callback_without_token_exchange(self):
        attempt = openalex_auth.LoginAttempt()
        with patch.object(openalex_auth.webbrowser, "open", return_value=True), \
             patch.object(openalex_auth, "_post", return_value={"client_id": "desktop"}), \
             patch.object(openalex_auth, "_exchange") as exchange:
            with self.assertRaisesRegex(mcp_client.MCPError, "取消"):
                openalex_auth.login(attempt, lambda stage: attempt.cancel.set())
            exchange.assert_not_called()

    def test_oauth_refresh_only_in_keyring(self):
        saved = json.dumps(dict(client="id", refresh_token="old"))
        with patch.object(openalex_auth.keyring, "get_password", return_value=saved), \
             patch.object(openalex_auth.keyring, "set_password") as store, \
             patch.object(openalex_auth, "_post", return_value=dict(access_token="new", expires_in=60)):
            self.assertEqual(openalex_auth.access_token(), "new")
            self.assertEqual(json.loads(store.call_args.args[-1])["refresh_token"], "old")

    def test_budget_prevents_even_handshake(self):
        limit = RunLimit()
        policy = resolve({"max_searches": 0})
        limit.allowance = Allowance(policy, {})
        with patch.object(mcp_research, "session") as connect:
            self.assertEqual(mcp_research.retrieve("arXiv 1706.03762",
                dict(workflow={}, policy=policy, paper_search=True), self.settings, limit, lambda *_: None), [])
            connect.assert_not_called()

    def test_evidence_and_no_metered_fallback(self):
        for fail in (False, True):
            limit = RunLimit()
            limit.capabilities = self.settings
            events = []
            texts = iter(['@ACT {"action":"lookup"}', '{"source":"mixed"}', '无结果' if fail else '结论【E1】'])
            def model(*args, **kwargs):
                return next(texts)

            @contextmanager
            def connect(*args):
                if fail:
                    raise mcp_client.MCPError("网络错误")
                yield {"get_abstract": {}}, lambda *_: '{"title":"Paper","abstract":"evidence"}'

            run = prepare_run(dict(id="p"), [], "arXiv 1706.03762", {"model":"test"},
                              paper_search=True, web_search=True)
            with patch.object(mcp_research, "session", connect), \
                 patch("paperreader.research_agent.workflow.retrieve_web_evidence") as web:
                status, answer = execute(run, [], {"model":"test"}, "", "dark", limit,
                    lambda k,v: events.append((k,v)), model=model, academic=self.fail)
                web.assert_not_called()
            self.assertEqual(status, "已完成")
            rows = next(v for k,v in events if k == "academic")
            if fail:
                self.assertFalse(rows)
            else:
                self.assertEqual(rows[0]["url"], "https://arxiv.org/abs/1706.03762")
                self.assertEqual(rows[0]["level"], "摘要")
                self.assertIn("【E1】", answer)

    def test_context7_uses_only_granted_operations(self):
        opts = self.settings["mcp"]["mcp.ctx"]
        with patch.object(mcp_research, "session") as connect:
            call = Mock(side_effect=["library ID: /org/lib", "real docs"])
            connect.return_value.__enter__.return_value = (dict.fromkeys(opts["tools"]), call)
            row = mcp_research.read("mcp.ctx", opts, "query-docs", "lib", "GET")
            self.assertEqual(row["text"], "real docs")
            self.assertEqual(call.call_args.args[1]["libraryId"], "/org/lib")
            opts["tools"] = ["resolve-library-id"]
            with self.assertRaises(mcp_client.MCPError):
                mcp_research.read("mcp.ctx", opts, "query-docs", "lib", "GET")
