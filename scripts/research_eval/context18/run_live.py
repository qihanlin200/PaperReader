"""Per-case live benchmark adapter. All access uses the existing local app profiles."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
PDF = Path(os.environ['LUMILEAF_CONTEXT_PDFS'])
APP = Path(os.environ['LUMILEAF_PROJECT'])
CLI = os.environ.get('DUANYAN_CLI', '/Applications/端砚· Science Discovery.app/Contents/Resources/app-resources/cli/duanyan-cli')
MODEL = 'deepseek-flash'
SCOPE = '\n\n资料范围：仅使用当前任务提供的 18 篇 PDF，不联网检索，不修改原文件。请用中文直接给出完整回答。'
CASES = ROOT / 'cases' / 'questions.jsonl'
HASH = json.loads((ROOT/'cases/grader.json').read_text(encoding='utf8'))['question_sha256']
RUNS = ROOT / 'runs'
MANIFEST = json.loads((ROOT/'verification/execution-manifest.json').read_text())
NAMES = {m['sha256']:m['file'] for m in MANIFEST}
os.umask(0o077)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stamp():
    return datetime.datetime.now().astimezone().isoformat()


def check_pdf(path):
    return len(NAMES) == 18 and all(Path(name).name == name and sha(path/name) == h for h,name in NAMES.items())


def write(path, data):
    content = data if isinstance(data,str) else json.dumps(data,ensure_ascii=False,indent=2)
    tmp = path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(content,encoding='utf-8')
    tmp.replace(path)


def papers():
    from lumileaf.services.identity import DATA_DIR
    base = DATA_DIR
    spaces = json.loads((base/'research-spaces.json').read_text())
    # Access only the registered source metadata and project policy; never send historical content.
    for project in spaces:
        byid = {s['id']:s for s in project['sources']}
        for prior in project.get('runs', []):
            scope = prior.get('scope') or {}
            mapping = {v.get('source_version_id'):v.get('source_id') for v in scope.get('sources', [])}
            if set(mapping) == set(NAMES) and set(mapping.values()) <= set(byid):
                return base, project, [dict(byid[mapping[h]],path=str(PDF/name)) for h,name in NAMES.items()]
    raise ValueError('LumiLeaf needs a registered scope with these 18 PDFs')


def lumileaf(d, row, check=False):
    sys.path.insert(0,str(APP))
    from lumileaf.research_agent import capabilities as cap
    from lumileaf.research_agent.service import prepare_run,execute_run
    from lumileaf.research_agent.policy import read_policy,resolve,policy_guard
    from lumileaf.research_agent.operations import RunLimit
    from lumileaf.research_agent.storage import content_id
    from lumileaf.services.identity import KEYRING_SERVICE
    from lumileaf.services.lazy import keyring
    from lumileaf.services.profiles import normalize_profiles, active_profile
    base,space,sources = papers()
    cfg=json.loads((base/'config.json').read_text())
    profile=active_profile(normalize_profiles(cfg))
    if profile['model'] != MODEL:
        raise ValueError('LumiLeaf model changed')
    project=space['id']
    settings=cap.runtime_settings(cap.load_profiles(base),project,{})
    policy=resolve(read_policy(base,project),space.get('research_policy',{}))
    def confirm(item):
        raise ValueError('Unapproved tool requested')
    policy=cap.authorize_run(settings,policy,sources,False,False,confirm)
    intent_only=row.get('agent')=='intent'
    run=prepare_run(dict(id=project,runs=[]),sources,row['submitted_question'],profile,policy=policy,
                    history="",paper_search=False,web_search=False,force_research=not intent_only,
                    defer_versions=not intent_only,capability_version=cap.version(settings))
    if intent_only and (run['force_research'] or run['question']!=row['question']):
        raise ValueError('Automatic routing requires the unmodified question')
    if len(run['sources'])!=18 or run['history'] or run['project_leads'] or run['conversation']:
        raise ValueError('Isolated run setup failed')
    if check:
        print('LumiLeaf input verified. Model',profile['model'],'sources',len(sources),'limit',policy.get('max_model_calls'))
        return
    limit=RunLimit()
    limit.capabilities=settings
    limit.authorized=cap.live_guard(base,project,{},settings,policy_guard(base,project,run['policy']))
    key=keyring.get_password(KEYRING_SERVICE,profile.get('key_account','api')) or ''
    if not key:
        raise ValueError('LumiLeaf key unavailable')
    models,done=[],[]
    stopped_at_intent=False
    began=time.monotonic()
    row.update(run_id=run["id"],started=stamp(),theme=cfg['theme'],pid=os.getpid(),model=profile['model'],
               force_research=run['force_research'],source_count=len(run['sources']))
    write(d/'started.json',row)
    def emit(kind,event):
        nonlocal stopped_at_intent
        t=round(time.monotonic()-began,3)
        k,v,node=event['kind'],event['value'],event["node_id"]
        if intent_only and k=='workflow':
            # The first production snapshot is published by intent, before skill selection.
            stopped_at_intent=bool(v[0].get('mode'))
            limit.stop.set()
            limit.check()
        if k in ('trace','trace_usage'):
            with (d/'trace.ndjson').open('a',encoding="utf8") as f:
                f.write(json.dumps(dict(time_s=t,node=node,kind=k,value=v),ensure_ascii=False)+'\n')
            if k=='trace_usage':
                print(row['case_id'],'LumiLeaf',t,node,v,flush=True)
        if k=='trace_model':
            text='\n'.join(str(m['content']) for m in v['messages'])
            models.append(dict(end_s=t,node=node,model=v['model'],failed=bool(v['error']),chars=len(text),
                    prompt_hash=content_id(v['messages']),reply_chars=len(v['response']),
                    refs=sorted(set(map(int,re.findall(r'【E(\d+)】',text))))))
            write(d/'models.json',models)
            if intent_only and not v['error'] and v['response'].lstrip().startswith('@ACT '):
                write(d/'action.txt',v['response'])
            if node in ('draft','audit') and not v['error']:
                # Retain visible replies for offline replay if publication fails.
                write(d/('reply-%02d-%s.txt' % (len(models), node)),v['response'])
        if k=='done':
            done.append(v)
    execute_run(run,sources,profile,key,cfg['theme'],limit,emit,include_model_details=True)
    elapsed=round(time.monotonic()-began,3)
    status,answer=done[-1]
    workflow=run['workflow']
    evidence=run['evidence']
    timing=limit.timing("end")
    usage=limit.allowance.snapshot()
    verified=check_pdf(PDF) and {x['source_version_id'] for x in run['scope']['sources']}==set(NAMES)
    write(d/'workflow.json',workflow)
    write(d/'timing.json',dict(timing=timing,usage=usage,policy=run['policy']))
    if not intent_only:
        write(d/'answer.txt',answer)
    # Preserve the identity and actual page of each passage, not proprietary raw PDF text.
    versions={x['source_id']:x['source_version_id'] for x in run['scope']['sources']}
    cites={}
    for n,r in enumerate(evidence,1):
        h=versions.get(r['id'])
        if h in NAMES and type(r.get('page')) is int:
            cites['E'+str(n)]=dict(file=NAMES[h],page=r['page']+1,sha256=h,text_sha256=hashlib.sha256(r['text'].encode()).hexdigest())
    def tokens(field):
        receipts=[req.get('usage',{}).get(field) for req in timing['requests']]
        if len(receipts)==usage['model_calls'] and all(type(v) is int for v in receipts):
            return sum(receipts)
    row.update(raw_status=status,elapsed_s=elapsed,ended=stamp(),input_tokens=tokens('prompt_tokens'),
               output_tokens=tokens('completion_tokens'),model_calls=usage['model_calls'],verified=verified,
               citations=cites,status={'已完成':'completed','部分完成':'partial','未发布':'withheld'}.get(status,'failed'))
    if intent_only:
        valid=(verified and stopped_at_intent and status=='已停止' and not evidence
               and not workflow.get('tasks') and not workflow.get('draft') and not usage.get('searches'))
        row.update(status='classified' if valid else 'failed',mode=workflow.get('mode'),
                   initial_action=workflow.get('initial_action'),purpose=workflow.get('purpose'),
                   source=workflow.get('source'),phase=workflow.get('phase'),evidence_count=len(evidence))
        if not valid:
            row['failure']=answer[:300]
        write(d/'result.json',row)
        return
    if row['status'] in ('completed','partial'):
        publication=workflow.get('publication') or {}
        if not (verified and publication.get('answer_id')==content_id(answer) and answer.strip()):
            row.update(status='failed',failure='publication integrity mismatch')
        else:
            write(d/'report.md',answer)
            row['report_file']='report.md'
    if workflow.get('draft') and workflow['draft']!=answer:
        write(d/'draft.md',workflow['draft'])
        row['draft_file']='draft.md'
    if workflow.get('withheld'):
        row['reason']=workflow['withheld']
    write(d/'result.json',row)
    print(row['case_id'],'LumiLeaf',status,elapsed,usage,flush=True)


def cli(*args, stdin=None, wait=60):
    proc=subprocess.run([CLI,*args],text=True,capture_output=True,input=stdin,timeout=wait)
    if 'upstream_retry' in proc.stdout or 'upstream_retry' in proc.stderr:
        print('Duanyan upstream_retry',flush=True)
    for line in reversed(proc.stdout.splitlines()):
        try:
            r=json.loads(line)
        except ValueError:
            continue
        if isinstance(r,dict):
            return r
    try:
        return json.loads(proc.stdout)
    except ValueError:
        detail=re.findall(r'"code"\s*:\s*"([A-Z_]+)"',proc.stderr)
        raise RuntimeError('CLI '+str(args[:2])+' '+(detail[-1] if detail else 'missing JSON'))


def duanyan(d,row,resume=False):
    case=row['case_id']
    if resume:
        row=json.loads((d/'started.json').read_text())
        wd=Path((d/'workspace-path.txt').read_text())
        sid=row['session_id']
    else:
        wd=Path(tempfile.mkdtemp(prefix='lumileaf-v03-'+case+'-',dir=tempfile.gettempdir()))
        docs=wd/'任务资料'
        docs.mkdir()
        for name in NAMES.values():
            shutil.copyfile(PDF/name, docs/name)
            (docs/name).chmod(0o400)
        if not check_pdf(docs):
            raise ValueError('Workspace inputs changed')
        write(d/'workspace-path.txt',str(wd))
        made=cli('workspace','create','--name','LumiLeaf 对照 '+case+' '+wd.name[-6:],'--path',str(wd))
        ws=made.get('workspace',made)
        wid=ws.get('workspace_id') or ws.get("id")
        if not wid:
            raise RuntimeError('workspace fields '+str(list(made)))
        req=uuid.uuid4().hex
        write(d/'launch.json',dict(workspace_id=wid,request_id=req))
        created=cli('session','create','--workspace',wid,'--harness','codex','--request-id',req)
        s=created.get('session',created)
        sid=s.get('session_id')
        if not sid:
            raise RuntimeError('session fields '+str(list(created)))
        row.update(started=stamp(),pid=os.getpid(),session_id=sid,workspace_id=wid)
        write(d/'started.json',row)
        if s.get('model') and s['model']!=MODEL:
            raise ValueError('Duanyan model changed')
        print(case,'DU',sid,'start',row['started'],flush=True)
        # One submission only, including after timeouts. Resolve ambiguity via session wait.
        try:
            head=cli('session','ask','--session',sid,'--stdin','--detach',stdin=row["submitted_question"])
            print(case,'DU submitted',head.get('state'),flush=True)
        except (RuntimeError,subprocess.TimeoutExpired):
            print(case,'DU ambiguous dispatch, will check through wait',flush=True)
    wait_started=time.monotonic()
    while True:
        if time.monotonic()-wait_started>3600:
            raise TimeoutError('Resume the original session with resume-duanyan '+case)
        try:
            snapshot=cli('session','wait','--session',sid,'--timeout','40',wait=70)
        except (RuntimeError,subprocess.TimeoutExpired):
            print(case,'DU connection interrupted. Rechecking existing session.',flush=True)
            time.sleep(3)
            continue
        info=snapshot.get('session',{})
        state=snapshot.get('state')
        reason=snapshot.get('reason')
        print(case,'DU',state,reason,info.get('status'),(snapshot.get('metrics') or {}).get('model_requests'),flush=True)
        if reason=='input' or state=='needs_input':
            raise RuntimeError('needs_input for '+sid)
        if state in ('running','timeout') or (reason=='timeout' and state!='done'):
            continue
        if state in ('done','cancelled','failed') or reason=='stopped' or info.get('status') in ('idle','completed','failed'):
            break
        raise RuntimeError('Unrecognized session wait fields '+str(list(snapshot)))
    detail=cli('session','show','--session',sid)
    info={**info,**detail.get('session',detail)}
    filtered={k:info.get(k) for k in ('session_id','workspace_id','harness_id','model','created_at','updated_at',
                                        'turns','status','last_turn_status','codex_token_usage_total')}
    metrics=snapshot.get('metrics') or {}
    reply=snapshot.get('reply') or ''
    write(d/'receipt.json',dict(metrics=metrics,session=filtered,state=state,reason=reason))
    write(d/'reply.md',reply)
    files=[]
    for item in sorted(wd.rglob('*')):
        if item.is_symlink() or not item.is_file() or not item.resolve().is_relative_to(wd) or '任务资料' in item.parts:
            continue
        if item.suffix.lower() not in ('.md','.csv') or 'scratch' in item.parts or item.stat().st_size>2_000_000:
            continue
        if item.name in reply or (item.parent==wd/'out'):
            target=d/'artifacts'/item.name
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(item,target)
            files.append(dict(file=str(target.relative_to(d)),sha256=sha(target),bytes=target.stat().st_size))
    # Select the linked report when one was delivered, or retain the actual reply.
    candidates=[d/f['file'] for f in files if f['file'].endswith('.md') and Path(f['file']).name in reply]
    report=max(candidates,key=lambda p:p.stat().st_size).read_text() if candidates else reply
    usage=filtered.get('codex_token_usage_total') or {}
    elapsed=(datetime.datetime.now().astimezone()-datetime.datetime.fromisoformat(row['started'])).total_seconds()
    if filtered.get('created_at') and filtered.get('updated_at'):
        elapsed=(datetime.datetime.fromisoformat(filtered['updated_at'])-datetime.datetime.fromisoformat(filtered['created_at'])).total_seconds()
    success=(filtered.get('last_turn_status')=='succeeded' or (state=='done' and not filtered.get('last_turn_status')))
    verified=check_pdf(wd/'任务资料') and check_pdf(PDF)
    row.update(status='completed' if success and report.strip() and verified else 'failed', raw_status=state or filtered.get('last_turn_status'),
        model=filtered.get('model') or MODEL,elapsed_s=round(elapsed,3),cli_elapsed_s=metrics.get('elapsed_seconds'),
        model_calls=metrics.get('model_requests'),input_tokens=usage.get('input_tokens'),output_tokens=usage.get('output_tokens'),
        cached_input_tokens=usage.get('cached_input_tokens'),reasoning_output_tokens=usage.get('reasoning_output_tokens'),
        artifacts=files,verified=verified,ended=stamp(),report_source=str(max(candidates,key=lambda p:p.stat().st_size).relative_to(d)) if candidates else 'reply.md')
    if row['status']=='completed':
        write(d/'report.md',report)
        row['report_file']='report.md'
    write(d/'result.json',row)
    print(case,'DU',row['status'],elapsed,row['model_calls'],flush=True)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('action',choices=('check','check-intent','intent','resume-duanyan','duanyan','lumileaf'))
    ap.add_argument('ids',nargs='*')
    args=ap.parse_args()
    for rel,h in json.loads((ROOT/'verification/frozen.json').read_text(encoding='utf8'))['hashes'].items():
        if sha(ROOT/rel)!=h:
            raise ValueError('Benchmark bundle has changed')
    if sha(CASES)!=HASH or not check_pdf(PDF):
        raise ValueError('Case list or corpus changed')
    qs={v['case_id']:v['question'] for v in map(json.loads,CASES.read_text().splitlines())}
    ids=args.ids or list(qs)
    if len(ids)!=len(set(ids)) or not set(ids)<=set(qs):
        raise ValueError("Unknown or repeated case")
    if args.action=='resume-duanyan' and not args.ids:
        ap.error('Pass the existing case id')
    if args.action in ('lumileaf','duanyan','intent') and os.environ.get('CONTEXT18_LIVE')!='1':
        ap.error('Use the benchmark run command with --live')
    for k in ids:
        row=dict(case_id=k,question=qs[k],submitted_question=qs[k]+SCOPE,model=MODEL,status='failed',
                 elapsed_s=None,model_calls=None,input_tokens=None,output_tokens=None,report_file=None,
                 draft_file=None,citations={},corpus_hash=sha(ROOT/'verification/execution-manifest.json'),question_file_hash=HASH)
        if args.action in ('intent','check-intent'):
            row.update(agent='intent',submitted_question=qs[k])
        if args.action in ('check','check-intent'):
            lumileaf(None,row,check=True)
            return
        who='duanyan' if args.action=='resume-duanyan' else args.action
        row['agent']=who
        d=RUNS/k/who
        if (d/'result.json').exists():
            raise ValueError('Run already complete')
        if args.action!='resume-duanyan':
            d.mkdir(parents=True,exist_ok=False)
            write(d/'prompt.txt',row['submitted_question'])
        if who in ('lumileaf','intent'):
            lumileaf(d,row)
        else:
            duanyan(d,row,args.action=='resume-duanyan')


if __name__=='__main__':
    main()
