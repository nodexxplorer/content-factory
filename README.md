# Content Factory (Web Dev · AI · VR · Building with Tech)

An automated, human-in-the-loop content production engine that turns raw topic seeds into:
- **LinkedIn Flagship Post + 8-Slide `1080x1350` PDF Carousel**
- **Instagram 8-Slide PNG Carousel + Expressive Caption**
- **X / Twitter Distilled 3–4 Post Thread**
- **45–60s Teleprompter Video Script** (with mobile Telegram notifications + optional zero-camera FFmpeg/TTS fallback video builder)
- **Streamlit Review & Teleprompter Studio** (`app.py`)

---

## 5-Minute Setup

### 1. Install Dependencies & Headless Chromium
```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
playwright install chromium
```

### 2. Configure `.env`
Copy `.env.example` to `.env` and add your Gemini API key:
```bash
cp .env.example .env
```

### 3. Run Your First Batch Immediately (Local Test Mode)
```bash
python pipeline.py --local
```
This reads `sample_seeds.json`, generates structured copy via Gemini, renders the multi-page LinkedIn PDF carousel and 8 Instagram PNG slides, and writes everything into `output/`.

### 4. Open the Review, Edit & Teleprompter Dashboard
```bash
streamlit run app.py
```

---

## Make It Yours

- **Name, handle, tagline, and topics** live in `config.py`. The `AUTHOR_NAME` and `AUTHOR_HANDLE` environment variables override the name and handle if you set them.
- **Profile photo:** add your own picture as `templates/profile.jpg`. It shows on the last slide and in the footer of every slide. Without it the slides still render, just without a photo.

---

## Connecting Your Live Google Sheet & Weekly Automation

1. **Google Sheet (`Thought_Leadership_Content_Factory`):**
   - Create a Google Cloud Service Account with Google Sheets & Drive APIs enabled, download its JSON key as `service_account.json` in this folder, and share your `Thought_Leadership_Content_Factory` sheet with the service account email.
   - Paste the Sheet ID (from the spreadsheet URL) into `GOOGLE_SHEET_ID` in `.env`. The pipeline creates its own `Topic_Queue` and `Staging_Review_Hub` tabs (with headers) on first run and never touches any other tab, so you can point it at a spreadsheet that already has other content.
   - Run `python pipeline.py` without `--local` to pull `Queued` rows from `Topic_Queue` and push generated drafts into `Staging_Review_Hub`.
2. **Telegram Recording Prompts:**
   - Message `@BotFather` on Telegram to create a bot, paste `TELEGRAM_BOT_TOKEN` and your `TELEGRAM_CHAT_ID` into `.env`, and the pipeline will send your teleprompter script directly to your phone whenever new assets are ready.
3. **Zero-Camera Fallback Reel (Optional):**
   - If you have FFmpeg installed and want an automated voiceover + slide video when you skip filming, run:
     ```bash
     python pipeline.py --fallback-video
     ```
4. **Weekly Schedule (Windows Task Scheduler / Cron):**
   - Schedule `python pipeline.py` every Sunday at 6:00 PM so your full week of PDFs, captions, and scripts is waiting every Monday morning.
