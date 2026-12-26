"""Offline paired comparison. Textual coverage is distinct from human judgments."""
from pathlib import Path
import csv
import re
import secrets
from statistics import mean
from . import HERE, fingerprint, DOCS, SIDES, INDEX, digest, load, normalize, require, save, sha
from .live import validate

# Accept one document/page pair per citation, including full-width brackets and p./页 variants.
REF = re.compile(r"[\[【（(]\s*P\s*0*(\d{1,3})\s*[:：,，·/ ]\s*(?:pp?\.?|第)?\s*(\d{1,4})\s*页?\s*[\]】）)]", re.I)
LABELS = ["任务要点 1", "任务要点 2", "任务要点 3", "任务要点 4", "原文支持度", "结论与适用边界"]


def pattern(s):
    # Numbers in a rule must not match an unrelated larger number.
    return "|".join(r"(?<![\d.])"+re.escape(a)+r"(?!\d|\.\d)" if re.fullmatch(r"\d+(?:\.\d+)?", a)
                    else a for a in s.split("|"))


def locate(text, rule):
    parts = [pattern(a) for a in rule["near"]]
    events = sorted((m.start(), m.end(), k) for k, p in enumerate(parts) for m in re.finditer(p, text))
    latest = {}
    for start, end, k in events:
        latest[k] = start
        first = min(latest.values())
        if len(latest) == len(parts) and end-first <= 190:
            return first, end
    return None


def evaluate(case, answer):
    # Do not award points for repeated task text, bibliographies, or digits in page labels.
    body = re.split(r"(?m)^#{1,5}\s*(?:参考文献|参考资料|引用列表|references)\s*$", answer, flags=re.I)[0]
    body = body.replace(case["question"], "")
    refs, bad, chunks, position, cursor = [], [], [], 0, 0
    for match in REF.finditer(body):
        fragment = normalize(body[cursor:match.start()])
        position += len(fragment)
        chunks.append(fragment)
        i, p = map(int, match.groups())
        key = f"{i}.{p}"
        if not (1 <= i <= 18 and 1 <= p <= DOCS[i-1]["pages"]):
            bad.append(key)
        else:
            refs.append((key, position))
        cursor = match.end()
    text = "".join(chunks)+normalize(body[cursor:])
    checks, covered = [], set()
    for rule in case["criteria"]:
        loc = locate(text, rule)
        snippet = ""
        if loc:
            a, b = loc
            snippet = text[max(0,a-24):b+24]
            covered.update(k for k, pos in refs if a-150 <= pos <= b+150 and k in case["anchors"])
        checks.append(dict(label=rule["label"], hit=bool(loc), excerpt=snippet))
    hits = sum(t["hit"] for t in checks)
    alignment = len(covered)/len(case["anchors"])
    return dict(checks=checks, hits=hits, anchors=sorted(covered), invalid=bad,
                page_alignment=round(100*alignment, 2), coverage=round(20*hits+20*alignment, 2),
                refs=sorted(set(k for k,_ in refs)), chars=len(answer))


def read_row(root, b, cid, side):
    path = root/"runs"/cid/side
    row = dict(case=cid, side=side, category=INDEX[cid]["category"], difficulty=INDEX[cid]["difficulty"],
               valid=False)
    try:
        meta = load(path/"result.json")
        started = load(path/"started.json")
        require(isinstance(started, dict) and started.get("case") == cid and started.get("side") == side, "缺少启动回执")
        require(meta["case"] == cid and meta["side"] == side and meta["verified"] is True
                and meta["batch"] == sha(root/"batch.json")
                and meta["prompt"] == sha(path/"prompt.txt") == b["prompts"][cid]
                and all(meta[k] == v for k,v in started.items()), "原始回执不匹配")
        require(meta["answer"] == sha(path/"answer.md"), "答案被修改")
        answer = (path/"answer.md").read_text(encoding="utf8")
        require(answer.strip(), "空答案")
        row.update(evaluate(INDEX[cid], answer))
        row.update(valid=True, model=meta.get("model"), elapsed_s=meta.get("elapsed_s"),
                   calls=meta.get("model_calls"), answer_hash=meta["answer"])
        for k in ("input_tokens","output_tokens","cached_input_tokens"):
            row[k] = meta.get("usage",{}).get(k)
    except (KeyError, ValueError, OSError, TypeError) as e:
        row["error"] = "缺失记录" if isinstance(e, OSError) else str(e)
    return row


