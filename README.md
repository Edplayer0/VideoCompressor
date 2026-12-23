# 🎬 VideoCompressor

A Telegram bot that downloads a video from a link (social platforms or a direct URL), compresses it with FFmpeg, and sends the user a download link.

The compression does not run on the bot host: the bot is just the interface and **offloads the heavy work to GitHub Actions** through `workflow_dispatch`. That way the job runs on an Ubuntu runner with `yt-dlp` and `ffmpeg` instead of the server hosting the bot.

---

## ✨ Features

- 🖇️ Accepts direct video file links (`.mp4`, `.mkv`, `.webm`, `.mov`, `.avi`, `.m4v`) and links from any platform supported by `yt-dlp` (YouTube, TikTok, Instagram, and many more).
- 🎚️ Compression level chosen from an inline keyboard: **ULTRA (144p), HIGH (240p), MEDIUM (360p), LOW (480p)**.
- 🔐 Access control through a SQLite allow-list (`users.db`).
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
        │
        │  3. POST /actions/workflows/<workflow>/dispatches
        ▼
 GitHub Actions (.github/workflows/compress.yml)
        │  4. download (curl or yt-dlp + cookies)
        │  5. compress with FFmpeg
        │  6. upload output.mp4 to EasySend
        ▼
   Telegram bot  ◄── 7. sendMessage with the resulting link
```

**Step by step:**

1. `main.py` long-polls the Telegram `getUpdates` endpoint.
2. On receiving a URL, it checks that the `chat_id` exists in the database and shows the scale keyboard.
3. When a scale is tapped, it triggers the GitHub Actions workflow with `video_url`, `chat_id`, and `scale` inputs.
4. The workflow downloads the video, compresses it, uploads it to EasySend, and notifies the chat through the Telegram API (success or failure).

---

## 📁 Project structure

| File | Description |
| --- | --- |
| `main.py` | Telegram bot: polling, commands, scale keyboard, workflow dispatch, and notifications. |
| `db_manager.py` | SQLite access layer: user and admin-role checks. |
| `users.db` | SQLite database with the authorized users. |
| `.github/workflows/compress.yml` | GitHub Actions workflow that downloads, compresses, and uploads the video. |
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
| `WORKFLOW_FILE` | ❌ | `compress-video.yml` | Workflow file name inside `.github/workflows/`. |
| `BRANCH` | ❌ | `main` | Branch the workflow runs on (`ref`). |

> ⚠️ **Important:** in this repository the workflow file is named `compress.yml` and the default branch is `master`. Since the code defaults are `compress-video.yml` and `main`, you must explicitly set `WORKFLOW_FILE=compress.yml` and `BRANCH=master` in `.env`; otherwise GitHub will reject the dispatch request.

---

## 🚀 Usage

1. Start the bot:

   ```bash
   python main.py
   ```

   The console prints `🤖 Bot started. Waiting for messages...`

2. In Telegram, send `/start` to the bot to see the welcome message.
3. Send a link, for example:

   ```text
   https://www.youtube.com/watch?v=xxxxxxxxxxx
   ```

4. Pick the compression level from the inline buttons (`🎬 ULTRA`, `🎬 HIGH`, …).
5. The bot replies `⏳ Procesando con nivel <level>. Te aviso cuando esté listo.`
6. When the workflow finishes you receive the download link (`✅ Video comprimido con éxito: …`) or a failure notice (`❌ Fallo durante la compresión.`).

Stop the bot with `Ctrl+C`. The database connection is closed in the `finally` block.

> ℹ️ The user-facing messages are in Spanish and hard-coded in `main.py` and the workflow; change them there if you need another language.

---

## 🗄️ Database

`users.db` holds the allow-list of authorized users:

```sql
CREATE TABLE users (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL UNIQUE,
    role    TEXT NOT NULL CHECK (role IN ('admin', 'user')) DEFAULT 'user',
    date    TEXT NOT NULL DEFAULT (datetime('now'))
);
```

- Only registered `chat_id`s can interact with the bot; everyone else is silently ignored.
- `db_manager.verify_admin()` checks the `admin` role (available for future administrative features).

To authorize a user:

```bash
sqlite3 users.db "INSERT INTO users (chat_id, role) VALUES (123456789, 'user');"
```

> 💡 To get your `chat_id` you can use a bot such as [@userinfobot](https://t.me/userinfobot).

---

## 🔄 Compression workflow

Defined in `.github/workflows/compress.yml` and triggered via `workflow_dispatch` (inputs: `video_url`, `chat_id`, `scale`). Steps:

1. **Checkout** the repository.
2. **Install `yt-dlp` + FFmpeg** (`AnimMouse/setup-yt-dlp@v3`).
3. **YouTube cookies** written from the `YOUTUBE_COOKIES` secret.
4. **Download**:
   - A direct URL with a video extension → `curl -L --fail`.
   - Any other link → `yt-dlp` (best video + best audio, merged to MP4, no playlists).
5. **Compress** with FFmpeg:

   ```bash
   ffmpeg -y -i input \
     -map 0:v:0 -map 0:a \
     -c:v libx264 -crf 32 -preset slow \
     -vf "fps=24,scale=-2:<scale>" \
     -c:a aac -ac 2 -b:a 32k \
     output.mp4
   ```

   | Parameter | Value |
   | --- | --- |
   | Video codec | H.264 (`libx264`) |
   | Quality | `CRF 32` |
   | Preset | `slow` |
   | FPS | 24 |
   | Resolution | Height = chosen scale, width computed automatically (`-2`, multiple of 2) |
   | Audio | AAC stereo, 32 kbps |

6. **Upload to EasySend** (`POST https://easysend.co/api/v1/upload`) and extract `share_link` from the response.
7. **Notify Telegram** (success or failure).
8. **Clean up** the cookies file (`if: always()`).

The job has a 90-minute timeout.

### Required GitHub secrets

| Secret | Purpose |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Send the final notification to the chat. |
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
| Bot does not reply at all | The `chat_id` is not in `users.db`. Add it with the insert statement above. |
| `❌ No pude iniciar la compresión` | Wrong `REPO`, `WORKFLOW_FILE`, `BRANCH`, or `GITHUB_TOKEN`. Check the console: it prints `[workflow] status=… body=…`. |
| `⚠️ Sesión expirada` | The bot restarted or another URL was sent before choosing a scale. Send the link again. |
| Workflow download fails | Private or age-restricted links: check the `YOUTUBE_COOKIES` secret. |
| `EasySend no devolvió una URL válida` | Service outage, changed response format, or file too large. Check the `Response: …` log line. |
| Workflow not listed | The file must live in `.github/workflows/` on the branch set by `BRANCH`. |

---

## 📄 License

This repository does not include a license file. All rights reserved by the author unless stated otherwise.

---

## 👤 Author

[Edplayer0](https://github.com/Edplayer0)
