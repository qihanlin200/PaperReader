"""Score automatic routing independently of forced report generation."""
import json

from .evaluate import freeze, load, sha
from .suite import IDS, check, require


def observation(folder, key, question, model, hashes):
    row = load(folder/"result.json")
    started = load(folder/"started.json")
    state = load(folder/"workflow.json")
    usage = load(folder/"timing.json")["usage"]
    models = load(folder/"models.json")
    require((folder/"prompt.txt").read_text(encoding="utf8") == question, "题目被改写")
    for record in (started, row):
        require(record["case_id"] == key and record["agent"] == "intent" and record["model"] == model
                and record["run_id"] == row["run_id"] and record["force_research"] is False
                and record["question"] == record["submitted_question"] == question
                and record["question_file_hash"] == hashes["cases/questions.jsonl"]
                and record["corpus_hash"] == hashes["verification/execution-manifest.json"]
                and record["source_count"] == 18, "输入或运行配置不匹配")
    require(row["status"] == "classified" and row["raw_status"] == "已停止" and row["verified"]
            and row["evidence_count"] == usage["searches"] == 0 and not state.get("tasks")
            and not state.get("draft") and not (folder/"report.md").exists(), "未在意图节点正常停止")
    require(usage["model_calls"] == row["model_calls"] == len(models) > 0
            and all(m["model"] == model for m in models) and not models[-1]["failed"], "模型记录不完整")
    fields = ("mode", "purpose", "initial_action", "phase", "source")
    require(all(row[k] == state.get(k) for k in fields) and row["mode"], "分流记录不一致")
    return {k: row[k] for k in fields + ("elapsed_s", "model_calls", "input_tokens", "output_tokens")}


def score_intent(root, out, pdfs=None):
    suite = check()
    grading, fingerprints = freeze(root/"cases")
    start = load(root/"verification/start.json")
    require(start["intent_only"] is True and tuple(start["cases"]) == tuple(grading) == IDS
            and suite["fingerprints"] == fingerprints, "批次类型或题库不匹配")
    hashes = load(root/"verification/frozen.json")["hashes"]
    for name, h in hashes.items():
        require(sha((root/name).read_bytes()) == h, "批次文件被修改 " + name)
    docs = load(root/"verification/execution-manifest.json")
    require(docs == load(root/"cases/corpus.json")["documents"], "论文名单不一致")
    if pdfs:
        for doc in docs:
            require(sha((pdfs/doc["file"]).read_bytes()) == doc["sha256"], "PDF 版本不匹配")
    rows = []
    for key, spec in grading.items():
        expected = suite["cases"][key]
        row = dict(case_id=key, question=spec["question"], expected_mode=expected["mode"],
                   expected_purpose=expected["purpose"])
        try:
            row.update(observation(root/"runs"/key/"intent", key, spec["question"], start["model"], hashes))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            row["error"] = str(exc)
        row["mode_hit"] = row.get("mode") == row["expected_mode"]
        row["purpose_hit"] = row.get("purpose") == row["expected_purpose"]
        row["joint_hit"] = row["mode_hit"] and row["purpose_hit"]
        rows.append(row)
    result = dict(total=len(rows), model=start["model"], rows=rows, fingerprints=fingerprints,
                  verified=sum("error" not in r for r in rows),
                  **{k+"_hits": sum(r[k+"_hit"] for r in rows) for k in ("mode", "purpose", "joint")})
    lines = ["# Context18 自动意图识别", "",
             f"{start['model']} · 18 篇论文 · 11 道原题 · 独立会话 · 关闭强制研究 · 分流后停止", "",
             "所有题都应进入研究模式。缺失或无效记录按未命中计入分母。本组无法衡量普通对话被误判为研究的比例。", ""]
    for name, k in (("有效记录", "verified"), ("进入研究", "mode_hits"), ("研究目的", "purpose_hits"),
                    ("两项均正确", "joint_hits")):
        lines.append(f"- {name} {result[k]}/{len(rows)}（{result[k]/len(rows):.1%}）")
    lines.extend(["", "| 用例 | 首轮动作 | 最终模式 | 预期目的 | 实际目的 | 命中两项 | 秒 | 调用 |",
                  "|---|---|---|---|---|---|---:|---:|"])
    for r in rows:
        values = [r.get(k) or "—" for k in ("case_id", "initial_action", "mode", "expected_purpose", "purpose")]
        values += ["是" if r["joint_hit"] else "否", r.get("elapsed_s", "—"), r.get("model_calls", "—")]
        lines.append("| " + " | ".join(map(str, values)) + " |")
    lines.extend(["", "apply 为方案设计，paper_review 为论文评议，general 在本组为机制解释。", ""])
    lines.extend(f"- {r['case_id']} {r['error']}" for r in rows if "error" in r)
    out.mkdir(parents=True, exist_ok=True)
    (out/"report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
    (out/"report.md").write_text("\n".join(lines)+"\n", encoding="utf8")
    return result
