import os; os.environ.setdefault("GEMINI_MIN_INTERVAL_SECONDS", "0")
import json
import types
import unittest
from unittest.mock import patch

import pipeline
import prompts
import sheets_sync


class FakeWorksheet:
    def __init__(self, title: str, rows: list[list[str]]):
        self.title = title
        self.rows = [list(r) for r in rows]

    def get_all_values(self) -> list[list[str]]:
        return [list(r) for r in self.rows]

    def row_values(self, row_idx: int) -> list[str]:
        if 1 <= row_idx <= len(self.rows):
            return list(self.rows[row_idx - 1])
        return []

    def update(self, values, range_name=None):
        if values:
            if not self.rows:
                self.rows.append(list(values[0]))
            else:
                self.rows[0] = list(values[0])

    def update_cell(self, row_idx: int, col_idx: int, val: str):
        while len(self.rows) < row_idx:
            self.rows.append([])
        row = self.rows[row_idx - 1]
        while len(row) < col_idx:
            row.append("")
        row[col_idx - 1] = val

    def append_row(self, row: list[str], value_input_option=None):
        self.rows.append(list(row))

    def append_rows(self, rows: list[list[str]], value_input_option=None):
        for row in rows:
            self.rows.append(list(row))


class FakeSpreadsheet:
    def __init__(self, sheets: dict[str, FakeWorksheet]):
        self.title = "NodeXplorer_Tracker"
        self.sheets = sheets

    def worksheet(self, title: str) -> FakeWorksheet:
        return self.sheets[title]


