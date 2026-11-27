import os
import re
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple

import telebot
from telebot import types

# Токен мен админ ID-ді орта айнымалысынан аламыз (немесе төмендегі резервтік жолға қоя аласың)
BOT_TOKEN = (os.getenv("BOT_TOKEN") or "МҰНДА_БОТ_ТОКЕНІН_ҚОЙ").strip()
ADMIN_ID_RAW = (os.getenv("ADMIN_ID") or "0").strip()
ADMIN_ID = int(ADMIN_ID_RAW) if ADMIN_ID_RAW.isdigit() else 0

if not BOT_TOKEN or BOT_TOKEN == "МҰНДА_БОТ_ТОКЕНІН_ҚОЙ":
    raise ValueError("BOT_TOKEN көрсетілмеген. Орта айнымалысын бер немесе кодқа токенді қой.")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

# -----------------------------
# 1. БАПТАУЛАР ЖӘНЕ КҮЙ (STATE)
# -----------------------------
DEFAULT_AFK_MESSAGE = "Қазір бос емеспін, кейін жауап беремін"

state = {
    # 3-ші функция: Автожауап (AFK / «Бос емеспін» режимі)
    "afk_enabled": False,
    "afk_message": DEFAULT_AFK_MESSAGE,
    # Бір адамға спам жауап бермеу үшін соңғы жауап уақыты (секунд)
    "afk_last_reply": {} ,  # type: Dict[int, float]
    # 1-ші функция: Анти-ссылка сүзгісі
    "anti_link_enabled": True,
    "whitelist_users": set(),  # type: Set[int]
    # 2-ші функция: Өзгертілген хабарламалардың «Ескі -> Жаңа» салыстыруы
    "track_edits": True,
    "message_history": {},  # type: Dict[Tuple[int, int], str]
    # Қайталанатын сөзді бақылау (бұрынғы логикаға қосымша)
    "repeat_filter_enabled": True,
    "word_counts": defaultdict(int),  # type: Dict[Tuple[int, int, str], int]
    # 4-ші функция: Жылдам шаблондар (дайын жауаптар)
    "templates": {
        "рек": "Реквизит: Kaspi / Halyk — жазғанда нақтылаймын.",
        "ереже": "Чат ережесі: спам, рұқсатсыз сілтеме және артық қайталау болмасын.",
        "қазір": "Қазір бос емеспін, кейін жауап беремін",
    },
    # 5-ші функция: Күндізгі қысқа есеп (статистика)
    "stats_day": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    "stats": {
        "links_caught": 0,
        "repeats_deleted": 0,
        "edited_msgs": 0,
        "deleted_msgs": 0,
        "afk_replies": 0,
        "templates_used": 0,
    },
}

URL_PATTERN = re.compile(r"(https?://\S+|www\.\S+|t\.me/\S+|telegram\.me/\S+)", re.IGNORECASE)


