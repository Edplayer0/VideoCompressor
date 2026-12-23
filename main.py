import os
import re
import time
from datetime import datetime, timezone

import requests
from dotenv import load_dotenv

from db_manager import db_manager

load_dotenv()

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
REPO = os.getenv("REPO")
WORKFLOW_FILE = os.getenv("WORKFLOW_FILE", "compress.yml")
BRANCH = os.getenv("BRANCH", "master")

TG_API = f"https://api.telegram.org/bot{TOKEN}"
GH_API = f"https://api.github.com/repos/{REPO}/actions/workflows/{WORKFLOW_FILE}/dispatches"
GH_RUNS_API = f"https://api.github.com/repos/{REPO}/actions/workflows/{WORKFLOW_FILE}/runs"

JOB_CHECK_INTERVAL = 5
JOB_RUN_NOT_FOUND_GRACE = 120

URL_RE = re.compile(r'https?://\S+')

SCALE_LEVELS = {
    "ULTRA": "144",
    "HIGH": "240",
    "MEDIUM": "360",
    "LOW": "480",
}

SUBTITLE_MODES = {
    "none": "Sin subtítulos",
    "soft": "Soft",
    "burned": "Incrustados",
    "manual": "Manual (.srt)",
}

MAX_SUBTITLE_SIZE = 20 * 1024 * 1024

DEFAULT_PLANS_MESSAGE = (
    "👋 ¡Hola! Soy el bot de Video Compress 🎬\n\n"
    "✨ Comprimo tus videos de forma rápida y sencilla, con distintos niveles de calidad y opciones de subtítulos.\n\n"
    "💎 Planes disponibles:\n\n"
    "📅 Semanal — 250 por semana\n"
    "✔️ Compresión durante 7 días\n\n"
    "🗓️ Mensual — 600 al mes\n"
    "✔️ Compresión durante 30 días\n\n"
    "💬 Para activar tu plan, escribe a @edgar_ayuso."
)

pending = {}  # {chat_id: {"video_url": str, "message_id": int}}
pending_plan_edits = set()


def get_plans_message():
    return db_manager.get_setting("plans_message") or DEFAULT_PLANS_MESSAGE


PROGRESS_HEADER = "📊 Estado de la compresión"


def status_text(body):
    return f"{PROGRESS_HEADER}\n\n{body}"


def progress_text(download="⏳", process="⏳", upload="⏳"):
    return status_text(
        f"{download} Descargando...\n"
        f"{process} Procesando...\n"
        f"{upload} Subiendo..."
    )


def queue_text(position):
    return status_text(
        f"🕒 En cola (posición {position})...\n"
        "⏳ Descargando...\n"
        "⏳ Procesando...\n"
        "⏳ Subiendo..."
    )


def send_message(chat_id, text):
    try:
        requests.post(f"{TG_API}/sendMessage", json={
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }, timeout=10)
    except Exception as e:
        print(f"[send_message] {e}")


def send_message_with_keyboard(chat_id, text, keyboard):
    try:
        r = requests.post(f"{TG_API}/sendMessage", json={
            "chat_id": chat_id,
            "text": text,
            "reply_markup": keyboard,
        }, timeout=10)
        return r.json().get("result", {}).get("message_id")
    except Exception as e:
        print(f"[send_message_with_keyboard] {e}")
        return None


def edit_message(chat_id, message_id, text, reply_markup=None):
    payload = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text,
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    try:
        requests.post(f"{TG_API}/editMessageText", json=payload, timeout=10)
    except Exception as e:
        print(f"[edit_message] {e}")


def answer_callback(callback_id, text=None, show_alert=False):
    payload = {"callback_query_id": callback_id}
    if text:
        payload["text"] = text
    if show_alert:
        payload["show_alert"] = True
    try:
        requests.post(f"{TG_API}/answerCallbackQuery", json=payload, timeout=10)
    except Exception as e:
        print(f"[answer_callback] {e}")


def scale_keyboard():
    rows = []
    levels = list(SCALE_LEVELS)
    for i in range(0, len(levels), 2):
        row = [
            {"text": f"🎬 {level}", "callback_data": f"level:{level}"}
            for level in levels[i:i + 2]
        ]
        rows.append(row)
    return {"inline_keyboard": rows}


