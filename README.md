# 🎬 VideoCompressor

A Telegram bot that downloads a video from a link (social platforms or a direct URL), compresses it with FFmpeg, and sends the user a download link.

The compression does not run on the bot host: the bot is just the interface and **offloads the heavy work to GitHub Actions** through `workflow_dispatch`. That way the job runs on an Ubuntu runner with `yt-dlp` and `ffmpeg` instead of the server hosting the bot.

---

## ✨ Features

- 🖇️ Accepts direct video file links (`.mp4`, `.mkv`, `.webm`, `.mov`, `.avi`, `.m4v`) and links from any platform supported by `yt-dlp` (YouTube, TikTok, Instagram, and many more).
- 🎚️ Compression level chosen from an inline keyboard: **ULTRA (144p), HIGH (240p), MEDIUM (360p), LOW (480p)**.
- 💬 Optional subtitle choice after the level: **Sin subtítulos**, **Soft** (MKV subtitle tracks; Spanish + English), **Incrustados** (burned in; Spanish preferred, English fallback) or **Manual (.srt)** (send a `.srt` file from Telegram and choose soft or burned). If no subtitles are found, compression continues without them and the user is notified.
- 🔐 Access control through a SQLite allow-list (`users.db`).
- 👥 Admin-only `/add` and `/admin` commands to authorize users by `@username` (after they start the bot) or by numeric `chat_id`. `/add @username <days>` / `/add <chat_id> <days>` sets or extends a subscription; `/admin` grants a permanent admin role. Expired users are blocked automatically and notified, and the bot checks for expired plans every 2 hours.
- ✏️ Admins can edit the plan message with `/editarplanes` (interactive or inline) and restore the default with `/resetplanes`; the message is stored in the `settings` table.
- ☁️ Compression runs on GitHub Actions (no CPU load on the bot host).
- 📦 Result is uploaded to [EasySend](https://easysend.co) and the final link is sent back to Telegram.
- ✅❌ Success and failure messages are sent to the chat that started the request.

---

## 🏗️ Architecture

```
User (Telegram)
        │  1. sends a URL
        ▼
   main.py  ──────────────►  api.telegram.org  (sendMessage / editMessageText)
        │  2. user picks a compression level (callback "level:MEDIUM")
        │  3. user picks a subtitle mode (callback "subs:MEDIUM:soft")
        │
        │  4. POST /actions/workflows/<workflow>/dispatches
        ▼
 GitHub Actions (.github/workflows/compress.yml)
        │  5. download (curl or yt-dlp + cookies + optional subtitles)
        │  6. compress with FFmpeg (soft/burned subtitles if selected)
        │  7. upload output.mkv to EasySend
        ▼
   Telegram bot  ◄── 8. sendMessage with the resulting link
```

**Step by step:**

1. `main.py` long-polls the Telegram `getUpdates` endpoint.
2. On receiving a URL, it checks that the `chat_id` exists in the database and shows the compression level keyboard.
3. After the user taps a level, it shows the subtitle keyboard.
4. When a subtitle mode is chosen, it triggers the GitHub Actions workflow with `video_url`, `chat_id`, `scale`, `subtitles`, and `message_id` inputs.
5. The workflow downloads the video (and subtitles when available), compresses it, uploads it to EasySend, edits the Telegram progress message after each stage, and notifies the chat through the Telegram API (success or failure).

---

## 📁 Project structure

| File | Description |
| --- | --- |
| `main.py` | Telegram bot: polling, commands, scale keyboard, workflow dispatch, and notifications. |
| `db_manager.py` | SQLite access layer: user and admin-role checks, user insertion, and access requests. |
| `users.db` | SQLite database with the authorized users. |
| `.github/workflows/compress.yml` | GitHub Actions workflow that downloads, compresses, and uploads the video. |
| `.github/scripts/telegram_progress.sh` | Updates the Telegram progress message with the current workflow stage. |
| `requirements.txt` | Python dependencies. |
| `.gitignore` | Keeps `.env` out of version control. |

---

## ⚙️ Requirements

- Python 3.9+
- A Telegram bot created with [@BotFather](https://t.me/BotFather)
- A GitHub repository containing the compression workflow
- A GitHub *Personal Access Token* allowed to run workflows (`Actions: write` / `repo` scope)
- An [EasySend](https://easysend.co) account (used by the workflow to host the result)

Install dependencies:

```bash
pip install -r requirements.txt
```

Optionally, use a virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

---

## 🔑 Environment variables

Create a `.env` file at the project root (already ignored by Git):

```dotenv
TELEGRAM_BOT_TOKEN=123456:ABC-DEF...
GITHUB_TOKEN=ghp_xxxxxxxxxxxxxxxxxxxx
REPO=user/VideoCompressor

# Optional
WORKFLOW_FILE=compress.yml
BRANCH=master
```

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | ✅ | — | Bot token issued by BotFather. |
| `GITHUB_TOKEN` | ✅ | — | Token allowed to dispatch workflows in the repository. |
| `REPO` | ✅ | — | Repository in `owner/repo` format. |
| `WORKFLOW_FILE` | ❌ | `compress.yml` | Workflow file name inside `.github/workflows/`. |
| `BRANCH` | ❌ | `master` | Branch the workflow runs on (`ref`). |

> ℹ️ **Note:** the defaults match this repository (`compress.yml` on `master`). Override them in `.env` if you use a fork with a different workflow filename or branch.

---

## 🚀 Usage

1. Start the bot:

   ```bash
   python main.py
   ```

   The console prints `🤖 Bot started. Waiting for messages...`

2. In Telegram, send `/start` to the bot to see the welcome message.
3. An administrator can authorize users with `/add @username <days>` (the user must have written to the bot first), `/add <chat_id> <days>`, or renew/extend an existing user. Use `/admin @username` or `/admin <chat_id>` to grant a permanent admin role. Authorized users can use `/id` to get their own chat ID, and anyone can use `/planes` to see the available plans. Admins can edit the plans with `/editarplanes <texto>` or `/editarplanes` (interactive) and restore the default with `/resetplanes`.
4. Send a link, for example:

   ```text
   https://www.youtube.com/watch?v=xxxxxxxxxxx
   ```

5. Pick the compression level from the inline buttons (`🎬 ULTRA`, `🎬 HIGH`, …).
6. Pick the subtitle mode: `Sin subtítulos`, `Soft`, `Incrustados` or `Manual (.srt)`.
   - If you choose `Manual (.srt)`, send a `.srt` document (up to 20 MB) and then choose `Soft` or `Incrustados`.
   - Sending a new link while the bot waits for the `.srt` cancels that subtitle prompt.
7. The bot shows the live progress message in the same chat:
   ```text
   ⏳ Descargando...
   ⏳ Procesando...
   ⏳ Subiendo...
   ```
   The workflow edits this message as each stage finishes, replacing its clock with `✅`, or with `❌` on the stage that failed.
8. When the workflow finishes you receive the download link (`✅ Video comprimido con éxito: …`) or a failure notice (`❌ Fallo durante la compresión.`). When subtitles were requested but none were found, the success message adds `⚠️ No se encontraron subtítulos; se comprimió sin ellos.`

Stop the bot with `Ctrl+C`. The database connection is closed in the `finally` block.

> ℹ️ The user-facing messages are in Spanish and hard-coded in `main.py` and the workflow; change them there if you need another language.

---

## 🗄️ Database

`users.db` holds the allow-list of authorized users:

```sql
CREATE TABLE users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id         INTEGER NOT NULL UNIQUE,
    role            TEXT NOT NULL CHECK (role IN ('admin', 'user')) DEFAULT 'user',
    date            TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at      TEXT,
    expiry_notified INTEGER NOT NULL DEFAULT 0,
    username        TEXT
);
```

- Only active users (`expires_at > now`) and admins (`expires_at IS NULL`) can use the bot. Unauthorized or expired users receive a welcome message with the available plans and are recorded in `access_requests` so an admin can approve/renew them with `/add @username <days>`.
- `db_manager.verify_id()` checks the admin role or a non-expired subscription on every message and inline-button callback, so expired users are blocked immediately.
- `expires_at` is stored in UTC. Existing regular users with no expiry are migrated with 30 days when the columns are first added; admins never expire.
- `expiry_notified` prevents sending the expiration notice more than once; it is reset when the user is renewed.
- `username` stores the Telegram username for lookup/renewal (`/add @username <days>`); it is updated whenever the authorized user sends a message.
- `db_manager.verify_admin()` checks the `admin` role.
- Every 2 hours (and on startup), `check_expired_users()` finds expired unnotified users, sends them `⏰ Tu plan ha vencido...`, and marks them as notified.
- `access_requests` stores unauthorized users who contacted the bot (`chat_id`, `username`, `date`) so an admin can approve them; the request is deleted once the user is added.
- `settings` stores editable key/value settings such as `plans_message` (the message shown by `/planes` and to unauthorized users). When it is not set, the default plan message from `main.py` is used.

To authorize a user:

```bash
sqlite3 users.db "INSERT INTO users (chat_id, role, expires_at) VALUES (123456789, 'user', datetime('now', '+30 days'));"
```

Or, from Telegram as an admin:

```text
/add @username 7
/add @username 30
/add 123456789 30
/admin @username
/admin 123456789
```

`/add` extends the expiration from the current expiry if the user is still active, or from now if expired. `/admin` adds the user as a permanent admin or promotes an existing user; it can only be used by current admins.

> 💡 To get your `chat_id` you can use a bot such as [@userinfobot](https://t.me/userinfobot).

---

## 🔄 Compression workflow

Defined in `.github/workflows/compress.yml` and triggered via `workflow_dispatch` (inputs: `video_url`, `chat_id`, `scale`, `subtitles`, optional `subtitle_file_id`, optional `message_id`). Steps:

1. **Checkout** the repository.
2. **Install `yt-dlp` + FFmpeg** (`AnimMouse/setup-yt-dlp@v3`).
3. **YouTube cookies** written from the `YOUTUBE_COOKIES` secret.
4. **Download**:
   - A direct URL with a video extension → `curl -L --fail`. Direct files have no external subtitles; if the media itself contains embedded subtitle tracks, `ffprobe` detects them.
   - Any other link → `yt-dlp` (best video + best audio, merged to MP4, no playlists). When `subtitles` is `soft` or `burned` and no manual file is provided, it uses `--write-subs --write-auto-subs --sub-langs "es.*,en.*" --convert-subs srt`.
   - If `subtitle_file_id` is provided, the workflow resolves it with Telegram `getFile` using the bot token and downloads it as `input.manual.srt`; automatic subtitle download is skipped.
   - After a successful download, the progress message is edited to mark `✅ Descargando...`.
5. **Compress** with FFmpeg:
   - `subtitles: none` → no subtitle processing.
   - `subtitles: soft` → downloaded Spanish/English subtitles (or embedded tracks) are added as selectable tracks in the MKV.
   - `subtitles: burned` → the first available subtitle (Spanish first, then English) is burned into the video with the `subtitles` filter; embedded text tracks are extracted first.
   - If no subtitles are found, FFmpeg runs normally and the Telegram success message includes a warning.
   - After a successful compression, the progress message marks `✅ Descargando...` and `✅ Procesando...`.

   ```bash
   ffmpeg -y -i input.mkv \
     -map 0:v:0 -map 0:a? \
     -c:a libopus \
     -crf 32 -preset veryslow \
     -vf "fps=20,scale=-2:<scale>" \
     -b:a 32k \
     output.mkv
   ```

   | Parameter | Value |
   | --- | --- |
   | Container | Matroska (`.mkv`) |
   | Video codec | H.264 (FFmpeg default for MKV) |
   | Quality | `CRF 32` |
   | Preset | `veryslow` |
   | FPS | 20 |
   | Resolution | Height = chosen scale, width computed automatically (`-2`, multiple of 2) |
   | Audio | Opus, 32 kbps |
   | Subtitles | SRT tracks (`soft`) or burned into video (`burned`) |

6. **Upload to EasySend** (`POST https://easysend.co/api/v1/upload`) and extract `share_link` from the response.
7. **Update Telegram progress** after download, compression, and upload (`✅` for completed stages, `⏳` for pending ones). If any step fails, the failed stage is marked `❌`.
8. **Notify Telegram** (success or failure).
9. **Clean up** the cookies file (`if: always()`).

The job has a 90-minute timeout.

### Required GitHub secrets

| Secret | Purpose |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Send the final notification to the chat and download manual `.srt` subtitles via `getFile`. |
| `YOUTUBE_COOKIES` | Contents of `cookies.txt`, needed to download YouTube content that requires a session. |

---

## 🧠 How it works (notes)

- **Polling, not webhooks:** the bot calls `getUpdates` with `timeout=30` and sleeps 2 s between iterations; no domain or public port is needed.
- **In-memory state:** pending selections live in the `pending` dict (`chat_id → {video_url, message_id}`). If the bot restarts between the link and the scale choice, the session is lost and the user sees `⚠️ Sesión expirada`. Also, a new URL from the same chat overwrites the previous one.
- **One compression per request:** each valid callback consumes the pending entry and dispatches an independent workflow run.
- **Telegram limits:** the result is delivered as a link (not a file), which avoids the 50 MB bot upload limit.

---

## 🔒 Security

- `.env` is listed in `.gitignore`; never commit tokens.
- `users.db` **is tracked**, and it contains real `chat_id`s of authorized users. If the repository is public, consider removing it from version control or scrubbing the data.
- Keep the `GITHUB_TOKEN` scope as narrow as possible (dispatch workflows in this repository only).
- YouTube cookies are stored as a GitHub secret and deleted from the runner at the end of the job.
- Revoke the bot token with BotFather (`/revoke`) if you suspect it leaked.

---

## 🛠️ Troubleshooting

| Symptom | Likely cause / fix |
| --- | --- |
| Bot does not reply at all | Check `TELEGRAM_BOT_TOKEN`, the bot console errors, and that `python main.py` is running. Unauthorized users should still receive the plans message. |
| `❌ No pude iniciar la compresión` | Wrong `REPO`, `WORKFLOW_FILE`, `BRANCH`, or `GITHUB_TOKEN`. Check the console: it prints `[workflow] status=… body=…`. |
| `⚠️ Sesión expirada` | The bot restarted or another URL was sent before choosing a scale. Send the link again. |
| Workflow download fails | Private or age-restricted links: check the `YOUTUBE_COOKIES` secret. |
| `❌ EasySend did not return a valid URL` | Service outage, changed response format, or file too large. Check the `Response: …` log line. |
| Workflow not listed | The file must live in `.github/workflows/` on the branch set by `BRANCH`. |

---

## 📄 License

This repository does not include a license file. All rights reserved by the author unless stated otherwise.

---

## 👤 Author

[Edplayer0](https://github.com/Edplayer0)
