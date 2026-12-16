# Cloud Deployment & Auto-Publishing Guide

This setup moves your Content Factory off your local PC onto **GitHub Actions** (free cloud runner) and automatically dispatches your carousels, captions, and threads to **LinkedIn**, **Instagram**, **Facebook Page**, and **X**.

## 1. Push Project to a Private GitHub Repository
1. Create a new **Private** repository on GitHub (e.g., `thought-leadership-content-factory`).
2. Upload/push all files from this folder (including `.github/workflows/content_factory.yml` and `templates/profile.jpg`). Make sure `.env` and `service_account.json` are **not** committed (`.gitignore` already blocks them).

## 2. Add Your Cloud Secrets in GitHub
In your GitHub repo, open **Settings → Secrets and variables → Actions → New repository secret** and add:

### Core Secrets (Required)
- `GEMINI_API_KEY`: Your Google AI Studio API key.
- `GOOGLE_SHEET_ID`: The spreadsheet ID from your `Thought_Leadership_Content_Factory` URL.
- `GOOGLE_SERVICE_ACCOUNT_JSON`: Paste the **entire raw JSON contents** of your `service_account.json` file.
- `TELEGRAM_BOT_TOKEN`: Your Telegram bot token from `@BotFather`.
- `TELEGRAM_CHAT_ID`: Your numeric Telegram chat ID.

### Auto-Publishing Secrets (Choose Option A, Option B, or Both)
- **Option A — Push to a Scheduler's Draft/Queue Calendar (Easiest, zero token expiry):**
  - `PUBLISH_WEBHOOK_URL`: Create a free webhook in **Make.com**, **n8n**, **Metricool**, or **Buffer** that receives `{linkedin_post, instagram_caption, x_thread, pdf_url, slide_direct_urls}` and saves them as drafts/scheduled posts on your social accounts.
- **Option B — Direct Native Platform APIs (Publishes directly to your profiles):**
  - **LinkedIn:** `LINKEDIN_ACCESS_TOKEN` (with `w_member_social` scope) and `LINKEDIN_PERSON_URN` (e.g., `urn:li:person:xxxxxxxx`).
  - **Instagram (Business/Creator):** `INSTAGRAM_ACCESS_TOKEN` and `INSTAGRAM_USER_ID`. (`cloud_storage.py` automatically uploads your 8 JPEG slides to Google Drive and passes public HTTPS links to Instagram's Carousel API.)
  - **Facebook Page:** `FACEBOOK_ACCESS_TOKEN` (a long-lived **Page** Access Token from `me/accounts` with `pages_show_list`, `pages_read_engagement`, and `pages_manage_posts` permissions—not a User token) and `FACEBOOK_PAGE_ID`. (`social_publisher.py` publishes your caption/text along with up to 10 carousel slide images via `slide_direct_urls` or local `slide_paths`.)
  - **X (Twitter):** `X_API_KEY`, `X_API_SECRET`, `X_ACCESS_TOKEN`, `X_ACCESS_TOKEN_SECRET`.
- **Publishing Mode (`PUBLISH_MODE`):**
  - `approval_gated` (default): Cloud runner generates your drafts, uploads PDF/slides to Google Drive, pings Telegram that your drafts are ready, and waits until you change `Approval_Status` in your Google Sheet from `Needs Review` to `Approved`—then automatically publishes them on the next 4-hour check!
  - `immediate`: Generates and publishes immediately during the Sunday cloud run.
