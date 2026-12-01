class ResearchPageMixin:
    def toggle_research(self):
        if self.workspace_stack.currentWidget() is self.research_workspace and self.research_workspace is not None:
            self.show_reader()
            return
        if (self.skill_library is not None and
                self.workspace_stack.currentWidget() is self.skill_library and
                not self.skill_library.confirm_leave()):
            return
        if self.research_workspace is None:
            from paperreader.ui.research import ResearchWorkspace
            try:
                self.research_workspace = ResearchWorkspace(self)
            except (OSError, ValueError) as exc:
                self.error("无法打开研究空间：" + str(exc))
                return
            self.workspace_stack.addWidget(self.research_workspace)
        self.workspace_stack.setCurrentWidget(self.research_workspace)
        self.research_rail_button.set_active(True)
        self.skills_rail_button.set_active(False)
        self.library_rail_button.set_active(False)
        self.library_rail_button.setToolTip("返回论文阅读")
