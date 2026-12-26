"""Isolated live adapters. No implicit paid retries or credential handling."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid

from . import SIDES, INDEX, check, digest, extract, fingerprint, load, prompt, require, save, sha

DU = os.environ.get("DUANYAN_CLI", "/Applications/端砚· Science Discovery.app/Contents/Resources/app-resources/cli/duanyan-cli")


def prepare(root, pdfs, ids, model):
    check()
    require(ids and len(ids) == len(set(ids)) and set(ids) <= INDEX.keys(), "重复或未知题号")
    root.mkdir(parents=True, exist_ok=False, mode=0o700)
    hashes = extract(pdfs, root/"materials")
    save(root/"batch.json", dict(cases=ids, suite=fingerprint(), files=hashes,
         runner=sha(Path(__file__)), gpt_model=model, prompts={i:digest(prompt(i).encode()) for i in ids}))


def validate(root, regrade=False):
    b = load(root/"batch.json")
    ids = b["cases"]
    require(ids and len(set(ids)) == len(ids) and set(ids) <= INDEX.keys(), "批次题号异常")
    expected = fingerprint()
    if regrade:
        # Explicit offline rubric correction only. Still require all prompt and corpus digests.
        expected["cases.jsonl"] = b["suite"]["cases.jsonl"]
    require(b["suite"] == expected and b["prompts"] == {i:digest(prompt(i).encode()) for i in ids},
            "题库、语料或输入协议变化")
    return b


def du(*args, stdin=None, timeout=90):
    p = subprocess.run([DU, *args], text=True, capture_output=True, input=stdin, timeout=timeout)
    if "upstream_retry" in p.stdout+p.stderr:
        print("Duanyan upstream_retry", flush=True)
    for line in reversed(p.stdout.splitlines()):
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if isinstance(msg, dict) and p.returncode == 0:
            return msg
    raise RuntimeError("端砚命令失败 "+" ".join(args[:2]))


def duanyan(folder, wd, question, cid, resume):
    if resume:
        sid = load(folder/"session.json")["session_id"]
    else:
        made = du("workspace", "create", "--name", "Context50 "+cid+" "+wd.name[-6:], "--path", str(wd))
        ws = made.get("workspace", made)
        wid = ws.get("workspace_id") or ws["id"]
        request = uuid.uuid4().hex
        save(folder/"workspace.json", dict(request=request, id=wid))
        obj = du("session", "create", "--workspace", wid, "--harness", "codex", "--request-id", request)
        session = obj.get("session", obj)
        sid = session["session_id"]
        save(folder/"session.json", dict(session_id=sid, model=session.get("model")))
        try:
            du("session", "ask", "--session", sid, "--stdin", "--detach", stdin=question)
        except (RuntimeError, subprocess.TimeoutExpired):
            print(cid, "仅回查已提交的会话", flush=True)
    deadline = time.monotonic()+1800
    while time.monotonic() < deadline:
        try:
            result = du("session", "wait", "--session", sid, "--timeout", "40")
        except (RuntimeError, subprocess.TimeoutExpired):
            print(cid, "等待回执中断，仅回查原会话", flush=True)
            time.sleep(4)
            continue
        if result.get("reason") == "input" or result.get("state") == "needs_input":
            raise RuntimeError("needs_input "+sid)
        if result.get("state") not in ("running", "timeout") and result.get("reason") != "timeout":
            break
    else:
        raise TimeoutError("可用 --resume-duanyan 继续等待")
    detail = du("session", "show", "--session", sid)
    info = {**result.get("session", {}), **detail.get("session", detail)}
    metrics = result.get("metrics") or {}
    usage = info.get("codex_token_usage_total") or {}
    status = info.get("last_turn_status")
    require(status == "succeeded" or (not status and result.get("state") == "done"), "端砚未交付")
    return result.get("reply") or "", dict(model=info.get("model") or load(folder/"session.json").get("model"),
           model_calls=metrics.get("model_requests"), usage=usage, session_id=sid, state=result.get("state"))


def gpt(folder, wd, question, model):
    result = subprocess.run(["codex", "exec", "--json", "--ephemeral", "--skip-git-repo-check",
        "--ignore-user-config", "--sandbox", "read-only", "-c", 'web_search="disabled"',
        "-m", model, "-C", str(wd), "-"], input=question, cwd=wd, text=True, capture_output=True, timeout=1800)
    usage, answer, ended, tools = {}, "", False, 0
    errors = []
    for line in result.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind, item = event.get("type"), event.get("item") or {}
        if kind == "item.completed" and item.get("type") == "agent_message":
            answer = item["text"]
        if kind == "item.completed" and item.get("type") == "command_execution":
            tools += 1
        if kind == "turn.completed":
            ended, usage = True, event.get("usage") or {}
        if kind in ("error", "turn.failed"):
            errors.append(kind)
    save(folder/"cli.json", dict(exit_code=result.returncode, ended=ended, errors=errors, commands=tools))
    require(result.returncode == 0 and ended, "GPT CLI 未完成，请检查登录和模型可用性")
    return answer, dict(model=model, model_calls=None, usage=usage, commands=tools)


def verify(folder, hashes):
    return all(Path(n).name == n and not (folder/n).is_symlink() and sha(folder/n) == h for n,h in hashes.items())


def run_one(root, batch, cid, side, resume):
    folder = root/"runs"/cid/side
    if (folder/"result.json").exists():
        return "已有记录"
    if resume:
        meta = load(folder/"started.json")
        wd = Path(meta["workspace"])
        require(sha(folder/"prompt.txt") == batch["prompts"][cid], "问题版本不一致")
    else:
        folder.mkdir(parents=True, exist_ok=False)
        wd = Path(tempfile.mkdtemp(prefix="ctx50-"))
        shutil.copytree(root/"materials", wd/"任务资料")
        for f in (wd/"任务资料").iterdir():
            f.chmod(0o400)
        (folder/"prompt.txt").write_text(prompt(cid), encoding="utf8")
        meta = dict(case=cid, side=side, workspace=str(wd), started=time.time(),
                    prompt=batch["prompts"][cid], batch=sha(root/"batch.json"))
        save(folder/"started.json", meta)
    require(verify(wd/"任务资料", batch["files"]), "工作区输入变化")
    start = time.monotonic()
    if side == "duanyan":
        answer, receipt = duanyan(folder, wd, prompt(cid), cid, resume)
    else:
        answer, receipt = gpt(folder, wd, prompt(cid), batch["gpt_model"])
    duration = None if resume else round(time.monotonic()-start, 3)
    require(answer.strip() and verify(wd/"任务资料", batch["files"]), "交付为空或输入被修改")
    (folder/"answer.md").write_text(answer, encoding="utf8")
    save(folder/"result.json", dict(**meta, **receipt, elapsed_s=duration, ended=time.time(),
                                   answer=sha(folder/"answer.md"), verified=True))
    return "完成"


def run(root, workers, resume=None):
    b = validate(root)
    require(b["runner"] == sha(Path(__file__)), "执行器已变化，请新建批次")
    require(verify(root/"materials", b["files"]), "材料变化")
    if resume:
        require(resume in b["cases"], "批次没有该题")
    else:
        require(subprocess.run(["codex","login","status"], capture_output=True).returncode == 0, "Codex 未登录")
        active = du("model","list")["active"]
        launch = root/"launch.json"
        if launch.exists():
            require(load(launch)["duanyan"] == active, "端砚配置已变化")
        else:
            save(launch, dict(duanyan=active, gpt=b["gpt_model"]))
    jobs = [(resume,"duanyan")] if resume else [(i,s) for i in b["cases"] for s in SIDES]
    for offset in range(0, len(jobs), workers):
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(run_one,root,b,c,s,bool(resume)):(c,s) for c,s in jobs[offset:offset+workers]}
            failed = False
            for future in as_completed(futures):
                try:
                    print(*futures[future], future.result(), flush=True)
                except Exception as error:
                    print(*futures[future], type(error).__name__, str(error)[:160], flush=True)
                    failed = True
            if failed:
                return False
    return True
