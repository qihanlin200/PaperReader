"""Offline integrity checks for this benchmark bundle. Never loads models or credentials."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def contained(root, rel):
    path = (root / rel).resolve()
    require(root.resolve() in path.parents and path.is_file(), f'文件不存在或超出目录 {rel}')
    return path


def verify_record(root, expected, item, files):
    agent = item['agent']
    require(root.name == agent and item['case_id'] == expected['case_id'], '回执与目录不符')
    require(item['question'] == expected['question'], '原始题目不符')
    question = (root/'prompt.txt').read_text(encoding='utf-8')
    scope = '\n\n资料范围：仅使用当前任务提供的 18 篇 PDF，不联网检索，不修改原文件。请用中文直接给出完整回答。'
    require(question == item['submitted_question'] == expected['question'] + scope, '实际请求不符')
    require(item.get('model_calls') is None or (type(item['model_calls']) is int and item['model_calls']>=0), '请求计数非法')
    require(item['verified'] is True, '执行端未能确认材料版本')
    require(item['status'] in ('completed','partial','withheld','failed'), '未知交付状态')
    published = item['status'] in ('completed', 'partial')
    require(bool(item.get('report_file')) == published, '交付状态与正式正文不符')
    report = contained(root, item['report_file']) if published else None
    content = report.read_text(encoding='utf-8') if report else ''
    require(not published or content.strip(), '正式正文为空')
    row = {k: item.get(k) for k in ('agent','case_id','model','status','elapsed_s','model_calls',
                                   'input_tokens','output_tokens','cached_input_tokens','reasoning_output_tokens')}
    row.update(prompt_sha256=digest(root/'prompt.txt'),report_sha256=digest(report) if report else None,
               result_sha256=digest(root/'result.json'), chars=len(content))
    if agent == 'paperreader':
        workflow = read(root/'workflow.json')
        usage = read(root/'timing.json')
        require(abs(item['elapsed_s'] - usage['timing']['elapsed_ms']/1000) < 2, 'PaperReader 耗时不符')
        requests = usage['timing']['requests']
        n = item['model_calls']
        require(n == usage['usage']['model_calls'] == len(requests), 'PaperReader 请求计数不符')
        require(usage['usage']['searches']==0, 'PaperReader 额外检索')
        for field,receipt in [('input_tokens','prompt_tokens'),('output_tokens','completion_tokens')]:
            if item.get(field) is not None:
                require(sum(r['usage'][receipt] for r in requests)==item[field], 'token 回执不符')
        pub = workflow.get('publication') or {}
        require(published == bool(pub),'PaperReader 发布凭据不符')
        if published:
            # Same canonical JSON digest used by paperreader.research_agent.storage.content_id.
            answer_id = hashlib.sha256(json.dumps(content,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
            require(pub['answer_id'] == answer_id and content == (root/'answer.txt').read_text(encoding='utf-8'),
                    '正文与发布凭据不符')
            cited = {int(x) for x in re.findall(r'【E([1-9][0-9]*)】',content)}
            require(cited == set(pub['cited']), '正文与发布时引用集合不符')
            for ref in cited:
                source = item['citations']['E'+str(ref)]
                info = files[source['file']]
                require(source['sha256']==info['sha256'] and 1<=source['page']<=info['pages'], '引文指向无效页')
            row['cited_originals'] = len(cited)
        row['final_reviews'] = len(workflow.get('final_reviews',[]))
        row['review_request_seconds'] = round(sum(r['elapsed_ms'] for r in requests if r.get('audit'))/1000,3)
        row['id'] = item['run_id']
    else:
        receipt = read(root/'receipt.json')
        session, metrics = receipt['session'], receipt.get('metrics',{})
        if session.get('updated_at') and session.get('created_at'):
            from datetime import datetime
            seconds=(datetime.fromisoformat(session['updated_at'])-datetime.fromisoformat(session['created_at'])).total_seconds()
            require(abs(seconds-item['elapsed_s'])<=.001, '端砚耗时不符')
        require(session['session_id']==item['session_id'], '端砚会话不符')
        require(session.get('model')==item['model'], '端砚模型名不符')
        require(item.get('model_calls')==metrics.get('model_requests'), '端砚请求计数不符')
        if published:
            require(session.get('last_turn_status')=='succeeded' or receipt.get('state')=='done',
                    '没有成功回执')
            original = contained(root, item['report_source'])
            require(original.read_text(encoding='utf-8')==content,'正文与返回文件不符')
        for artifact in item.get('artifacts',[]):
            require(digest(contained(root,artifact['file']))==artifact['sha256'],'端砚产物摘要不符')
        tokens = session.get('codex_token_usage_total') or {}
        for field in ['input_tokens','output_tokens','cached_input_tokens','reasoning_output_tokens']:
            require(item.get(field)==tokens.get(field), '端砚 token 回执不符')
        row['id']=item['session_id']
    return row


def verify(root, pdfs=None, project=None):
    start = read(root/'verification/start.json')
    for rel, expected in read(root/'verification/frozen.json')['hashes'].items():
        require(digest(contained(root,rel))==expected, f'冻结的评测输入变化 {rel}')
    qs = root/'cases/questions.jsonl'
    require(digest(qs)==start['sha256_questions'], '题目变化')
    require(digest(root/'corpus.json')==start['sha256_corpus'],'语料清单变化')
    require(read(root/'cases/corpus.json')==read(root/'corpus.json'),'题目和实验材料清单不符')
    corpus = read(root/'corpus.json')['documents']
    manifest=root/'verification/execution-manifest.json'
    require(read(manifest)==corpus,'实跑清单与题目材料不一致')
    files = {x['file']:x for x in corpus}
    require(len(files)==len({x['sha256'] for x in corpus})==18 and sum(x['pages'] for x in corpus)==901,
            '语料规模异常')
    if pdfs:
        for name, row in files.items():
            require(digest(contained(pdfs,name))==row['sha256'], f'源文件变化 {name}')
    if project:
        for name, h in start['paperreader_files'].items():
            require(digest(contained(project,name))==h, f'工作区文件变化 {name}')
    data = [json.loads(x) for x in qs.read_text(encoding='utf-8').splitlines() if x.strip()]
    require([r['case_id'] for r in data]==start['cases'] and len(data)==11,'题号不符')
    rows, errors = [], []
    for case in data:
        cid = case['case_id']
        pair = []
        for name in ['paperreader','duanyan']:
            where = root/'runs'/cid/name
            try:
                item=read(where/'result.json')
                require(item['question_file_hash']==start['sha256_questions'],'执行题单哈希不符')
                require(item.get('corpus_hash')==digest(manifest),'实跑引用的语料清单与留档不同')
                require(item.get('model')==start['model'], '模型与启动配置不一致')
                row=verify_record(where,case,item,files)
                pair.append(row)
                rows.append(row)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                errors.append(f'{cid} {name} {exc}')
        if len(pair)==2:
            for k in ('prompt_sha256','model'):
                if pair[0][k]!=pair[1][k]:
                    errors.append(f'{cid} {k} 不同')
    if len(set(row['id'] for row in rows))!=len(rows):
        errors.append('多条记录复用了相同运行编号')
    return dict(complete=len(rows)==2*len(data) and not errors,validated_records=len(rows),
                source_pdf_hashes_rechecked=bool(pdfs),paperreader_files_rechecked=bool(project),
                outcomes=dict(Counter(r['status'] for r in rows)),rows=rows,errors=errors)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=ROOT)
    parser.add_argument('--pdfs',type=Path)
    parser.add_argument('--project',type=Path)
    parser.add_argument('--out',type=Path)
    args=parser.parse_args()
    result=verify(args.root,args.pdfs,args.project)
    if args.out:
        args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(0 if result['complete'] else 1)
