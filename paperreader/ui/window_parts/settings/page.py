from paperreader.ui.window_parts.jobs import Job
from paperreader.ui.settings import open_settings, build_model_settings
from paperreader.services.profiles import active_profile


class SettingsPageMixin:
    def refresh_models(self):
        self.model_selector.blockSignals(True); self.model_selector.clear()
        for profile in self.profile_config["profiles"]:
            self.model_selector.addItem(profile["name"] + (" · " + profile["model"] if profile["model"] else ""), profile["id"])
        self.model_selector.setCurrentIndex(self.model_selector.findData(self.profile_config["active_id"]))
        self.model_selector.blockSignals(False)
        if self.research_workspace is not None:
            self.research_workspace.refresh_models()

    def select_model(self, index):
        identifier = self.model_selector.itemData(index)
        if not identifier: return
        previous = self.profile_config["active_id"]
        self.profile_config["active_id"] = identifier
        try: self.library.save_config(dict(self.library.config(), **self.profile_config))
        except Exception as exc:
            self.profile_config["active_id"] = previous; self.refresh_models(); self.error(str(exc)); return
        self.config = active_profile(self.profile_config)

    def settings(self):
        return open_settings(self)

    def build_model_settings(self, dialog, form):
        return build_model_settings(self, dialog, form, Job)
