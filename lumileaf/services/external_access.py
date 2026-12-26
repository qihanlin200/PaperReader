"""Local client credentials, per-operation consent and bounded usage records."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
from time import monotonic
from uuid import uuid4

SCOPES = {
    "catalog": "查看论文目录与库统计",
    "text": "检索与读取 PDF 原文",
    "reports": "查看已有阅读报告",
    "projects": "查看研究课题、问题与已完成报告",
    "analyze": "AI 阅读 · 发送论文给当前模型，可能收费",
    "research": "研究 Agent · 发送所选资料，可能多次收费",
}
REQUIRED = {
    "doctor": ("catalog",), "papers": ("catalog",), "read": ("text",), "find": ("text",),
    "report": ("reports",), "projects": ("projects",), "runs": ("projects",), "result": ("projects",),
    "analyze": ("text", "analyze"), "research": ("text", "research"),
}
ENV_FILE = "LUMILEAF_TOKEN_FILE"


class Denied(Exception):
    pass


def fingerprint(token):
    return sha256(token.encode("ascii")).hexdigest()


def credential():
    token = os.getenv("LUMILEAF_TOKEN")
    if not token and ENV_FILE in os.environ:
        path = Path(os.environ[ENV_FILE])
        if not path.is_absolute() or path.is_symlink() or not path.is_file() or path.stat().st_size > 128:
            raise Denied("客户端凭据不可用，请在连接器中重新配对。")
        try:
            token = path.read_text("ascii").strip()
        except (OSError, UnicodeError) as exc:
            raise Denied("客户端凭据不可用，请在连接器中重新配对。") from exc
        if not token:
            raise Denied("客户端凭据为空。")
    if token and not token.isascii():
        raise Denied("客户端凭据无效。")
    return fingerprint(token) if token else None


class AccessStore:
    def __init__(self, root):
        self.folder = Path(root) / "external-access"
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.folder / "access.sqlite3"
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS gate (id INTEGER PRIMARY KEY, enabled INTEGER, epoch INTEGER);
                INSERT OR IGNORE INTO gate VALUES (1,1,0);
                CREATE TABLE IF NOT EXISTS clients (
                    id TEXT PRIMARY KEY, name TEXT, digest TEXT UNIQUE, rules TEXT,
                    revision INTEGER DEFAULT 0, revoked INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY, time TEXT DEFAULT CURRENT_TIMESTAMP,
                    client TEXT, channel TEXT, action TEXT, result TEXT, tokens INTEGER);
            """)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=3)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def gate(self):
        with self.db() as db:
            return tuple(db.execute("SELECT enabled,epoch FROM gate WHERE id=1").fetchone())

    def enable(self, value):
        with self.db() as db:
            db.execute("UPDATE gate SET enabled=?,epoch=epoch+1 WHERE enabled<>?", (bool(value), bool(value)))

    def clients(self):
        with self.db() as db:
            return [dict(r, rules=json.loads(r["rules"])) for r in db.execute(
                "SELECT id,name,rules,revoked,revision FROM clients ORDER BY rowid DESC")]

    def pair(self, name):
        if not name.strip() or len(name) > 60 or not name.isprintable():
            raise ValueError("请填写 1 至 60 个可显示字符的应用名称。")
        identifier = uuid4().hex
        token = secrets.token_urlsafe(32)
        path = self.key_path(identifier)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            stream.write(token)
        try:
            with self.db() as db:
                db.execute("INSERT INTO clients(id,name,digest,rules) VALUES(?,?,?,?)",
                           (identifier, name.strip(), fingerprint(token), "{}"))
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return identifier

    def key_path(self, identifier):
        if not isinstance(identifier, str) or len(identifier) != 32 or set(identifier) - set("0123456789abcdef"):
            raise ValueError("客户端编号无效。")
        return self.folder / (identifier + ".key")

    def update(self, identifier, revision, rules):
        if set(rules) - SCOPES.keys() or set(rules.values()) - {"allow", "deny"}:
            raise ValueError("权限选项无效。")
        with self.db() as db:
            changed = db.execute("UPDATE clients SET rules=?, revision=revision+1 "
                                 "WHERE id=? AND revision=? AND revoked=0",
                                 (json.dumps(rules), identifier, revision))
            if not changed.rowcount:
                raise Denied("授权状态已变更，请刷新后重试。")
        return revision + 1

    def revoke(self, identifier):
        path = self.key_path(identifier)
        with self.db() as db:
            db.execute("UPDATE clients SET revoked=1,revision=revision+1,rules='{}' WHERE id=?", (identifier,))
        path.unlink(missing_ok=True)

    def audit(self, name, channel, action, result, tokens=None):
        with self.db() as db:
            db.execute("INSERT INTO audit(client,channel,action,result,tokens) VALUES(?,?,?,?,?)",
                       (name, channel, action, result, tokens))
            db.execute("DELETE FROM audit WHERE id <= (SELECT MAX(id)-500 FROM audit)")

    def history(self):
        with self.db() as db:
            return [dict(row) for row in db.execute(
                "SELECT datetime(time,'localtime') AS time,client,channel,action,result,tokens "
                "FROM audit ORDER BY id DESC LIMIT 500")]

    def identity(self, digest):
        with self.db() as db:
            row = db.execute("SELECT id,name,revision,rules FROM clients WHERE digest=? AND revoked=0",
                             (digest,)).fetchone()
            if row:
                return dict(row, rules=json.loads(row["rules"]))
        raise Denied("凭据无效或已撤销，请在 LumiLeaf 连接器中重新配对。")


