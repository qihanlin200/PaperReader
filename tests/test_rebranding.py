"""Verify upgrades without opening the user's real library or keychain."""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lumileaf.research_agent import agent_skills, capabilities, codex_skills
from lumileaf.services import identity, profiles


class UpgradeTests(unittest.TestCase):
    def test_library_and_keychain_stay_together(self):
        with TemporaryDirectory() as tmp, patch.object(
                identity, "user_data_dir", side_effect=lambda name, **kw: str(Path(tmp) / name)):
            new, old = Path(tmp) / "LumiLeaf", Path(tmp) / "PaperReader"
            self.assertEqual(identity.storage_identity(), (new, "LumiLeaf"))
            old.mkdir()
            (old / "library.sqlite3").touch()
            self.assertEqual(identity.storage_identity(), (old, "PaperReader"))
            self.assertFalse(new.exists())
            new.mkdir()
            (new / "library.sqlite3").touch()
            self.assertEqual(identity.storage_identity(), (new, "LumiLeaf"))

    def test_import_old_profiles_export_new_format(self):
        original = profiles.normalize_profiles({"model": "offline"})
        document = profiles.export_profiles(original)
        self.assertEqual(document["format"], "lumileaf-model-profiles")
        document["format"] = "paperreader-model-profiles"
        rows, active, _ = profiles.import_profiles(document)
        self.assertEqual(rows[0]["model"], "offline")
        self.assertEqual(rows[0]["id"], active)

    def test_existing_skills_and_connector_settings(self):
        text = agent_skills.render("custom", "Example", "Body", {
            "paperreader-editor": "stages", "paperreader-when": "old", "lumileaf-when": "new"})
        doc = agent_skills.parse(io.BytesIO(text.encode()))
        self.assertEqual(doc.metadata["lumileaf-editor"], "stages")
        self.assertEqual(doc.metadata["lumileaf-when"], "new")
        with TemporaryDirectory() as tmp:
            skills = Path(tmp) / "skills"
            bridge = skills / "paperreader"
            bridge.mkdir(parents=True)
            (bridge / "SKILL.md").write_text(agent_skills.render(
                "paperreader", "Old bridge", "Body", {"paperreader-bridge": "1"}))
            self.assertEqual(codex_skills.scan(skills), ({}, []))
            old = {"custom": {}, "layers": {"global": {"mcp.paperreader": {"enabled": False}}}}
            (skills / "capabilities.json").write_text(json.dumps(old))
            data = capabilities.load_profiles(tmp)
            self.assertEqual(data["layers"]["global"], {"mcp.lumileaf": {"enabled": False}})

    def test_legacy_reading_markers(self):
        from lumileaf.ui.math_render import FLOW_BLOCK
        from lumileaf.ui.note_cards import note_template, split_note_cards
        first = note_template("personal", "First")
        self.assertIn("lumileaf-note", first)
        cards = split_note_cards(first.replace("lumileaf-note", "paperreader-note") + note_template("personal", "Second"))
        self.assertEqual([card[3].strip() for card in cards], ["First", "Second"])
        for prefix in ("paperreader", "lumileaf"):
            self.assertIsNotNone(FLOW_BLOCK.search(f"```{prefix}-flow\nexample\n```"))