def _reset_stats_if_new_day() -> None:
    """Күн ауысқанда күндізгі статистиканы нөлдейді."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if state["stats_day"] != today:
        state["stats_day"] = today
        for key in state["stats"]:
            state["stats"][key] = 0


def _inc_stat(metric_name: str) -> None:
    """Белгілі бір статистика көрсеткішін 1-ге арттырады."""
    _reset_stats_if_new_day()
    if metric_name in state["stats"]:
        state["stats"][metric_name] += 1


def _is_admin(user_id: Optional[int]) -> bool:
    """Админ ID тексерісі (егер ADMIN_ID=0 болса, уақытша ашық күйде тұрады)."""
    if ADMIN_ID == 0:
        return True
    return user_id == ADMIN_ID


def _notify_admin(text: str) -> None:
    """Админге хабарлама жіберу (қате шықса, ботты құлатпай өткізеді)."""
    if not ADMIN_ID:
        return
    try:
        bot.send_message(ADMIN_ID, text)
    except Exception:
        pass


# -----------------------------
# 2. БАСҚАРУ ПӘРМЕНДЕРІ (1–5 ФУНКЦИЯ)
# -----------------------------
@bot.message_handler(commands=["start", "menu"])
def cmd_menu(message: types.Message) -> None:
    if not _is_admin(message.from_user.id if message.from_user else None):
        return
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(types.KeyboardButton("/afk"), types.KeyboardButton("/antilink"))
    kb.row(types.KeyboardButton("/stats"), types.KeyboardButton("/templates"))
    bot.send_message(
        message.chat.id,
        "<b>ShapaMOD басқару панелі:</b>\n"
        "• <code>/afk</code> — «Қазір бос емеспін, кейін жауап беремін» режимін қосу/өшіру\n"
        "• <code>/setafk мәтін</code> — AFK мәтінін өзгерту\n"
        "• <code>/antilink</code> — сілтеме сүзгісін қосу/өшіру\n"
        "• <code>/wl_add ID</code> — досты ақ тізімге қосу\n"
        "• <code>/tpl кілт | мәтін</code> — жылдам шаблон қосу\n"
        "• <code>/t кілт</code> — шаблонды шығару\n"
        "• <code>/stats</code> — күндізгі қысқа есеп",
        reply_markup=kb,
    )


@bot.message_handler(commands=["afk"])
def cmd_afk(message: types.Message) -> None:
    if not _is_admin(message.from_user.id if message.from_user else None):
        return
    state["afk_enabled"] = not state["afk_enabled"]
    status_lbl = "ҚОСУЛЫ" if state["afk_enabled"] else "ӨШІРУЛІ"
    bot.send_message(
        message.chat.id,
        f"<b>AFK режимі:</b> {status_lbl}\n"
        f"<b>Хабарлама:</b> <code>{state['afk_message']}</code>",
    )


@bot.message_handler(commands=["setafk"])
def cmd_set_afk(message: types.Message) -> None:
    if not _is_admin(message.from_user.id if message.from_user else None):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        bot.send_message(
            message.chat.id,
            "Қолдану: <code>/setafk Қазір бос емеспін, кейін жауап беремін</code>",
        )
        return
    state["afk_message"] = parts[1].strip()
    bot.send_message(
        message.chat.id,
        f"AFK мәтіні жаңартылды:\n<code>{state['afk_message']}</code>",
    )


@bot.message_handler(commands=["antilink"])
def cmd_antilink(message: types.Message) -> None:
    if not _is_admin(message.from_user.id if message.from_user else None):
        return
    state["anti_link_enabled"] = not state["anti_link_enabled"]
    status_lbl = "ҚОСУЛЫ" if state["anti_link_enabled"] else "ӨШІРУЛІ"
    bot.send_message(message.chat.id, f"<b>Анти-ссылка:</b> {status_lbl}")


@bot.message_handler(commands=["wl_add"])
def cmd_wl_add(message: types.Message) -> None:
    if not _is_admin(message.from_user.id if message.from_user else None):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip().isdigit():
        bot.send_message(message.chat.id, "Қолдану: <code>/wl_add 123456789</code>")
        return
    uid = int(parts[1].strip())
    state["whitelist_users"].add(uid)
    bot.send_message(message.chat.id, f"<code>{uid}</code> ақ тізімге қосылды.")


@bot.message_handler(commands=["tpl"])
def cmd_add_template(message: types.Message) -> None:
    """4-ші функция: Жылдам шаблон қосу (/tpl кілт | мәтін)."""
    if not _is_admin(message.from_user.id if message.from_user else None):
        return
    raw = (message.text or "").replace("/tpl", "", 1).strip()
    if "|" not in raw:
        bot.send_message(
            message.chat.id,
            "Қолдану: <code>/tpl салам | Сәлем, қалайсың?</code>",
        )
        return
    key_part, val_part = raw.split("|", 1)
    k = key_part.strip().lower()
    v = val_part.strip()
    if not k or not v:
        bot.send_message(message.chat.id, "Кілт сөз де, мәтін де бос болмауы керек.")
        return
    state["templates"][k] = v
    bot.send_message(message.chat.id, f"Шаблон сақталды: <code>{k}</code> -> {v}")


@bot.message_handler(commands=["templates"])
def cmd_list_templates(message: types.Message) -> None:
    if not _is_admin(message.from_user.id if message.from_user else None):
        return
    if not state["templates"]:
        bot.send_message(message.chat.id, "Шаблондар тізімі бос.")
        return
    lines = ["<b>Жылдам шаблондар:</b>"]
    for k, v in state["templates"].items():
        lines.append(f"• <code>/t {k}</code> — {v}")
    bot.send_message(message.chat.id, "\n".join(lines))


@bot.message_handler(commands=["t"])
def cmd_use_template(message: types.Message) -> None:
    """4-ші функция: Дайын шаблонды шығару (/t кілт)."""
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        bot.send_message(message.chat.id, "Қолдану: <code>/t рек</code>")
        return
    k = parts[1].strip().lower()
    tpl_text = state["templates"].get(k)
    if not tpl_text:
        bot.send_message(message.chat.id, f"<code>{k}</code> шаблоны табылмады.")
        return
    _inc_stat("templates_used")
    bot.send_message(message.chat.id, tpl_text)


@bot.message_handler(commands=["stats"])
def cmd_stats(message: types.Message) -> None:
    """5-ші функция: Күндізгі қысқа есеп."""
    if not _is_admin(message.from_user.id if message.from_user else None):
        return
    _reset_stats_if_new_day()
    s = state["stats"]
    bot.send_message(
        message.chat.id,
        f"<b>Күндізгі қысқа есеп ({state['stats_day']}):</b>\n"
        f"• Ұсталған сілтемелер: <b>{s['links_caught']}</b>\n"
        f"• Өшірілген қайталама сөздер: <b>{s['repeats_deleted']}</b>\n"
        f"• Өзгертілген хабарламалар: <b>{s['edited_msgs']}</b>\n"
        f"• Өшірілген хабарламалар: <b>{s['deleted_msgs']}</b>\n"
        f"• AFK автожауаптары: <b>{s['afk_replies']}</b>\n"
        f"• Қолданылған шаблондар: <b>{s['templates_used']}</b>",
    )


# -----------------------------
# 3. ӨЗГЕРТІЛГЕН ЖӘНЕ КЕЛГЕН ХАБАРЛАМАЛАРДЫ БАҚЫЛАУ
# -----------------------------
@bot.edited_message_handler(func=lambda m: True)
def handle_edited_message(message: types.Message) -> None:
    """2-ші функция: Өзгертілген хабарламаны «Ескі -> Жаңа» етіп көрсету."""
    if not state["track_edits"]:
        return
    new_text = (message.text or message.caption or "").strip()
    if not new_text:
        return

    _inc_stat("edited_msgs")
    key = (message.chat.id, message.message_id)
    old_text = state["message_history"].get(key, "(бұрынғы мәтін сақталмаған)")
    state["message_history"][key] = new_text

    sender_name = (
        message.from_user.first_name
        if message.from_user and message.from_user.first_name
        else "Қолданушы"
    )
    sender_id = message.from_user.id if message.from_user else 0

    _notify_admin(
        f"<b>Хабарлама өзгертілді</b> ({sender_name} | <code>{sender_id}</code>):\n"
        f"<b>Ескі:</b> {old_text}\n"
        f"<b>Жаңа:</b> {new_text}"
    )


@bot.message_handler(func=lambda m: True)
def handle_incoming_message(message: types.Message) -> None:
    """Келіп түскен хабарламаларға анти-ссылка, қайталау сүзгісі және AFK қолдану."""
    text_val = (message.text or "").strip()
    if not text_val:
        return

    sender = message.from_user
    sender_id = sender.id if sender else 0
    sender_name = sender.first_name if sender and sender.first_name else "Қолданушы"

    # Хабарлама тарихын сақтаймыз (өзгерген кезде салыстыру үшін)
    state["message_history"][(message.chat.id, message.message_id)] = text_val

    # 1-ші функция: Анти-ссылка (ақ тізімдегілерге тиіспейді)
    if state["anti_link_enabled"] and sender_id not in state["whitelist_users"]:
        if URL_PATTERN.search(text_val):
            _inc_stat("links_caught")
            try:
                bot.delete_message(message.chat.id, message.message_id)
                _inc_stat("deleted_msgs")
            except Exception:
                pass
            _notify_admin(
                f"<b>Сілтеме анықталды</b> ({sender_name} | <code>{sender_id}</code>):\n"
                f"<code>{text_val}</code>"
            )
            return

    # 3-ші рет қайталанатын сөзді тексеру (өзге чаттардағы хабарламалар үшін)
    if state["repeat_filter_enabled"] and message.chat.type != "private":
        first_word = text_val.split()[0].lower()
        rep_key = (message.chat.id, sender_id, first_word)
        state["word_counts"][rep_key] += 1
        if state["word_counts"][rep_key] >= 3:
            state["word_counts"][rep_key] = 0
            _inc_stat("repeats_deleted")
            try:
                bot.delete_message(message.chat.id, message.message_id)
                _inc_stat("deleted_msgs")
            except Exception:
                pass
            return

    # 3-ші функция: Жеке хатта AFK режимі қосулы болса («Қазір бос емеспін, кейін жауап беремін»)
    if state["afk_enabled"] and message.chat.type == "private" and not _is_admin(sender_id):
        now_ts = time.time()
        last_ts = state["afk_last_reply"].get(sender_id, 0.0)
        # Бір адамға 30 секунд сайын ғана жауап береді
        if now_ts - last_ts >= 30.0:
            state["afk_last_reply"][sender_id] = now_ts
            _inc_stat("afk_replies")
            try:
                bot.reply_to(message, state["afk_message"])
            except Exception:
                pass


if __name__ == "__main__":
    print("ShapaMOD бот іске қосылды...")
    bot.infinity_polling(skip_pending=True)
