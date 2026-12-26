class SkillsPageMixin:
    def manage_codex_skills(self):
        self.toggle_skills()
        self.skill_library.scope = 0
        self.skill_library.open_tab("method")
        self.skill_library.search.setText("Codex")

    def toggle_skills(self):
        if self.skill_library is not None and self.workspace_stack.currentWidget() is self.skill_library:
            self.show_reader()
            return
        if self.skill_library is None:
            from lumileaf.ui.skill_library import SkillLibrary
            self.skill_library = SkillLibrary(self)
            self.workspace_stack.addWidget(self.skill_library)
        elif not (self.skill_library.editing or self.skill_library.creating):
            self.skill_library.reload(preferred=self.skill_library.current_key)
        self.workspace_stack.setCurrentWidget(self.skill_library)
