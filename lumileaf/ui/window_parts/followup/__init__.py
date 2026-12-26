"""Followup behavior for the main window."""
from datetime import datetime, timezone
from threading import Event
from lumileaf.services.identity import KEYRING_SERVICE
from lumileaf.services.lazy import keyring
from lumileaf.services.network import complete
from lumileaf.ui.prompts.followup import FOLLOWUP_INSTRUCTION
from lumileaf.ui.prompts.intent import INTENT_INSTRUCTION, parse_intent
from lumileaf.services.themes import get_theme
from lumileaf.services.sessions import ensure_sessions
from lumileaf.services.retrieval import CITATION, PassageIndex, asks_about_assistant

class FollowupMixin:
    def set_send_button_running(self):
        self.send_button.setText("停止")
        self.send_button.setEnabled(True)
        self.read_button.setText("停止" if self.analysis_cancel is not None else "阅读")
        self.read_button.setEnabled(self.analysis_cancel is not None)

    def reset_send_button(self):
        self.send_button.setText("发送 ↑")
        self.send_button.setEnabled(True)
        self.read_button.setText("阅读")
        self.read_button.setEnabled(True)

    def interrupted_followup(self):
        if not self.paper:
            return None
        session = ensure_sessions(self.paper)
        messages = session['messages']
        if messages and messages[-1].get('role') == 'assistant' and messages[-1].get('resume'):
            return messages[-1]
        return None

    def update_submission_status(self, paper, text):
        feedback = self.paper_runtime(paper).get('submission_feedback')
        if feedback is None:
            return
        feedback['text'] = text
        if self.paper is paper:
            self.render_chat(follow_latest=True)

    def submit_request(self):
        if not self.paper:
            self.error("请先导入或打开一篇论文。")
            return
        if self.busy or not self.question.toPlainText().strip():
            return
        question = self.question.toPlainText().strip()
        paper = self.paper
        quoted = bool(self.quote) and not self.quote.startswith('[来源：AI 分析')
        quote, quote_passage = self.quote, self.quote_passage
        state = self.paper_runtime(paper)
        cancel = Event()
        self.router_cancel = cancel
        self.set_send_button_running()
        try:
            key = keyring.get_password(KEYRING_SERVICE, self.config.get("key_account", "api")) or ""
        except Exception as exc:
            self.router_cancel = None
            self.reset_send_button()
            self.error(str(exc))
            return
        config = dict(self.config)
        full_record = paper.get('analyses', {}).get('full', {})
        full_report = full_record.get('report', '') if full_record.get('complete') else ''
        messages = [
            {"role": "system", "content": INTENT_INSTRUCTION},
            {"role": "user", "content": f"PDF 选区：{'有' if quoted else '无'}\n已有完整全文精读报告：{'是' if full_report else '否'}\n引用的分析内容：{quote if not quoted else ''}\n用户输入：{question}"},
        ]

        def route(response):
            state['router_cancel'] = None
            try:
                intent, target = parse_intent(response)
                if quoted and intent != 'continue':
                    intent = 'followup'
                if intent == 'continue':
                    analysis = paper.get('analyses', {})
                    candidates = [(v.get('interrupted_at', ''), 'analysis', mode)
                                  for mode, v in analysis.items() if v.get('resume') and not v.get('complete')]
                    session = ensure_sessions(paper)
                    last = session['messages'][-1] if session['messages'] else None
                    followup = last if last and last.get('resume') else None
                    if followup:
                        candidates.append((followup['resume'].get('interrupted_at', ''), 'followup', None))
                    if target != 'auto':
                        candidates = [item for item in candidates if item[1] == target]
                    if not candidates:
                        raise ValueError("没有可继续的中断任务。")
                    _, kind, mode = max(candidates)
                    state['submission_feedback']['intent'] = '继续分析' if kind == 'analysis' else '继续追问'
                    self.update_submission_status(paper, f"已识别为{state['submission_feedback']['intent']}，正在恢复任务…")
                    if kind == 'analysis':
                        self.analyze(mode=mode, resume_reading=True, paper=paper)
                    else:
                        self.continue_followup(followup, instruction=question, paper=paper)
                elif intent in ('quick', 'full', 'deep'):
                    state['submission_feedback']['intent'] = {'quick': 'AI 快读分析', 'full': 'AI 全文精读', 'deep': 'AI 分段精读'}[intent]
                    self.update_submission_status(paper, f"已识别为{state['submission_feedback']['intent']}，正在启动…")
                    self.analyze(mode=intent, paper=paper, instruction=question,
                                 previous_report=full_report if intent == 'deep' else '')
                else:
                    state['submission_feedback']['intent'] = '论文追问'
                    self.update_submission_status(paper, "已识别为论文追问，正在检索原文…")
                    self.ask(paper=paper, question=question, quote=quote, quote_passage=quote_passage,
                             consume_composer=False)
                if self.paper is paper:
                    if not state.get('busy'):
                        self.reset_send_button()
            except Exception:
                if self.paper is paper: self.reset_send_button()
                raise

        def stopped():
            state['router_cancel'] = None
            if self.paper is paper: self.reset_send_button()

        def failed(_):
            stopped()

        state['submission_feedback'] = {
            'question': question, 'session_id': ensure_sessions(paper)['id'],
            'text': '消息已发送，正在识别意图，等待模型响应…',
            'intent': '', 'active': True,
        }
        started = self.task(
            lambda emit: complete(config, key, messages, on_chunk=emit, cancel=cancel), route,
            on_chunk=lambda _text: None, on_error=failed,
            request_label='意图识别', cancel=cancel, on_stop=stopped, paper=paper,
        )
        if started:
            self.question.clear()
            self.clear_quote()
            state.update(question='', quote='', quote_passage=None)
            self.render_chat(follow_latest=True)
        else:
            state.pop('submission_feedback', None)
            stopped()

    def ask_about_analysis(self, text):
        if not self.paper or not text.strip(): return
        self.quote = "[来源：AI 分析，需结合论文核对]\n" + text.strip()
        self.quote_passage = None
        self.quote_label.set_markdown(self.quote)
        self.quote_box.show()
        self.question.setFocus()
        self.statusBar().showMessage("已引用 AI 分析内容，请输入问题后发送。")

    def clear_quote(self):
        self.quote = ""; self.quote_label.set_markdown("未引用选区")
        self.quote_passage = None
        self.quote_box.hide()

    def toggle_ask(self):
        cancel = self.router_cancel or self.analysis_cancel or self.chat_cancel
        if cancel is None:
            self.submit_request()
            return
        cancel.set()
        self.send_button.setText("停止中…")
        self.send_button.setEnabled(False)
        if self.analysis_cancel is not None:
            self.read_button.setText("停止中…")
            self.read_button.setEnabled(False)

    def ask(self, *, paper=None, question=None, quote=None, quote_passage=None,
            consume_composer=True):
        paper = paper if paper is not None else self.paper
        if not paper:
            self.chat.set_markdown(f"### {self.reading_assistant_name}\n\n请先导入或打开一篇论文，再使用论文追问。")
            return
        state = self.paper_runtime(paper)
        if state.get('busy'): return
        question = self.question.toPlainText().strip() if question is None else question
        if not question: return
        quote = self.quote if quote is None else quote
        if consume_composer and quote_passage is None and self.paper is paper:
            quote_passage = self.quote_passage
        status = self.status_for(paper, 'chat')
        pack = get_theme(self.profile_config["theme"])
        prompt = (f"引用选区：{quote}\n\n" if quote else "") + question
        standalone = not quote and asks_about_assistant(question)
        skill_id = None if standalone else state.get("reading_skill")
        instruction = FOLLOWUP_INSTRUCTION
        evidence_header = "以下是论文资料。除标注为用户手动选区的片段外，均由应用自动检索。\n\n"
        question_header = "以下是用户的问题。\n\n"
        recent_messages = [] if standalone else paper["messages"][-6:]
        history = [{"role": m["role"], "content": CITATION.sub("", self.answer_with_page_numbers(m)[:6000])}
                   for m in recent_messages]
        context, sources = "", {}
        try:
            if not standalone:
                if self.paper is paper:
                    if self.passage_index is None: self.passage_index = PassageIndex(self.doc)
                    index = self.passage_index
                else:
                    from lumileaf.services.lazy import fitz
                    with fitz.open(self.library.pdf_path(paper)) as doc:
                        index = PassageIndex(doc)
                if not index.passages:
                    raise ValueError("PDF 无可提取文本，首版不支持 OCR。")
                context, sources = index.context(
                    question, 30000, selection=quote_passage, quote=quote,
                )
        except Exception as exc: self.error(str(exc)); return
        messages = [{"role": "system", "content": instruction}]
        user_content = evidence_header + context + question_header + prompt if context else prompt
        messages += history + [{"role": "user", "content": user_content}]
        chunks = []
        session = ensure_sessions(paper)
        status_context = (paper["id"], session["id"], len(session["messages"]))
        status.set_context(status_context)
        self.chat_drafts[paper["id"]] = (prompt, "正在等待模型响应…", pack.assistant_name, sources)
        if self.paper is paper: self.render_chat(follow_latest=True)
        def display_draft():
            self.chat_drafts[paper["id"]] = (prompt, "".join(chunks), pack.assistant_name, sources)
            if self.paper is paper: self.render_chat()
        render_timer = self.stream_render_timer(self.chat, display_draft)
        def progress(text):
            chunks.append(text)
            if not render_timer.isActive(): render_timer.start()
        def save_answer(text, success, *, partial=""):
            status_record = status.records.get(status_context)
            paper["messages"] += [
                {"role": "user", "content": prompt, "question": question},
                {"role": "assistant", "content": text, "theme_id": pack.identifier,
                 "assistant_name": pack.assistant_name,
                 "citations": {tag: sources[tag] for tag in set(CITATION.findall(text)) if tag in sources},
                 **({"resume": {"messages": messages, "partial": partial, "reading_skill": skill_id,
                                "sources": sources, "question": question,
                                "profile": [profile_id, model_name],
                                "theme_id": pack.identifier,
                                "interrupted_at": datetime.now(timezone.utc).isoformat()}}
                    if not success else {}),
                 **({"request_status": dict(status_record)} if status_record else {})},
            ]
            session = ensure_sessions(paper)
            if session["title"] == "新会话": session["title"] = question[:60]
            self.library.save(paper)
            self.chat_drafts.pop(paper["id"], None)
            state.pop('submission_feedback', None)
            if self.paper is paper:
                self.refresh()
        cancel = Event()
        profile_id, model_name = self.config.get('id'), self.config['model']
        def reset_controls():
            render_timer.stop(); render_timer.deleteLater()
            state['chat_cancel'] = None
            if self.paper is paper: self.reset_send_button()
        def done(text):
            reset_controls()
            save_answer(text, True)
        def failed(error):
            reset_controls()
            save_answer("**生成中断，可输入“继续”恢复。**\n\n" + "".join(chunks), False,
                        partial="".join(chunks))
        def stopped():
            reset_controls()
            save_answer("**已停止，可输入“继续”恢复。**\n\n" + "".join(chunks), False,
                        partial="".join(chunks))
        state['chat_cancel'] = cancel
        if self.paper is paper: self.set_send_button_running()
        if self.ai(messages, done, progress, failed, request_status=status,
                   request_label='论文追问', theme=pack.identifier, reading_skill=skill_id, question=question,
                   cancel=cancel, on_stop=stopped, paper=paper):
            if consume_composer:
                if self.paper is paper:
                    self.question.clear(); self.clear_quote()
                state.update(question='', quote='', quote_passage=None)
        elif state.get('chat_cancel') is cancel:
            reset_controls()

    def continue_followup(self, answer, *, instruction="继续刚才的回答", paper=None):
        """Continue the last interrupted reply in its existing session entry."""
        paper = paper if paper is not None else self.paper
        state = self.paper_runtime(paper)
        if not answer or state.get('busy'):
            return
        status = self.status_for(paper, 'chat')
        resume = answer['resume']
        if resume['profile'] != [self.config.get('id'), self.config['model']]:
            raise ValueError("继续追问需要使用原来的模型配置。")
        partial = resume['partial']
        messages = list(resume['messages'])
        if partial:
            messages.append({"role": "assistant", "content": partial})
        messages.append({"role": "user", "content":
                         "请从上次中断的位置继续回答，不要重复已经回答的内容。\n"
                         "用户的续答要求：" + instruction})
        chunks = []
        session = ensure_sessions(paper)
        status.set_context((paper['id'], session['id'], len(session['messages']) - 2))
        cancel = Event()
        state['chat_cancel'] = cancel
        if self.paper is paper: self.set_send_button_running()

        def progress(text):
            chunks.append(text)
            answer['content'] = partial + ''.join(chunks)
            if self.paper is paper:
                self.render_chat()

        def finish(*, stopped=False):
            state['chat_cancel'] = None
            if self.paper is paper: self.reset_send_button()
            combined = partial + ''.join(chunks)
            answer['content'] = (("**已停止，以下为部分结果**\n\n" if stopped else "") + combined)
            if stopped:
                resume['partial'] = combined
                resume['interrupted_at'] = datetime.now(timezone.utc).isoformat()
            else:
                answer.pop('resume', None)
            answer['citations'] = {tag: resume['sources'][tag]
                                   for tag in set(CITATION.findall(combined)) if tag in resume['sources']}
            self.library.save(paper)
            if self.paper is paper:
                self.refresh()

        def failed(_):
            finish(stopped=True)

        skill_id = resume.get("reading_skill")
        if skill_id != state.get("reading_skill"):
            skill_id = None
        if not self.ai(messages, lambda _: finish(), progress, failed,
                       request_status=status, request_label='论文追问',
                       theme=resume['theme_id'], cancel=cancel,
                       reading_skill=skill_id, question=resume.get('question', ''),
                       on_stop=lambda: finish(stopped=True), paper=paper):
            state['chat_cancel'] = None
            if self.paper is paper: self.reset_send_button()
