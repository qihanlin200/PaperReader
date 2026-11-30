"""Followup behavior for the main window."""
from datetime import datetime, timezone
from threading import Event
from paperreader.services.lazy import keyring
from paperreader.services.network import complete
from paperreader.ui.prompts.followup import FOLLOWUP_INSTRUCTION
from paperreader.ui.prompts.intent import INTENT_INSTRUCTION, parse_intent
from paperreader.services.themes import get_theme
from paperreader.services.sessions import ensure_sessions
from paperreader.services.retrieval import CITATION, PassageIndex, asks_about_assistant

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

    def submit_request(self):
        if not self.paper:
            self.error("请先导入或打开一篇论文。")
            return
        if self.busy or not self.question.toPlainText().strip():
            return
        question = self.question.toPlainText().strip()
        paper = self.paper
        quoted = bool(self.quote)
        cancel = Event()
        self.router_cancel = cancel
        self.set_send_button_running()
        try:
            key = keyring.get_password("PaperReader", self.config.get("key_account", "api")) or ""
        except Exception as exc:
            self.router_cancel = None
            self.reset_send_button()
            self.error(str(exc))
            return
        config = dict(self.config)
        messages = [
            {"role": "system", "content": INTENT_INSTRUCTION},
            {"role": "user", "content": f"PDF 选区：{'有' if quoted else '无'}\n用户输入：{question}"},
        ]

        def route(response):
            self.router_cancel = None
            if self.paper is not paper or self.question.toPlainText().strip() != question:
                self.reset_send_button()
                return
            try:
                intent, target = parse_intent(response)
                if quoted and intent != 'continue':
                    intent = 'followup'
                if intent == 'continue':
                    analysis = self.paper.get('analyses', {})
                    candidates = [(v.get('interrupted_at', ''), 'analysis', mode)
                                  for mode, v in analysis.items() if v.get('resume') and not v.get('complete')]
                    followup = self.interrupted_followup()
                    if followup:
                        candidates.append((followup['resume'].get('interrupted_at', ''), 'followup', None))
                    if target != 'auto':
                        candidates = [item for item in candidates if item[1] == target]
                    if not candidates:
                        raise ValueError("没有可继续的中断任务。")
                    _, kind, mode = max(candidates)
                    if kind == 'analysis':
                        self.analyze(mode=mode, resume_reading=True)
                    else:
                        self.continue_followup(followup, instruction=question)
                elif intent in ('quick', 'deep'):
                    self.analyze(mode=intent)
                else:
                    self.ask()
                if not self.busy:
                    self.reset_send_button()
                elif intent in ('quick', 'deep', 'continue'):
                    self.question.clear()
            except Exception as exc:
                self.reset_send_button()
                self.error(str(exc))

        def stopped():
            self.router_cancel = None
            self.reset_send_button()

        def failed(_):
            stopped()

        started = self.task(
            lambda emit: complete(config, key, messages, on_chunk=emit, cancel=cancel), route,
            on_chunk=lambda _text: None, on_error=failed,
            request_label='意图识别', cancel=cancel, on_stop=stopped,
        )
        if not started:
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

    def ask(self):
        if not self.paper:
            self.chat.set_markdown(f"### {self.reading_assistant_name}\n\n请先导入或打开一篇论文，再使用论文追问。")
            return
        if self.busy or not self.question.toPlainText().strip(): return
        question = self.question.toPlainText().strip(); paper = self.paper
        pack = get_theme(self.profile_config["theme"])
        prompt = (f"引用选区：{self.quote}\n\n" if self.quote else "") + question
        standalone = not self.quote and asks_about_assistant(question)
        instruction = FOLLOWUP_INSTRUCTION
        evidence_header = "以下是论文资料。除标注为用户手动选区的片段外，均由应用自动检索。\n\n"
        question_header = "以下是用户的问题。\n\n"
        recent_messages = [] if standalone else paper["messages"][-6:]
        history = [{"role": m["role"], "content": CITATION.sub("", self.answer_with_page_numbers(m)[:6000])}
                   for m in recent_messages]
        context, sources = "", {}
        try:
            if not standalone:
                if self.passage_index is None:
                    self.passage_index = PassageIndex(self.doc)
                if not self.passage_index.passages:
                    raise ValueError("PDF 无可提取文本，首版不支持 OCR。")
                context, sources = self.passage_index.context(
                    question, 30000, selection=self.quote_passage, quote=self.quote,
                )
        except Exception as exc: self.error(str(exc)); return
        messages = [{"role": "system", "content": instruction}]
        user_content = evidence_header + context + question_header + prompt if context else prompt
        messages += history + [{"role": "user", "content": user_content}]
        chunks = []
        session = ensure_sessions(paper)
        status_context = (paper["id"], session["id"], len(session["messages"]))
        self.chat_status.set_context(status_context)
        self.chat_drafts[paper["id"]] = (prompt, "正在等待模型响应…", pack.assistant_name, sources)
        self.render_chat(follow_latest=True)
        def display_draft():
            self.chat_drafts[paper["id"]] = (prompt, "".join(chunks), pack.assistant_name, sources)
            if self.paper is paper: self.render_chat()
        render_timer = self.stream_render_timer(self.chat, display_draft)
        def progress(text):
            chunks.append(text)
            if not render_timer.isActive(): render_timer.start()
        def save_answer(text, success, *, partial=""):
            status_record = self.chat_status.records.get(status_context)
            paper["messages"] += [
                {"role": "user", "content": prompt, "question": question},
                {"role": "assistant", "content": text, "theme_id": pack.identifier,
                 "assistant_name": pack.assistant_name,
                 "citations": {tag: sources[tag] for tag in set(CITATION.findall(text)) if tag in sources},
                 **({"resume": {"messages": messages, "partial": partial,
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
            if self.paper is paper:
                self.refresh()
        cancel = Event()
        profile_id, model_name = self.config.get('id'), self.config['model']
        def reset_controls():
            render_timer.stop(); render_timer.deleteLater()
            self.chat_cancel = None
            self.reset_send_button()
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
        self.chat_cancel = cancel
        self.set_send_button_running()
        if self.ai(messages, done, progress, failed, request_status=self.chat_status,
                   request_label='论文追问', theme=pack.identifier,
                   cancel=cancel, on_stop=stopped):
            self.question.clear(); self.clear_quote()
        elif self.chat_cancel is cancel:
            reset_controls()

    def continue_followup(self, answer, *, instruction="继续刚才的回答"):
        """Continue the last interrupted reply in its existing session entry."""
        if not answer or self.busy:
            return
        paper = self.paper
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
        self.chat_status.set_context((paper['id'], session['id'], len(session['messages']) - 2))
        cancel = Event()
        self.chat_cancel = cancel
        self.set_send_button_running()

        def progress(text):
            chunks.append(text)
            answer['content'] = partial + ''.join(chunks)
            if self.paper is paper:
                self.render_chat()

        def finish(*, stopped=False):
            self.chat_cancel = None
            self.reset_send_button()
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

        if not self.ai(messages, lambda _: finish(), progress, failed,
                       request_status=self.chat_status, request_label='论文追问',
                       theme=resume['theme_id'], cancel=cancel,
                       on_stop=lambda: finish(stopped=True)):
            self.chat_cancel = None
            self.reset_send_button()
