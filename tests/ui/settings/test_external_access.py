from unittest.mock import patch
from PySide6.QtWidgets import QMessageBox, QPushButton

from lumileaf.services.external_access import AccessStore
from lumileaf.ui.external_access import AccessDialog, approval_dialog, request_summary
from tests.ui.base import WindowTestCase


class ExternalAccessTests(WindowTestCase):
    def test_consent_names_the_paper_and_mode_locally(self):
        request = dict(action="analyze", details={"id": self.paper["id"], "mode": "quick"})
        summary = request_summary(request, self.library.root)
        self.assertIn(self.paper["title"], summary)
        self.assertIn("快速阅读", summary)
        self.assertNotIn(self.paper["id"], summary)

    def test_consent_buttons(self):
        for paired in (True, False):
            dialog = approval_dialog(dict(client="Example", channel="CLI", action="doctor", details={},
                                          scopes=["catalog"], paired=paired))
            buttons = {b.text(): b for b in dialog.findChildren(QPushButton)}
            self.assertTrue(buttons["拒绝"].isDefault())
            self.assertEqual("始终允许" in buttons, paired)
            buttons["仅允许本次"].click()
            self.assertEqual(dialog.result(), 10)

    def test_persist_gate_revoke_and_history(self):
        view = AccessDialog(self.window.library.root, self.window)
        self.assertFalse(view.save.isEnabled())
        client = view.store.pair("Codex")
        view.refresh()
        self.assertEqual(view.options["catalog"].currentData(), "ask")
        view.options["catalog"].setCurrentIndex(1)
        view.save.click()
        self.assertEqual(view.store.clients()[0]["rules"], {"catalog": "allow"})
        view.gate.click()
        self.assertFalse(view.store.gate()[0])
        view.store.audit("Codex", "MCP", "doctor", "拒绝")
        view.refresh()
        self.assertEqual(view.history.item(0, 3).text(), "doctor")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            view.remove.click()
        self.assertFalse(view.store.key_path(client).exists())
        self.assertFalse(view.save.isEnabled())

    def test_service_search_and_global_toggle(self):
        self.window.toggle_skills()
        panel = self.window.skill_library
        panel.open_tab("mcp", ("entry", "mcp.lumileaf"))
        panel.search.setText("LumiLeaf MCP Server")
        self.app.processEvents()
        self.assertEqual(panel.catalog.count(), 1)
        self.assertIn("授权管理", [button.text() for button in panel.panel.findChildren(QPushButton)])
        panel.catalog.itemWidget(panel.catalog.item(0)).toggle.click()
        self.assertFalse(AccessStore(self.window.library.root).gate()[0])
        self.assertFalse(panel.options(panel.items["mcp.lumileaf"])["enabled"])
