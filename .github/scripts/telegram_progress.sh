#!/usr/bin/env bash
set -euo pipefail

DOWNLOAD_STATUS="${1:-⏳}"
PROCESS_STATUS="${2:-⏳}"
UPLOAD_STATUS="${3:-⏳}"

if [[ -z "${TELEGRAM_BOT_TOKEN:-}" || -z "${TELEGRAM_CHAT_ID:-}" || -z "${TELEGRAM_MESSAGE_ID:-}" ]]; then
  echo "Skipping Telegram progress update (missing bot token, chat id, or message id)"
  exit 0
fi

TEXT="📊 Estado de la compresión

${DOWNLOAD_STATUS} Descargando...
${PROCESS_STATUS} Procesando...
${UPLOAD_STATUS} Subiendo..."

if ! curl -s -X POST \
  "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/editMessageText" \
  --data-urlencode "chat_id=${TELEGRAM_CHAT_ID}" \
  --data-urlencode "message_id=${TELEGRAM_MESSAGE_ID}" \
  --data-urlencode "text=${TEXT}" > /dev/null; then
  echo "⚠️ Could not update Telegram progress message"
fi