def prompt(request, cancelled):
    """Run native consent on a fresh GUI main thread. Never let the caller answer over stdio."""
    from lumileaf.services.codex_bridge import command

    with subprocess.Popen(command() + ["consent"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as child:
        try:
            child.stdin.write(json.dumps(request).encode() + b"\n")
            child.stdin.close()
            deadline = monotonic() + 55
            while not cancelled() and monotonic() < deadline:
                try:
                    return {10: "once", 11: "always"}.get(child.wait(timeout=.15), "deny")
                except subprocess.TimeoutExpired:
                    continue
            return "deny"
        finally:
            if child.poll() is None:
                child.kill()


class Grant:
    """A single request lease. Even a one-time grant expires on any revocation."""
    def __init__(self, root, channel, action, cancelled=lambda: False):
        self.store = AccessStore(root)
        self.channel, self.action, self.cancelled = channel, action, cancelled
        self.label = "未配对"
        self.tokens = None
        self.digest = None
        self.last_check = 0

    def authorize(self, args):
        enabled, self.epoch = self.store.gate()
        if not enabled:
            raise Denied("LumiLeaf 外部调用已停用。")
        self.digest = credential()
        if not self.digest and self.channel == "MCP":
            raise Denied("请先在 LumiLeaf 的「连接器 → 授权管理」中配对客户端。")
        client = self.store.identity(self.digest) if self.digest else None
        if client:
            self.label = client["name"] + " · " + client["id"][:8]
            self.revision = client["revision"]
        rules = client["rules"] if client else {}
        needed = REQUIRED[self.action]
        if any(rules.get(scope) == "deny" for scope in needed):
            raise Denied("此应用的该项权限已禁用。")
        missing = [scope for scope in needed if rules.get(scope) != "allow"]
        if missing:
            if self.cancelled():
                raise Denied("请求已取消。")
            details = {key: getattr(args, key) for key in ("id", "query", "page", "count", "mode", "paper", "question")
                       if hasattr(args, key)}
            choice = prompt(dict(client=self.label, channel=self.channel, action=self.action,
                                 details=details, scopes=missing, paired=bool(client)), self.cancelled)
            if choice == "always" and client:
                self.check()
                rules.update(dict.fromkeys(missing, "allow"))
                self.revision = self.store.update(client["id"], self.revision, rules)
            elif choice != "once":
                raise Denied("用户未授权本次操作。")
        self.check()

    def check(self):
        if self.cancelled() or self.store.gate() != (1, self.epoch):
            raise Denied("调用已取消或外部访问已关闭。")
        if self.digest and self.store.identity(self.digest)["revision"] != self.revision:
            raise Denied("授权已变更，请重新发起请求。")
        self.last_check = monotonic()

    def valid(self):
        try:
            self.check()
            return True
        except (Denied, sqlite3.Error, OSError):
            return False

    def is_set(self):
        return self.cancelled() or (monotonic() - self.last_check > .25 and not self.valid())

    def usage(self, counts):
        if not isinstance(counts, dict):
            return
        values = [counts.get("prompt_tokens"), counts.get("completion_tokens")]
        total = counts.get("total_tokens")
        if type(total) is not int and all(type(v) is int for v in values):
            total = sum(values)
        if type(total) is int and total >= 0:
            self.tokens = (self.tokens or 0) + total