class TestSheetsSchemaRegression(unittest.TestCase):
    def test_1_real_sheet_fields_and_legacy_aliases_map_to_prompts_and_brainstorm(self):
        queue_ws = FakeWorksheet(
            sheets_sync.TOPIC_QUEUE_TAB,
            [
                ["Seed_ID", "Target_Week", "Pillar", "Topic", "Angle", "Status"],
                ["SEED-001", "2026-W51", "Web Development", "Real topic observation", "Real angle thesis", "Queued"],
                ["SEED-002", "2026-W51", "AI & Machine Learning", "Prior backlog topic", "Old angle", "Published"],
            ],
        )
        fake_sh = FakeSpreadsheet({sheets_sync.TOPIC_QUEUE_TAB: queue_ws})

        with patch("sheets_sync._open_spreadsheet", return_value=fake_sh):
            snap = sheets_sync.get_topic_queue_snapshot()
            self.assertEqual(snap["next_seed_num"], 3)
            self.assertIn("Real topic observation", snap["existing_topics"])
            self.assertIn("Prior backlog topic", snap["existing_topics"])

            added = sheets_sync.append_scripted_seeds(
                [{"pillar": "Building with AI", "raw_idea": "Legacy brainstorm idea", "core_thesis": "Legacy thesis"}],
                start_seed_num=snap["next_seed_num"],
            )
            self.assertEqual(added, 1)
            self.assertEqual(queue_ws.rows[-1], ["SEED-003", queue_ws.rows[-1][1], "Building with AI", "Legacy brainstorm idea", "Legacy thesis", "Scripted"])

            queued = sheets_sync.fetch_queued_seeds(use_local=False)
            self.assertEqual(len(queued), 1)
            prompt = prompts.build_generation_prompt(queued[0])
            self.assertIn("Real topic observation", prompt)
            self.assertIn("Real angle thesis", prompt)

            # Legacy-only dict also maps cleanly into prompt
            legacy_prompt = prompts.build_generation_prompt({"seed_id": "SEED-LEGACY", "raw_idea": "Legacy raw", "core_thesis": "Legacy core"})
            self.assertIn("Legacy raw", legacy_prompt)
            self.assertIn("Legacy core", legacy_prompt)

    def test_2_rejects_queued_seeds_and_prompts_without_topic(self):
        queue_ws = FakeWorksheet(
            sheets_sync.TOPIC_QUEUE_TAB,
            [
                ["Seed_ID", "Target_Week", "Pillar", "Topic", "Angle", "Status"],
                ["SEED-010", "2026-W51", "Web Development", "", "Orphan angle", "Queued"],
                ["SEED-011", "2026-W51", "Web Development", "Valid topic", "Valid angle", "Queued"],
            ],
        )
        fake_sh = FakeSpreadsheet({sheets_sync.TOPIC_QUEUE_TAB: queue_ws})

        with patch("sheets_sync._open_spreadsheet", return_value=fake_sh):
            queued = sheets_sync.fetch_queued_seeds(use_local=False)
        self.assertEqual([s["seed_id"] for s in queued], ["SEED-011"])

        with self.assertRaises(ValueError):
            prompts.build_generation_prompt({"seed_id": "SEED-EMPTY", "pillar": "Web Development", "topic": "", "raw_idea": ""})

    def test_3_staging_headers_read_write_and_publication_date(self):
        queue_ws = FakeWorksheet(
            sheets_sync.TOPIC_QUEUE_TAB,
            [
                ["Seed_ID", "Target_Week", "Pillar", "Topic", "Angle", "Status"],
                ["SEED-001", "2026-W51", "Building with AI", "Agent evals", "Measure first", "Queued"],
            ],
        )
        # Existing staging sheet missing Slide_Direct_URLs and Published_Date initially
        staging_ws = FakeWorksheet(
            sheets_sync.STAGING_TAB,
            [
                ["Asset_ID", "Seed_ID", "Target_Week", "Pillar", "Hook_Title", "LinkedIn_Post", "Instagram_Caption", "X_Thread", "PDF_Ref", "Approval_Status"],
            ],
        )
        fake_sh = FakeSpreadsheet({sheets_sync.TOPIC_QUEUE_TAB: queue_ws, sheets_sync.STAGING_TAB: staging_ws})
        pack = types.SimpleNamespace(
            hook_title="Agent Evals",
            linkedin_post="LI body",
            instagram_caption="IG body",
            facebook_post="FB body",
            x_thread=["T1", "T2"],
        )

        with patch("sheets_sync._open_spreadsheet", return_value=fake_sh):
            asset_id = sheets_sync.push_generated_asset(
                seed={"seed_id": "SEED-001", "target_week": "2026-W51", "pillar": "Building with AI"},
                pack=pack,
                paths={"pdf_path": "out.pdf"},
                drive_info={"pdf_view_url": "https://drive.google.com/file/d/abc/view", "slide_direct_urls": ["https://img.test/1.jpg"]},
                approval_status="Needs Review",
            )
            self.assertEqual(asset_id, "ASSET-001")
            self.assertIn("Slide_Direct_URLs", staging_ws.rows[0])
            self.assertIn("Published_Date", staging_ws.rows[0])

            # Approve and verify fetch + mark_staging_row_published writes Published_Date
            status_idx = staging_ws.rows[0].index("Approval_Status") + 1
            staging_ws.update_cell(2, status_idx, "Approved")
            approved = sheets_sync.fetch_approved_staging_rows()
            self.assertEqual(len(approved), 1)
            self.assertEqual(approved[0]["pdf_ref"], "https://drive.google.com/file/d/abc/view")
            self.assertEqual(approved[0]["slide_direct_urls"], ["https://img.test/1.jpg"])
            self.assertEqual(json.loads(staging_ws.rows[1][staging_ws.rows[0].index("X_Thread")]), ["T1", "T2"])

            sheets_sync.mark_staging_row_published(approved[0]["row_idx"], "Published")
            pub_idx = staging_ws.rows[0].index("Published_Date")
            self.assertEqual(staging_ws.rows[1][staging_ws.rows[0].index("Approval_Status")], "Published")
            self.assertTrue(staging_ws.rows[1][pub_idx].endswith("UTC"))

    def test_4_full_pillar_rotation_when_last_pillar_has_no_candidates(self):
        # Last pillar was "AI & Machine Learning" (index 1); no queued seeds exist for it,
        # but candidates exist for "Web Development" (index 0) and "VR & Immersive Tech" (index 3).
        # Full rotation must pick "VR & Immersive Tech" next, NOT reset to "Web Development".
        queued = [
            {"seed_id": "SEED-A", "pillar": "Web Development", "topic": "Frontend"},
            {"seed_id": "SEED-B", "pillar": "VR & Immersive Tech", "topic": "WebXR"},
        ]
        selected = pipeline.select_rotated_seeds(queued, last_pillar="AI & Machine Learning", limit=1)
        self.assertEqual(selected[0]["seed_id"], "SEED-B")

        # Same full-order behavior for promote_next_scripted_seed
        queue_ws = FakeWorksheet(
            sheets_sync.TOPIC_QUEUE_TAB,
            [
                ["Seed_ID", "Target_Week", "Pillar", "Topic", "Angle", "Status"],
                ["SEED-001", "2026-W50", "AI & Machine Learning", "Done topic", "Done", "Published"],
                ["SEED-002", "2026-W51", "Web Development", "Next web", "Angle", "Scripted"],
                ["SEED-003", "2026-W51", "VR & Immersive Tech", "Next VR", "Angle", "Scripted"],
            ],
        )
        fake_sh = FakeSpreadsheet({sheets_sync.TOPIC_QUEUE_TAB: queue_ws})
        with patch("sheets_sync._open_spreadsheet", return_value=fake_sh):
            chosen = sheets_sync.promote_next_scripted_seed()
        self.assertEqual(chosen["seed_id"], "SEED-003")

    def test_5_get_last_processed_pillar_reads_staging_hub(self):
        staging_ws = FakeWorksheet(
            sheets_sync.STAGING_TAB,
            [
                ["Asset_ID", "Seed_ID", "Target_Week", "Pillar", "Hook_Title", "Approval_Status"],
                ["ASSET-001", "SEED-001", "2026-W50", "Web Development", "First", "Published"],
                ["ASSET-002", "SEED-002", "2026-W51", "Building with Tech", "Latest", "Needs Review"],
            ],
        )
        fake_sh = FakeSpreadsheet({sheets_sync.STAGING_TAB: staging_ws})
        with patch("sheets_sync._open_spreadsheet", return_value=fake_sh):
            last_pillar = pipeline._get_last_processed_pillar(use_local=False)
        self.assertEqual(last_pillar, "Building with Tech")


if __name__ == "__main__":
    unittest.main()