def pair_stats(pairs, key):
    values = [(a[key], b[key]) for a,b in pairs if a.get(key) is not None and b.get(key) is not None]
    if not values:
        return dict(n=0)
    diff = [b-a for a,b in values]
    return dict(n=len(values), duanyan=round(mean(a for a,b in values),2),
                gpt=round(mean(b for a,b in values),2), gpt_minus_duanyan=round(mean(diff),2),
                duanyan_higher=sum(d < 0 for d in diff), tied=diff.count(0), gpt_higher=sum(d > 0 for d in diff))


def blind(root, pairs, out):
    # Order is private, random and stable across repeated scoring. Do not share the key with reviewers.
    path = out/"private-order.json"
    order = load(path) if path.exists() else {}
    template = {}
    for a,b in pairs:
        cid = a["case"]
        case = INDEX[cid]
        order.setdefault(cid, list(SIDES)[::secrets.choice((1,-1))])
        text = [f"# {cid}", "", case["question"], "", "## 评审要点", ""]
        text.extend("- "+c["label"] for c in case["criteria"])
        text.extend(["", "原文参照　"+"、".join(case["anchors"])+"（文献号.物理页）", ""])
        template[cid] = {}
        for label, side in zip(("A","B"),order[cid]):
            answer = (root/"runs"/cid/side/"answer.md").read_text(encoding="utf8")
            text.extend(["## 回答 "+label, "", answer, ""])
            template[cid][label] = dict(scores=[None]*6, reason="", hash=digest(answer.encode()))
        (out/"blind").mkdir(exist_ok=True)
        (out/"blind"/(cid+".md")).write_text("\n".join(text),encoding="utf8")
    save(path,order)
    save(out/"blind/template.json",dict(labels=LABELS, reviews=template))
    return order,template


def apply_review(pairs, order, template, review):
    require(review["labels"] == LABELS and set(review["reviews"]) == set(template), "复核题目不完整")
    for pair in pairs:
        cid = pair[0]["case"]
        for row in pair:
            label = "AB"[order[cid].index(row["side"])]
            v = review["reviews"][cid][label]
            require(v["hash"] == template[cid][label]["hash"] == row["answer_hash"], "盲评版本不符")
            scores = v["scores"]
            require(len(scores)==6 and all(type(x) is int and x in (0,1,2) for x in scores)
                    and v["reason"].strip(), "缺少有效盲评或理由 "+cid)
            row.update(review_score=round(100*sum(scores)/12, 2),
                       review_detail=v)


