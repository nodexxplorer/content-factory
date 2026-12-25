import os; os.environ.setdefault("GEMINI_MIN_INTERVAL_SECONDS", "0")
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import social_publisher
import telegram_notifier


class TestSocialPublisher(unittest.TestCase):
    def test_escape_linkedin_little_text_preserves_hashtags(self):
        raw = "Check (this) *now* #AI #WebDev"
        escaped = social_publisher._escape_linkedin_little_text(raw)
        self.assertEqual(escaped, r"Check \(this\) \*now\* #AI #WebDev")

    def test_ensure_linkedin_hashtags_appends_when_missing(self):
        out = social_publisher._ensure_linkedin_hashtags(
            commentary="Short post without tags",
            trending_hashtags=["#BuildInPublic", "AI"],
            pillar="Web Development",
        )
        self.assertIn("#BuildInPublic", out)
        self.assertIn("#AI", out)

    def test_facebook_skipped_when_unconfigured(self):
        with patch.dict(os.environ, {"FACEBOOK_ACCESS_TOKEN": "", "FACEBOOK_PAGE_ID": ""}, clear=False):
            res = social_publisher.publish_to_facebook_page("Hello")
        self.assertEqual(res["status"], "skipped")

    def test_facebook_publishes_with_slide_urls(self):
        photo_resp = MagicMock(ok=True)
        photo_resp.json.return_value = {"id": "photo_1"}
        feed_resp = MagicMock(ok=True)
        feed_resp.json.return_value = {"id": "page_post_1"}

        with (
            patch.dict(
                os.environ,
                {"FACEBOOK_ACCESS_TOKEN": "tok", "FACEBOOK_PAGE_ID": "123", "FACEBOOK_GRAPH_VERSION": "v26.0"},
                clear=False,
            ),
            patch("social_publisher.requests.post", side_effect=[photo_resp, feed_resp]) as mock_post,
        ):
            res = social_publisher.publish_to_facebook_page(
                message="Test FB post",
                slide_urls=["https://example.com/slide1.jpg"],
            )

        self.assertEqual(res, {"status": "published", "post_id": "page_post_1", "photos": 1})
        self.assertEqual(mock_post.call_count, 2)
        self.assertIn("/123/photos", mock_post.call_args_list[0].args[0])
        self.assertIn("/123/feed", mock_post.call_args_list[1].args[0])

    def test_facebook_falls_back_to_multipart_when_imgbb_fails(self):
        photo_resp = MagicMock(ok=True)
        photo_resp.json.return_value = {"id": "photo_local"}
        feed_resp = MagicMock(ok=True)
        feed_resp.json.return_value = {"id": "page_post_local"}

        with tempfile.TemporaryDirectory() as tmpdir:
            slide = Path(tmpdir) / "slide_01.jpg"
            slide.write_bytes(b"fake-jpg")

            with (
                patch.dict(
                    os.environ,
                    {
                        "FACEBOOK_ACCESS_TOKEN": "tok",
                        "FACEBOOK_PAGE_ID": "123",
                        "IMGBB_API_KEY": "bad-key",
                    },
                    clear=False,
                ),
                patch("cloud_storage._upload_to_imgbb", side_effect=RuntimeError("imgbb down")),
                patch("social_publisher.requests.post", side_effect=[photo_resp, feed_resp]) as mock_post,
            ):
                res = social_publisher.publish_to_facebook_page(
                    message="Fallback test",
                    slide_paths=[str(slide)],
                )

        self.assertEqual(res, {"status": "published", "post_id": "page_post_local", "photos": 1})
        self.assertIn("files", mock_post.call_args_list[0].kwargs)

    def test_dispatch_prefers_facebook_post_over_instagram_caption(self):
        with (
            patch("social_publisher.publish_to_webhook", return_value={"status": "skipped"}),
            patch("social_publisher.publish_to_instagram_carousel", return_value={"status": "skipped"}),
            patch("social_publisher.publish_to_facebook_page", return_value={"status": "published"}) as mock_fb,
            patch("social_publisher.publish_to_x_thread", return_value={"status": "skipped"}),
        ):
            social_publisher.dispatch_asset_everywhere(
                {
                    "linkedin_post": "LI",
                    "instagram_caption": "IG",
                    "facebook_post": "FB custom",
                    "x_thread": [],
                    "slide_direct_urls": ["https://example.com/1.jpg"],
                }
            )

        mock_fb.assert_called_once_with(
            message="FB custom",
            slide_urls=["https://example.com/1.jpg"],
            slide_paths=[],
        )

    def test_summarize_dispatch_status_detects_partial_failure(self):
        overall, doc = social_publisher.summarize_dispatch_status(
            {
                "webhook": {"status": "skipped"},
                "linkedin": {"status": "published", "post_id": "li-1"},
                "facebook": {"status": "error", "detail": "timeout"},
                "instagram": {"status": "skipped"},
                "x": {"status": "skipped"},
            },
            asset_id="ASSET-001",
        )
        self.assertEqual(overall, "Partial")
        self.assertEqual(doc["asset_id"], "ASSET-001")
        self.assertEqual(doc["platforms"]["linkedin"]["status"], "published")
        self.assertEqual(doc["platforms"]["facebook"]["status"], "error")

    def test_dispatch_preserves_published_platforms_and_retries_only_failed(self):
        existing = {
            "linkedin": {"status": "published", "post_id": "li-123"},
            "facebook": {"status": "error", "detail": "prev timeout"},
        }
        with (
            patch("social_publisher.publish_to_webhook", return_value={"status": "skipped"}),
            patch("social_publisher.publish_to_linkedin") as mock_li,
            patch("social_publisher.publish_to_instagram_carousel", return_value={"status": "skipped"}),
            patch("social_publisher.publish_to_facebook_page", return_value={"status": "published", "post_id": "fb-456"}) as mock_fb,
            patch("social_publisher.publish_to_x_thread", return_value={"status": "skipped"}),
        ):
            res = social_publisher.dispatch_asset_everywhere(
                {
                    "linkedin_post": "LI",
                    "instagram_caption": "IG",
                    "facebook_post": "FB",
                    "pdf_path": "some.pdf",
                    "x_thread": [],
                    "slide_direct_urls": [],
                },
                existing_platforms=existing,
            )

        mock_li.assert_not_called()
        mock_fb.assert_called_once()
        self.assertEqual(res["linkedin"], {"status": "published", "post_id": "li-123"})
        self.assertEqual(res["facebook"], {"status": "published", "post_id": "fb-456"})


class TestTelegramApprovals(unittest.TestCase):
    def test_process_telegram_approvals_updates_sheet(self):
        updates_resp = MagicMock(ok=True)
        updates_resp.json.return_value = {
            "result": [
                {
                    "update_id": 100,
                    "callback_query": {
                        "id": "cb1",
                        "data": "approve:SEED-001",
                        "message": {"chat": {"id": 999}},
                    },
                }
            ]
        }
        ack_resp = MagicMock(ok=True)

        with (
            patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "bot-tok", "TELEGRAM_CHAT_ID": "999"}, clear=False),
            patch("telegram_notifier.requests.get", side_effect=[updates_resp, MagicMock(ok=True)]),
            patch("telegram_notifier.requests.post", return_value=ack_resp) as mock_post,
            patch("sheets_sync.update_staging_status_by_seed", return_value=True) as mock_sheet,
        ):
            summary = telegram_notifier.process_telegram_approvals()

        self.assertEqual(summary, {"approved": ["SEED-001"], "skipped": []})
        mock_sheet.assert_called_once_with("SEED-001", new_status="Approved")
        self.assertIn("answerCallbackQuery", mock_post.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
