from datetime import datetime
import os
import threading
import time
from flask import Flask
import requests

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN табылмады!")
if not ADMIN_ID:
    raise RuntimeError("ADMIN_ID табылмады!")

API_URL = f"https://api.telegram.org/bot{BOT_TOKEN}"
app = Flask(__name__)

business_connections: dict[str, dict] = {}
messages_cache: dict[tuple[str, int], dict] = {}

# Қайталанған сөздерді санау: {(business_connection_id, chat_id, user_id): {"text": str, "count": int}}
repeat_tracker: dict[tuple[str, int, int], dict] = {}


@app.route("/")
def health():
    return "Chat monitor bot is running", 200


def run_web():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)


def api_post(method: str, payload: dict):
    try:
        r = requests.post(f"{API_URL}/{method}", json=payload, timeout=20)
        return r.json()
    except Exception as e:
        print(f"API error ({method}):", e)
        return None


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def send_admin(text: str):
    api_post(
        "sendMessage",
        {
            "chat_id": ADMIN_ID,
            "text": text,
            "parse_mode": "HTML",
        },
    )


def forward_to_admin(msg: dict, prefix_html: str):
    send_admin(prefix_html)
    chat_id = msg.get("chat", {}).get("id")
    message_id = msg.get("message_id")
    if chat_id and message_id:
        api_post(
            "copyMessage",
            {
                "chat_id": ADMIN_ID,
                "from_chat_id": chat_id,
                "message_id": message_id,
            },
        )


def format_user(u: dict) -> str:
    if not u:
        return "Белгісіз қолданушы"
    first = u.get("first_name") or ""
    last = u.get("last_name") or ""
    full = (first + " " + last).strip() or "Без имени"
    uname = f"@{u['username']}" if u.get("username") else "username жоқ"
    uid = u.get("id")
    return f"<b>{full}</b> ({uname}) • ID: <code>{uid}</code>"


def format_chat(c: dict) -> str:
    if not c:
        return "Белгісіз чат"
    title = c.get("title") or ((c.get("first_name") or "") + " " + (c.get("last_name") or "")).strip() or "Жеке чат"
    c_type = c.get("type", "private")
    cid = c.get("id")
    return f"<b>{title}</b> ({c_type}) • ID: <code>{cid}</code>"


def extract_text_or_type(msg: dict) -> str:
    if not msg:
        return "Хабарлама кэште сақталмаған"
    parts = []
    if msg.get("text"):
        parts.append(msg["text"])
    if msg.get("caption"):
        parts.append(f"Сипаттама: {msg['caption']}")

    media_map = [
        ("photo", "🖼 Фото"),
        ("video", "🎥 Видео"),
        ("voice", "🎤 Дауыстық хабарлама"),
        ("audio", "🎵 Аудио"),
        ("video_note", "⭕️ Видео-хабарлама (кружок)"),
        ("document", "📎 Файл / Документ"),
        ("sticker", "🎭 Стикер"),
        ("animation", "🎞 GIF / Анимация"),
        ("location", "📍 Геолокация"),
        ("contact", "👤 Контакт"),
    ]
    for field, label in media_map:
        if msg.get(field):
            parts.append(label)

    return "\n".join(parts) if parts else "Басқа форматтағы хабарлама"


def delete_business_msg(bc_id: str, message_id: int) -> dict | None:
    return api_post(
        "deleteBusinessMessages",
        {
            "business_connection_id": bc_id,
            "message_ids": [message_id],
        },
    )