def score(root, review=None, regrade=False):
    b = validate(root, regrade)
    rows = [read_row(root,b,c,s) for c in b["cases"] for s in SIDES]
    pairs = [(a,c) for a,c in zip(rows[::2],rows[1::2]) if a["valid"] and c["valid"]]
    out = root/"reports"
    out.mkdir(exist_ok=True)
    order,template = blind(root,pairs,out)
    if review:
        apply_review(pairs,order,template,load(review))
    metrics = ["coverage","hits","page_alignment","elapsed_s","input_tokens","output_tokens","calls"]
    if review:
        metrics.append("review_score")
    stats = {k:pair_stats(pairs,k) for k in metrics}
    groups = {}
    for field in ("category","difficulty"):
        for val in dict.fromkeys(r[field] for r in rows):
            subset = [pair for pair in pairs if pair[0][field] == val]
            groups[str(val)] = dict(total=sum(r[field]==val for r in rows)//2,
                                    **{k:pair_stats(subset,k) for k in metrics})
    report = dict(total=len(b["cases"]), paired=len(pairs), stats=stats, groups=groups, rows=rows,
                  scorer=sha(Path(__file__)), rubric=fingerprint(), regrade=regrade, batch=sha(root/"batch.json"))
    name = "reviewed" if review else "report"
    save(out/(name+".json"),report)
    with (out/(name+".csv")).open("w",encoding="utf-8-sig",newline="") as f:
        w = csv.DictWriter(f, fieldnames=["case","category","difficulty","side","model","valid","error",
                           *metrics,"chars","invalid","anchors"],extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    def fmt(v):
        return "—" if v is None else str(round(v,2) if isinstance(v, float) else v)
    lines = ["# Context50 双端对照", "", f"配对完成 {len(pairs)}/{len(b['cases'])}。仅完整配对进入均值。", "",
             "自动覆盖分由四项近邻文本匹配各 20 分和参考页对齐 20 分构成。它不能确认因果、否定、事实正确性或等效方案。无读数记为 —。", ""]
    if regrade:
        lines += ["本次按修订后的判据离线复评。题面及材料指纹未变，原始回执保留。", ""]
    for s in SIDES:
        delivered = [r for r in rows if r["valid"] and r["side"]==s]
        lines.append(f"- {s}　交付 {len(delivered)}/{len(b['cases'])}，模型 "+", ".join(sorted({str(r["model"]) for r in delivered})))
    lines += ["", "| 配对均值 | n | 端砚 | GPT | GPT − 端砚 |","|---|---:|---:|---:|---:|"]
    for k,label in zip(metrics,["自动覆盖 /100","要点 /4","参考页对齐 %","耗时 s","输入 tokens","输出 tokens","模型请求","人工复核 /100"]):
        lines.append("| "+label+" | "+" | ".join(fmt(stats[k].get(a)) for a in ("n","duanyan","gpt","gpt_minus_duanyan"))+" |")
    lines += ["","| 组别 | 配对 | 端砚覆盖 | GPT 覆盖 | 端砚高 / 平 / GPT 高 |",
              "|---|---:|---:|---:|---:|"]
    for k,g in groups.items():
        v = g["coverage"]
        title = ("难度 "+k) if k.isdigit() else k
        lines.append(f'| {title} | {v["n"]}/{g["total"]} | {fmt(v.get("duanyan"))} | {fmt(v.get("gpt"))} | '+
                     " / ".join(fmt(v.get(x)) for x in ("duanyan_higher","tied","gpt_higher"))+" |")
    lines += ["","| 题号 | 系统 | 覆盖 | 参考页 | 秒 | 漏匹配或异常 |","|---|---|---:|---|---:|---|"]
    for r in rows:
        miss = r.get("error") or "、".join(c["label"] for c in r["checks"] if not c["hit"])
        if r.get("invalid"):
            miss += " 页码越界 "+str(r["invalid"])
        link = f'[{r["side"]}](../runs/{r["case"]}/{r["side"]}/answer.md)' if r["valid"] else r["side"]
        lines.append(f'| {r["case"]} | {link} | {fmt(r.get("coverage"))} | {", ".join(r.get("anchors", []))} | {fmt(r.get("elapsed_s"))} | {miss} |')
    lines += ["", "参考页记为文献号.物理页。两侧底模、工具和计量方式可能不同。耗时含各自会话启动，恢复等待时留空。", ""]
    (out/(name+".md")).write_text("\n".join(lines), encoding="utf8")
    return report


def check_examples(out):
    """Exercise all rules with independent example answers and question-only controls."""
    examples = dict(l.split("\t") for l in (HERE/"references.tsv").read_text(encoding="utf8").splitlines())
    require(list(examples)==list(INDEX), "参考解与题号不匹配")
    book = (out/"题册.md").read_text(encoding="utf8")
    for cid, text in examples.items():
        case = INDEX[cid]
        cites = "".join(f"[P{int(i):02}:{p}]" for i,p in (a.split(".") for a in case["anchors"]))
        require(evaluate(case, text+cites)["coverage"] == 100, cid+" 正例未通过")
        require(evaluate(case, case["question"]+cites)["coverage"] == 0, cid+" 重复题面得分")
        marker = "\n"+case["question"]+"\n"
        book = book.replace(marker, marker+"\n参考解示例　"+text+"\n")
    (out/"题册.md").write_text(book, encoding="utf8")
