"""Run each case once per app and retain missing observations as failures."""
import argparse
import os
import json
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor,as_completed
from run_live import ROOT,APP,PDF,RUNS,CASES,sha,stamp,write,MODEL
from verify_batch import verify
from evaluate import evaluate,freeze,save,load

def work(cid,side):
    base=RUNS/cid
    base.mkdir(exist_ok=True,parents=True)
    if (base/side).exists():
        raise RuntimeError('Already started '+cid+' '+side+'; use the original session')
    with (base/(side+'.log')).open('x',encoding='utf8') as dest:
        print(stamp(),cid,side,'starting',flush=True)
        with subprocess.Popen([sys.executable,'-Bu',str(ROOT/'tools/run_live.py'),side,cid],
                              stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                              text=True,encoding="utf8",errors="replace") as worker:
            for line in worker.stdout:
                dest.write(line)
                dest.flush()
                if 'upstream_retry' in line or 'needs_input' in line:
                    print(cid,side,'upstream_retry' if 'upstream_retry' in line else 'needs_input',flush=True)
            rc=worker.wait()
    if rc:
        return (cid,side,'adapter error',rc)
    data=load(base/side/'result.json')
    return (cid,side,data['status'],data['elapsed_s'],data['model_calls'])

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--live',action='store_true')
    parser.add_argument('--intent',action='store_true')
    parser.add_argument('--workers',type=int,choices=range(1,6),default=4)
    args=parser.parse_args()
    ids=list(freeze(ROOT/'cases')[0])
    for file,h in load(ROOT/'verification/frozen.json')['hashes'].items():
        if sha(ROOT/file)!=h:
            raise ValueError('Suite changed: '+file)
    exe=str(ROOT/'tools/run_live.py')
    subprocess.run([sys.executable,'-B',exe,'check-intent' if args.intent else 'check'],check=True)
    if not args.live:
        print('Dry run',len(ids),'intent only' if args.intent else 'x 2')
        return
    os.environ['CONTEXT18_LIVE']='1'
    start=ROOT/'verification/start.json'
    if start.exists() or any(RUNS.glob('*/*')):
        raise ValueError('Refusing duplicate live batch')
    files={str(f.relative_to(APP)):sha(f) for f in sorted((APP/'lumileaf').rglob('*'))
           if f.is_file() and f.suffix in ('.py','.md','.json') and '__pycache__' not in f.parts}
    if not files:
        raise ValueError('No source code found')
    with start.open('x',encoding='utf-8') as out:
        json.dump(dict(started=stamp(),model=MODEL,cases=ids,workers_per_side=args.workers,intent_only=args.intent,
            sha256_questions=sha(CASES),sha256_corpus=sha(ROOT/'corpus.json'),lumileaf_files=files),
            out,ensure_ascii=False,indent=2)
    with ThreadPoolExecutor(max_workers=args.workers) as pr, ThreadPoolExecutor(max_workers=args.workers) as du:
        sides=[(pr,'intent')] if args.intent else [(pr,'lumileaf'),(du,'duanyan')]
        futures=[pool.submit(work,cid,side) for cid in ids for pool,side in sides]
        for f in as_completed(futures):
            print(stamp(),f.result() if not f.exception() else str(f.exception())[:120],flush=True)
    if args.intent:
        return int(any(f.exception() or f.result()[2]!='classified' for f in futures))
    report=evaluate(ROOT/'cases',RUNS)
    save(report, ROOT/'reports/automatic')
    check=verify(ROOT,PDF,APP)
    check['finished']=stamp()
    write(ROOT/'verification/results.json',check)
    print(check['validated_records'],len(report['paired_ids']),check['errors'][:3])
    return int(not check['complete'] or len(report['paired_ids'])!=len(ids) or
               any(not r.get('model_calls') or not r.get('elapsed_s') for r in report['rows']))

if __name__=='__main__':
    sys.exit(main())