def handle_update(upd: dict):
    if "message" in upd:
        msg = upd["message"]
        text = msg.get("text") or ""
        chat_id = msg.get("chat", {}).get("id")
        if text.startswith("/start") and chat_id:
            api_post(
                "sendMessage",
                {
                    "chat_id": chat_id,
                    "text": (
                        "👁 <b>Чат бақылау + Анти-спам боты қосулы!</b>\n\n"
                        "• Бір сөзді 2 рет жазып, 3-рет қайталаса — 3-шісін автоматты өшіреді\n"
                        "• Өшірілген және өзгертілген хабарламаларды саған жібереді\n\n"
                        "Қосу үшін Telegram баптауларындағы <b>Автоматизация чатов</b> бөліміне ботты қосып, барлық құқықтарды (5/5) ашып қой."
                    ),
                    "parse_mode": "HTML",
                },
            )
        return

    if "business_connection" in upd:
        bc = upd["business_connection"]
        bc_id = bc.get("id")
        user = bc.get("user", {})
        enabled = bc.get("is_enabled", False)

        if bc_id:
            business_connections[bc_id] = bc

        status = "✅ БЕЛСЕНДІ (Қосылды)" if enabled else "❌ ӨШІРІЛДІ (Ажыратылды)"
        send_admin(
            f"🔌 <b>Бизнес-байланыс күйі өзгерді</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"📌 Күйі: {status}\n"
            f"👤 Аккаунт: {format_user(user)}\n"
            f"🕒 Уақыты: <code>{now_str()}</code>"
        )
        return

    if "business_message" in upd:
        msg = upd["business_message"]
        bc_id = msg.get("business_connection_id", "")
        mid = msg.get("message_id")
        sender = msg.get("from", {})
        chat = msg.get("chat", {})
        sender_id = sender.get("id")
        chat_id = chat.get("id")

        if bc_id and mid is not None:
            messages_cache[(bc_id, mid)] = msg
            if len(messages_cache) > 10000:
                oldest_key = next(iter(messages_cache))
                messages_cache.pop(oldest_key, None)

        raw_text = (msg.get("text") or "").strip().lower()
        # Өзіңнен басқа адам (досың) жазса және мәтін болса тексереміз
        if raw_text and sender_id and sender_id != ADMIN_ID and chat_id is not None and mid is not None:
            key = (bc_id, chat_id, sender_id)
            prev = repeat_tracker.get(key)
            if prev and prev["text"] == raw_text:
                prev["count"] += 1
            else:
                repeat_tracker[key] = {"text": raw_text, "count": 1}

            if repeat_tracker[key]["count"] >= 3:
                res = delete_business_msg(bc_id, mid)
                deleted_ok = bool(res and res.get("ok"))
                status_line = "✅ 3-ші хабарлама автоматты өшірілді!" if deleted_ok else f"⚠️ Өшіру мүмкін болмады: <code>{res}</code>"
                send_admin(
                    f"🚫 <b>Бір сөз 3 рет қайталанды!</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"👤 Кім: {format_user(sender)}\n"
                    f"💬 Чат: {format_chat(chat)}\n"
                    f"🔁 Қайталанған сөз: <code>{msg.get('text')}</code>\n"
                    f"📌 Нәтиже: {status_line}"
                )
                return

        content = extract_text_or_type(msg)
        send_admin(
            f"📩 <b>Жаңа хабарлама түсті</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"👤 Жіберуші: {format_user(sender)}\n"
            f"💬 Чат: {format_chat(chat)}\n"
            f"🆔 Хабарлама ID: <code>{mid}</code>\n"
            f"🕒 Уақыты: <code>{now_str()}</code>\n"
            f"📝 Мазмұны:\n<code>{content}</code>"
        )
        return

    if "edited_business_message" in upd:
        msg = upd["edited_business_message"]
        bc_id = msg.get("business_connection_id", "")
        mid = msg.get("message_id")
        old_msg = messages_cache.get((bc_id, mid))
        old_text = extract_text_or_type(old_msg) if old_msg else "Кэште сақталмаған"
        new_text = extract_text_or_type(msg)

        if bc_id and mid is not None:
            messages_cache[(bc_id, mid)] = msg

        sender = msg.get("from", {})
        chat = msg.get("chat", {})

        send_admin(
            f"✏️ <b>Хабарлама өзгертілді!</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"👤 Автор: {format_user(sender)}\n"
            f"💬 Чат: {format_chat(chat)}\n"
            f"🆔 Хабарлама ID: <code>{mid}</code>\n"
            f"🕒 Уақыты: <code>{now_str()}</code>\n\n"
            f"📕 <b>Бұрынғы мәтін:</b>\n<code>{old_text}</code>\n\n"
            f"📗 <b>Жаңа мәтін:</b>\n<code>{new_text}</code>"
        )
        return

    if "deleted_business_messages" in upd:
        d = upd["deleted_business_messages"]
        bc_id = d.get("business_connection_id", "")
        chat = d.get("chat", {})
        msg_ids = d.get("message_ids", [])

        for mid in msg_ids:
            cached = messages_cache.pop((bc_id, mid), None)
            if cached:
                sender = cached.get("from", {})
                text_val = extract_text_or_type(cached)
                prefix = (
                    f"🗑 <b>Хабарлама өшірілді!</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"👤 Автор: {format_user(sender)}\n"
                    f"💬 Чат: {format_chat(chat)}\n"
                    f"🆔 Хабарлама ID: <code>{mid}</code>\n"
                    f"🕒 Уақыты: <code>{now_str()}</code>\n"
                    f"📄 Өшірілген мазмұн:\n<code>{text_val}</code>"
                )
                forward_to_admin(cached, prefix)
            else:
                send_admin(
                    f"🗑 <b>Хабарлама өшірілді!</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"💬 Чат: {format_chat(chat)}\n"
                    f"🆔 Хабарлама ID: <code>{mid}</code>\n"
                    f"🕒 Уақыты: <code>{now_str()}</code>\n"
                    f"⚠️ <i>Бұл хабарлама кэште жоқ.</i>"
                )


def polling_loop():
    offset = None
    allowed_updates = [
        "message",
        "business_connection",
        "business_message",
        "edited_business_message",
        "deleted_business_messages",
    ]
    while True:
        try:
            params = {"timeout": 30, "allowed_updates": allowed_updates}
            if offset is not None:
                params["offset"] = offset
            r = requests.get(f"{API_URL}/getUpdates", params=params, timeout=40)
            data = r.json()
            if data.get("ok"):
                for upd in data.get("result", []):
                    offset = upd["update_id"] + 1
                    handle_update(upd)
            else:
                time.sleep(2)
        except Exception as e:
            print("Polling error:", e)
            time.sleep(3)


if __name__ == "__main__":
    threading.Thread(target=run_web, daemon=True).start()
    polling_loop()