def subtitle_keyboard(level):
    rows = []
    items = list(SUBTITLE_MODES.items())
    for i in range(0, len(items), 2):
        row = [
            {"text": label, "callback_data": f"subs:{level}:{mode}"}
            for mode, label in items[i:i + 2]
        ]
        rows.append(row)
    return {"inline_keyboard": rows}


def manual_subtitle_keyboard(level):
    return {
        "inline_keyboard": [[
            {"text": SUBTITLE_MODES["soft"], "callback_data": f"manual:{level}:soft"},
            {"text": SUBTITLE_MODES["burned"], "callback_data": f"manual:{level}:burned"},
        ]]
    }


def github_headers():
    return {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def trigger_workflow(
    video_url,
    chat_id,
    scale,
    subtitles,
    subtitle_file_id="",
    message_id=None,
    job_id=None,
):
    inputs = {
        "video_url": video_url,
        "chat_id": str(chat_id),
        "scale": scale,
        "subtitles": subtitles,
    }
    if subtitle_file_id:
        inputs["subtitle_file_id"] = subtitle_file_id
    if message_id is not None:
        inputs["message_id"] = str(message_id)
    if job_id is not None:
        inputs["job_id"] = str(job_id)
    payload = {
        "ref": BRANCH,
        "inputs": inputs,
    }
    try:
        r = requests.post(GH_API, headers=github_headers(), json=payload, timeout=15)
        if r.status_code == 204:
            return True
        print(f"[workflow] status={r.status_code} body={r.text}")
        return False
    except Exception as e:
        print(f"[workflow] {e}")
        return False


def get_workflow_runs():
    try:
        r = requests.get(
            GH_RUNS_API,
            headers=github_headers(),
            params={"event": "workflow_dispatch", "per_page": 100},
            timeout=15,
        )
        if r.status_code != 200:
            print(f"[workflow runs] status={r.status_code} body={r.text}")
            return None
        return r.json().get("workflow_runs", [])
    except Exception as e:
        print(f"[workflow runs] {e}")
        return None


def get_updates(offset=None, poll_timeout=30):
    try:
        r = requests.get(f"{TG_API}/getUpdates", params={
            "timeout": poll_timeout,
            "offset": offset,
        }, timeout=poll_timeout + 10)
        return r.json()
    except Exception as e:
        print(f"[get_updates] {e}")
        return {"result": []}


def normalize_username(username):
    if not username:
        return None
    return username.lstrip("@").lower()


def handle_add(chat_id, argument, role="user"):
    command = "/admin" if role == "admin" else "/add"
    if role == "admin":
        usage = f"Uso: {command} @username o {command} <chat_id>"
    else:
        usage = f"Uso: {command} @username <días> o {command} <chat_id> <días>"

    if not argument:
        send_message(chat_id, usage)
        return

    parts = argument.split()
    days = None
    if role == "admin":
        if len(parts) != 1:
            send_message(chat_id, usage)
            return
        target_ref = parts[0]
    else:
        if len(parts) != 2:
            send_message(chat_id, usage)
            return
        target_ref, days_arg = parts
        if not re.fullmatch(r"\d+", days_arg) or not 0 < int(days_arg) <= 36500:
            send_message(
                chat_id,
                "❌ Los días deben ser un número entero positivo (máximo 36500).",
            )
            return
        days = int(days_arg)

    username = None
    target_chat_id = None

    if target_ref.startswith("@"):
        username = normalize_username(target_ref)
        if not username:
            send_message(chat_id, f"❌ Formato no válido. {usage}")
            return
        existing = db_manager.find_user_by_username(username)
        if existing is not None:
            target_chat_id = existing[0]
        else:
            request = db_manager.find_access_request(username)
            if not request:
                send_message(
                    chat_id,
                    f"❌ No hay ninguna solicitud para @{username}. "
                    "La persona debe iniciar el bot con /start primero."
                )
                return
            target_chat_id = request[0]
    elif re.fullmatch(r"-?\d+", target_ref):
        target_chat_id = int(target_ref)
    else:
        send_message(chat_id, f"❌ Formato no válido. {usage}")
        return

    label = f"@{username}" if username else str(target_chat_id)

    if role == "admin":
        added = db_manager.add_admin(target_chat_id, username)
        db_manager.delete_access_request(target_chat_id)
        if added:
            send_message(
                chat_id,
                f"✅ Administrador {label} agregado correctamente (ID: {target_chat_id}).",
            )
            send_message(
                target_chat_id,
                "✅ Ahora tienes permisos de administrador permanentes. Ya puedes usar /add y /admin.",
            )
        else:
            send_message(chat_id, f"⚠️ El usuario {label} ya es administrador.")
        return

    status, expires_at = db_manager.add_user(target_chat_id, days, username)
    db_manager.delete_access_request(target_chat_id)
    if status == "admin":
        send_message(chat_id, f"⚠️ El usuario {label} ya es administrador (no vence).")
        return

    expires_label = f"{expires_at} UTC"
    if status == "added":
        send_message(
            chat_id,
            f"✅ Usuario {label} agregado correctamente "
            f"(ID: {target_chat_id}, vence: {expires_label}).",
        )
        send_message(
            target_chat_id,
            f"✅ Tu solicitud fue aprobada. Tienes acceso por {days} días. "
            f"Vence: {expires_label}.",
        )
    elif status == "extended":
        send_message(chat_id, f"✅ Usuario {label} renovado por {days} días (vence: {expires_label}).")
        send_message(
            target_chat_id,
            f"✅ Tu acceso fue renovado por {days} días. Vence: {expires_label}.",
        )
    else:
        send_message(chat_id, f"✅ Usuario {label} reactivado por {days} días (vence: {expires_label}).")
        send_message(
            target_chat_id,
            f"✅ Tu acceso fue reactivado por {days} días. Vence: {expires_label}.",
        )


def handle_kick(chat_id, argument):
    usage = "Uso: /kick @username o /kick <chat_id>"
    parts = argument.split()
    if len(parts) != 1:
        send_message(chat_id, usage)
        return

    target_ref = parts[0]
    username = None
    target_chat_id = None

    if target_ref.startswith("@"):
        username = normalize_username(target_ref)
        if not username:
            send_message(chat_id, f"❌ Formato no válido. {usage}")
            return
        existing = db_manager.find_user_by_username(username)
        if existing is None:
            send_message(
                chat_id,
                f"❌ No encontré a ningún usuario autorizado con @{username}.",
            )
            return
        target_chat_id = existing[0]
    elif re.fullmatch(r"-?\d+", target_ref):
        target_chat_id = int(target_ref)
    else:
        send_message(chat_id, f"❌ Formato no válido. {usage}")
        return

    label = f"@{username}" if username else str(target_chat_id)
    user = db_manager.get_user(target_chat_id)
    if user is None:
        send_message(chat_id, f"❌ No encontré al usuario {label}.")
        return

    if user[1] == "admin":
        send_message(chat_id, f"⚠️ No puedes expulsar a un administrador ({label}).")
        return

    if not db_manager.delete_user(target_chat_id):
        send_message(chat_id, f"❌ No pude expulsar al usuario {label}.")
        return

    db_manager.delete_access_request(target_chat_id)
    pending.pop(target_chat_id, None)
    pending_plan_edits.discard(target_chat_id)

    queued_jobs = db_manager.cancel_queued_jobs_for_chat(target_chat_id)
    for job in queued_jobs:
        if job["message_id"] is not None:
            edit_message(
                target_chat_id,
                job["message_id"],
                status_text("❌ La compresión fue cancelada."),
            )

    send_message(
        chat_id,
        f"✅ Usuario {label} expulsado correctamente (ID: {target_chat_id}).",
    )
    send_message(
        target_chat_id,
        "🚫 Tu acceso al bot fue revocado por un administrador.",
    )


def handle_manual_subtitle(chat_id, document):
    file_name = (document.get("file_name") or "").lower()
    if not file_name.endswith(".srt"):
        send_message(chat_id, "❌ El archivo debe ser un subtítulo .srt.")
        return

    file_size = document.get("file_size")
    if file_size is not None and file_size > MAX_SUBTITLE_SIZE:
        send_message(chat_id, "❌ El archivo .srt supera el límite de 20 MB de Telegram.")
        return

    info = pending.get(chat_id)
    if not info:
        send_message(chat_id, "⚠️ Sesión expirada. Manda el enlace otra vez.")
        return

    info["subtitle_file_id"] = document["file_id"]
    info["subtitle_file_name"] = document.get("file_name", "subtitles.srt")
    info["awaiting_subtitle"] = False
    level = info.get("level")
    if not level:
        pending.pop(chat_id, None)
        send_message(chat_id, "⚠️ Sesión expirada. Manda el enlace otra vez.")
        return

    edit_message(
        chat_id,
        info["message_id"],
        "💬 ¿Cómo quieres el subtítulo manual?",
        reply_markup=manual_subtitle_keyboard(level),
    )


def handle_message(msg):
    chat_id = msg["chat"]["id"]
    text = msg.get("text", "").strip()
    from_user = msg.get("from", {})
    username = normalize_username(from_user.get("username"))

    parts = text.split(maxsplit=1)
    command = parts[0].split("@", 1)[0].lower() if parts else ""
    argument = parts[1].strip() if len(parts) > 1 else ""

    if not db_manager.verify_id(chat_id):
        db_manager.record_access_request(chat_id, username)
        send_message(chat_id, get_plans_message())
        return

    if username:
        db_manager.update_username(chat_id, username)

    if chat_id in pending_plan_edits:
        if command == "/cancelar":
            pending_plan_edits.discard(chat_id)
            send_message(chat_id, "❌ Edición de planes cancelada.")
            return
        if text and not text.startswith("/"):
            db_manager.set_setting("plans_message", text)
            pending_plan_edits.discard(chat_id)
            send_message(chat_id, "✅ Planes actualizados correctamente.")
            return
        send_message(
            chat_id,
            "✏️ Estás editando los planes. Envía el nuevo texto o /cancelar para cancelar.",
        )
        return

    if command == "/start":
        send_message(
            chat_id,
            "👋 Bienvenido a Video Compress\n\n 🔗 Envíame un enlace directo de un video o de alguna red social, me encargo de descargarlo y comprimirlo.\n\n📲 Múltiples plataformas soportadas, ejemplo:\n -YouTube\n -TikTok\n -Instragram\n -Muchos más\n\n💛 Que disfrutes"
        )
        return

    if command == "/id":
        send_message(chat_id, f"🆔 Tu ID es: {chat_id}")
        return

    if command == "/planes":
        send_message(chat_id, get_plans_message())
        return

    if command == "/editarplanes":
        if not db_manager.verify_admin(chat_id):
            send_message(chat_id, "❌ Solo los administradores pueden usar /editarplanes.")
            return
        if argument:
            db_manager.set_setting("plans_message", argument)
            send_message(chat_id, "✅ Planes actualizados correctamente.")
        else:
            pending_plan_edits.add(chat_id)
            send_message(
                chat_id,
                "✏️ Envía el nuevo mensaje de planes. Puedes usar varias líneas y emojis.\n\n"
                "Para cancelar, envía /cancelar.",
            )
        return

    if command == "/resetplanes":
        if not db_manager.verify_admin(chat_id):
            send_message(chat_id, "❌ Solo los administradores pueden usar /resetplanes.")
            return
        db_manager.delete_setting("plans_message")
        send_message(chat_id, "✅ Planes restablecidos al mensaje por defecto.")
        return

    if command in ("/add", "/admin"):
        if not db_manager.verify_admin(chat_id):
            send_message(chat_id, f"❌ Solo los administradores pueden usar {command}.")
            return
        role = "admin" if command == "/admin" else "user"
        handle_add(chat_id, argument, role)
        return

    if command == "/kick":
        if not db_manager.verify_admin(chat_id):
            send_message(chat_id, "❌ Solo los administradores pueden usar /kick.")
            return
        handle_kick(chat_id, argument)
        return

    if msg.get("document") and pending.get(chat_id, {}).get("awaiting_subtitle"):
        handle_manual_subtitle(chat_id, msg["document"])
        return

    if pending.get(chat_id, {}).get("awaiting_subtitle"):
        match = URL_RE.search(text) if text else None
        if match:
            pending.pop(chat_id, None)
        else:
            send_message(
                chat_id,
                "📄 Envía el archivo .srt con los subtítulos o manda un enlace nuevo para cancelar.",
            )
            return

    if not text:
        send_message(chat_id, "Mándame un enlace de video para comprimir.")
        return

    match = URL_RE.search(text)
    if not match:
        send_message(chat_id, "❓ No detecté ningún enlace. Mándame una URL válida.")
        return

    video_url = match.group(0)

    message_id = send_message_with_keyboard(
        chat_id,
        "🗜️ Selecciona el nivel de compresión:",
        scale_keyboard()
    )

    if message_id:
        pending[chat_id] = {
            "video_url": video_url,
            "message_id": message_id,
        }
    else:
        send_message(chat_id, "❌ No pude mostrar las opciones. Inténtalo de nuevo.")


def handle_callback(cq):
    chat_id = cq["message"]["chat"]["id"]
    message_id = cq["message"]["message_id"]
    data = cq.get("data", "")

    if not db_manager.verify_id(chat_id):
        username = normalize_username(cq.get("from", {}).get("username"))
        db_manager.record_access_request(chat_id, username)
        answer_callback(
            cq["id"],
            "❌ Tu plan ha vencido. Usa /planes para renovar.",
            show_alert=True,
        )
        return

    answer_callback(cq["id"])

    if data.startswith("level:"):
        level = data.split(":", 1)[1]
        if level not in SCALE_LEVELS:
            edit_message(chat_id, message_id, "❌ Nivel de compresión no válido.")
            return

        info = pending.get(chat_id)
        if not info:
            edit_message(chat_id, message_id, "⚠️ Sesión expirada. Manda el enlace otra vez.")
            return

        edit_message(
            chat_id,
            message_id,
            "💬 Selecciona los subtítulos:",
            reply_markup=subtitle_keyboard(level),
        )
        return

    if data.startswith("subs:"):
        parts = data.split(":")
        if len(parts) != 3:
            return

        _, level, mode = parts
        scale = SCALE_LEVELS.get(level)
        if scale is None:
            edit_message(chat_id, message_id, "❌ Nivel de compresión no válido.")
            return

        if mode not in SUBTITLE_MODES:
            edit_message(chat_id, message_id, "❌ Opción de subtítulos no válida.")
            return

        if mode == "manual":
            info = pending.get(chat_id)
            if not info:
                edit_message(chat_id, message_id, "⚠️ Sesión expirada. Manda el enlace otra vez.")
                return
            info["level"] = level
            info["awaiting_subtitle"] = True
            info.pop("subtitle_file_id", None)
            edit_message(chat_id, message_id, "📄 Envía el archivo .srt con los subtítulos.")
            return

        info = pending.pop(chat_id, None)
        if not info:
            edit_message(chat_id, message_id, "⚠️ Sesión expirada. Manda el enlace otra vez.")
            return

        enqueue_job(
            chat_id,
            info["video_url"],
            scale,
            mode,
            message_id=message_id,
        )
        return

    if data.startswith("manual:"):
        parts = data.split(":")
        if len(parts) != 3:
            return

        _, level, mode = parts
        scale = SCALE_LEVELS.get(level)
        if scale is None:
            edit_message(chat_id, message_id, "❌ Nivel de compresión no válido.")
            return

        if mode not in ("soft", "burned"):
            edit_message(chat_id, message_id, "❌ Opción de subtítulos no válida.")
            return

        info = pending.get(chat_id)
        if not info or info.get("awaiting_subtitle") or not info.get("subtitle_file_id"):
            edit_message(chat_id, message_id, "⚠️ Sesión expirada. Manda el enlace otra vez.")
            return

        pending.pop(chat_id, None)
        enqueue_job(
            chat_id,
            info["video_url"],
            scale,
            mode,
            info["subtitle_file_id"],
            message_id=message_id,
        )


def refresh_queued_positions(chat_id):
    queued = db_manager.get_queued_jobs_for_chat(chat_id)
    for position, job in enumerate(queued, start=1):
        if job["message_id"] is not None:
            edit_message(chat_id, job["message_id"], queue_text(position))


def dispatch_next_job(chat_id):
    while not db_manager.has_active_job_for_chat(chat_id):
        job = db_manager.get_next_queued_job(chat_id)
        if not job:
            return
        db_manager.mark_job_dispatching(job["id"])
        if trigger_workflow(
            job["video_url"],
            chat_id,
            job["scale"],
            job["subtitles"],
            job["subtitle_file_id"] or "",
            message_id=job["message_id"],
            job_id=job["id"],
        ):
            db_manager.mark_job_running(job["id"])
            if job["message_id"] is not None:
                edit_message(chat_id, job["message_id"], progress_text())
            if db_manager.get_next_queued_job(chat_id) is not None:
                refresh_queued_positions(chat_id)
            return

        db_manager.finish_job(job["id"], "failed", error="dispatch failed")
        if job["message_id"] is not None:
            edit_message(
                chat_id,
                job["message_id"],
                status_text("❌ No pude iniciar la compresión. Inténtalo más tarde."),
            )


def enqueue_job(
    chat_id,
    video_url,
    scale,
    subtitles,
    subtitle_file_id="",
    message_id=None,
):
    job_id = db_manager.create_job(
        chat_id,
        video_url,
        scale,
        subtitles,
        subtitle_file_id or None,
        message_id,
    )
    if db_manager.has_active_job_for_chat(chat_id):
        if message_id is not None:
            position = db_manager.count_queued_jobs(chat_id)
            edit_message(chat_id, message_id, queue_text(position))
        return job_id

    dispatch_next_job(chat_id)
    job = db_manager.get_job(job_id)
    if job is not None and job["status"] == "queued":
        refresh_queued_positions(chat_id)
    return job_id


def parse_db_utc(value):
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return None


def process_jobs():
    active_jobs = db_manager.get_active_jobs()
    if active_jobs:
        runs = get_workflow_runs()
        if runs is not None:
            runs_by_title = {}
            for run in runs:
                title = run.get("display_title")
                if title and title not in runs_by_title:
                    runs_by_title[title] = run

            finished_chats = set()
            now = datetime.now(timezone.utc)
            for job in active_jobs:
                run = runs_by_title.get(f"video-job-{job['id']}")
                run_id = run.get("id") if run else None
                if run:
                    if job["status"] != "running":
                        db_manager.mark_job_running(job["id"], run_id)
                    elif run_id != job["github_run_id"]:
                        db_manager.set_job_github_run_id(job["id"], run_id)

                    if run.get("status") == "completed":
                        conclusion = run.get("conclusion") or "unknown"
                        if conclusion == "success":
                            db_manager.finish_job(
                                job["id"],
                                "done",
                                github_run_id=run_id,
                            )
                        else:
                            db_manager.finish_job(
                                job["id"],
                                "failed",
                                error=conclusion,
                                github_run_id=run_id,
                            )
                            if (
                                conclusion == "cancelled"
                                and job["message_id"] is not None
                            ):
                                edit_message(
                                    job["chat_id"],
                                    job["message_id"],
                                    status_text("❌ La compresión fue cancelada."),
                                )
                        finished_chats.add(job["chat_id"])
                    continue

                dispatched_at = parse_db_utc(
                    job["dispatched_at"] or job["created_at"]
                )
                if (
                    dispatched_at is not None
                    and (now - dispatched_at).total_seconds()
                    > JOB_RUN_NOT_FOUND_GRACE
                ):
                    db_manager.finish_job(
                        job["id"],
                        "failed",
                        error="workflow run not found",
                    )
                    if job["message_id"] is not None:
                        edit_message(
                            job["chat_id"],
                            job["message_id"],
                            status_text("❌ No se encontró el workflow de compresión."),
                        )
                    finished_chats.add(job["chat_id"])

            for chat_id in finished_chats:
                dispatch_next_job(chat_id)

    for chat_id in db_manager.get_chats_with_queued_jobs():
        if not db_manager.has_active_job_for_chat(chat_id):
            dispatch_next_job(chat_id)


def check_expired_users():
    for chat_id in db_manager.get_expired_users_to_notify():
        send_message(
            chat_id,
            "⏰ Tu plan ha vencido. Usa /planes para ver los planes disponibles y renovar.",
        )
        db_manager.mark_expiry_notified(chat_id)


def main():
    print("🤖 Bot started. Waiting for messages...")
    offset = None
    next_expiry_check = 0
    next_job_check = 0
    try:
        while True:
            now = time.time()
            if now >= next_expiry_check:
                try:
                    check_expired_users()
                except Exception as e:
                    print(f"[check_expired_users] {e}")
                next_expiry_check = time.time() + 2 * 60 * 60

            if now >= next_job_check:
                try:
                    process_jobs()
                except Exception as e:
                    print(f"[process_jobs] {e}")
                next_job_check = time.time() + JOB_CHECK_INTERVAL

            poll_timeout = 5 if db_manager.has_active_or_queued_jobs() else 30
            updates = get_updates(offset, poll_timeout=poll_timeout)
            for update in updates.get("result", []):
                offset = update["update_id"] + 1

                msg = update.get("message")
                if msg:
                    try:
                        handle_message(msg)
                    except Exception as e:
                        print(f"[handle_message] {e}")
                    continue

                cq = update.get("callback_query")
                if cq:
                    try:
                        handle_callback(cq)
                    except Exception as e:
                        print(f"[handle_callback] {e}")
            time.sleep(2)
    finally:
        db_manager.close()


if __name__ == "__main__":
    main()
