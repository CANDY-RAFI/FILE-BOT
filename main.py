import os
import io
import time
import zipfile
import logging
import sqlite3
import threading
import subprocess
from datetime import datetime
from flask import Flask, request
import telebot
from telebot import types
from PIL import Image, ImageOps

# ═══════════════════════════════════════
# ⚙️ SYSTEM CONFIGURATIONS & CREDENTIALS
# ═══════════════════════════════════════
BOT_TOKEN = "9107073275:AAEChidwhG41ZAQZLyQi7Ci9_OX0Zb7Wwp0"
PRIMARY_ADMIN_ID = 6788788375
DEV_USERNAME = "grey_nethunter"

PORT = int(os.environ.get("PORT", 8080))
RENDER_URL = os.environ.get("RENDER_EXTERNAL_URL", "")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")
app = Flask(__name__)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", 
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ═══════════════════════════════════════
# 🗄️ SQLITE DATABASE & STORAGE ENGINE
# ═══════════════════════════════════════
DB_DIR = "data"
TEMP_DIR = "temp_workspace"
DB_PATH = os.path.join(DB_DIR, "bot_database.db")

os.makedirs(DB_DIR, exist_ok=True)
os.makedirs(TEMP_DIR, exist_ok=True)

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    cursor.execute('''CREATE TABLE IF NOT EXISTS users (
                        user_id INTEGER PRIMARY KEY,
                        username TEXT,
                        joined_date TEXT,
                        is_banned INTEGER DEFAULT 0
                    )''')
    
    cursor.execute('''CREATE TABLE IF NOT EXISTS admins (
                        user_id INTEGER PRIMARY KEY
                    )''')

    cursor.execute('''CREATE TABLE IF NOT EXISTS settings (
                        key TEXT PRIMARY KEY,
                        value TEXT
                    )''')
    
    defaults = {
        "welcome_text": "ᴜɴɪᴠᴇʀꜱᴀʟ ꜰɪʟᴇ ᴄᴏɴᴠᴇʀᴛᴇʀ, ᴍᴇᴅɪᴀ ᴇɴɢɪɴᴇ & ᴢɪᴘ ᴀʀᴄʜɪᴠᴇʀ. ꜱᴇʟᴇᴄᴛ ᴀɴ ᴏᴘᴇʀᴀᴛɪᴏɴ ʙᴇʟᴏᴡ.",
        "welcome_banner": "",
        "welcome_banner_type": "photo"
    }
    for k, v in defaults.items():
        cursor.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))
        
    cursor.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (PRIMARY_ADMIN_ID,))
    conn.commit()
    conn.close()

def db_query(query, params=(), fetchone=False, fetchall=False, commit=False):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(query, params)
    result = None
    if fetchone:
        result = cursor.fetchone()
    elif fetchall:
        result = cursor.fetchall()
    if commit:
        conn.commit()
    conn.close()
    return result

def get_setting(key):
    res = db_query("SELECT value FROM settings WHERE key = ?", (key,), fetchone=True)
    return res[0] if res else ""

def set_setting(key, value):
    db_query("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value), commit=True)

def is_admin(user_id):
    res = db_query("SELECT user_id FROM admins WHERE user_id = ?", (user_id,), fetchone=True)
    return res is not None or user_id == PRIMARY_ADMIN_ID

# ═══════════════════════════════════════
# ⏱️ AUTOMATIC 12-HOUR BACKUP SCHEDULER
# ═══════════════════════════════════════
def auto_backup_task():
    while True:
        try:
            time.sleep(43200)  # 12 Hours
            if os.path.exists(DB_PATH):
                admins = db_query("SELECT user_id FROM admins", fetchall=True) or [(PRIMARY_ADMIN_ID,)]
                for admin in admins:
                    admin_id = admin[0]
                    try:
                        with open(DB_PATH, "rb") as f:
                            bot.send_document(
                                admin_id,
                                f,
                                caption=(
                                    "┌ ── ᴀᴜᴛᴏᴍᴀᴛɪᴄ ꜱʏꜱᴛᴇᴍ ʙᴀᴄᴋᴜᴘ ──\n"
                                    f"├ ᴅᴀᴛᴇ: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                                    "├ ɪɴᴛᴇʀᴠᴀʟ: 12 ʜᴏᴜʀꜱ\n"
                                    f"└ ᴅᴇᴠ: @{DEV_USERNAME}"
                                )
                            )
                    except Exception as e:
                        logger.error(f"Backup error: {e}")
        except Exception as e:
            logger.error(f"Auto-backup routine error: {e}")

# Session States
user_states = {}
zip_queues = {}

# ═══════════════════════════════════════
# 🎨 MODERN GEOMETRIC UI & ANIMATIONS
# ═══════════════════════════════════════
def update_ui(chat_id, message_id, text, reply_markup=None):
    try:
        bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            reply_markup=reply_markup,
            parse_mode="HTML"
        )
        return message_id
    except Exception:
        try:
            bot.delete_message(chat_id, message_id)
        except Exception:
            pass
        msg = bot.send_message(chat_id, text, reply_markup=reply_markup, parse_mode="HTML")
        return msg.message_id

def block_loader(chat_id, message_id, title="ᴘʀᴏᴄᴇꜱꜱɪɴɢ"):
    frames = [
        "<code>[▓░░░░░░░░░] 10%</code>",
        "<code>[▓▓▓▓░░░░░░] 40%</code>",
        "<code>[▓▓▓▓▓▓▓░░░] 70%</code>",
        "<code>[▓▓▓▓▓▓▓▓▓▓] 100%</code>"
    ]
    for frame in frames:
        try:
            bot.edit_message_text(
                f"┌ ── ◈ <b>{title}</b>\n├ ᴇxᴇᴄᴜᴛɪɴɢ ᴄᴏʀᴇ ᴛᴀꜱᴋ...\n└ {frame}",
                chat_id=chat_id,
                message_id=message_id,
                parse_mode="HTML"
            )
            time.sleep(0.2)
        except Exception:
            pass

# ═══════════════════════════════════════
# 🎛️ INLINE KEYBOARDS (NO STANDARD EMOJIS)
# ═══════════════════════════════════════
def main_menu_keyboard(user_id):
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("◈ ɪᴍᴀɢᴇ ꜱᴛᴜᴅɪᴏ", callback_data="cat_image"),
        types.InlineKeyboardButton("❖ ᴠɪᴅᴇᴏ & ᴀᴜᴅɪᴏ", callback_data="cat_media")
    )
    markup.add(
        types.InlineKeyboardButton("▣ ᴢɪᴘ ᴀʀᴄʜɪᴠᴇʀ", callback_data="cat_zip"),
        types.InlineKeyboardButton("▤ ᴛᴇxᴛ & ᴅᴏᴄ ᴛᴏᴏʟꜱ", callback_data="cat_doc")
    )
    if is_admin(user_id):
        markup.add(types.InlineKeyboardButton("⬡ ꜱᴜᴘᴇʀ ᴀᴅᴍɪɴ ᴘᴀɴᴇʟ", callback_data="admin_panel"))
    return markup

def image_studio_keyboard():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("▸ ᴛᴏ ᴘɴɢ (ʜᴅ)", callback_data="img_png"),
        types.InlineKeyboardButton("▸ ᴛᴏ ᴊᴘɢ (ʜɪɢʜ)", callback_data="img_jpg"),
        types.InlineKeyboardButton("▸ ᴛᴏ ᴡᴇʙᴘ", callback_data="img_webp"),
        types.InlineKeyboardButton("▸ ᴛᴏ ɪᴄᴏ (ɪᴄᴏɴ)", callback_data="img_ico"),
        types.InlineKeyboardButton("▸ ᴛᴏ ᴘᴅꜰ ᴅᴏᴄ", callback_data="img_pdf"),
        types.InlineKeyboardButton("▸ ᴘʜᴏᴛᴏ ᴛᴏ ᴛxᴛ (ᴀꜱᴄɪɪ)", callback_data="img_ascii"),
        types.InlineKeyboardButton("▸ ɢʀᴀʏꜱᴄᴀʟᴇ ꜰɪʟᴛᴇʀ", callback_data="img_gray"),
        types.InlineKeyboardButton("▸ ɪɴᴠᴇʀᴛ ᴄᴏʟᴏʀꜱ", callback_data="img_invert")
    )
    markup.add(types.InlineKeyboardButton("◂ ᴍᴀɪɴ ᴍᴇɴᴜ", callback_data="menu_main"))
    return markup

def media_studio_keyboard():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("▸ ᴠɪᴅᴇᴏ ᴛᴏ ᴊᴘɢ ꜰʀᴀᴍᴇ", callback_data="vid_jpg"),
        types.InlineKeyboardButton("▸ ᴠɪᴅᴇᴏ ᴛᴏ ᴘɴɢ ꜰʀᴀᴍᴇ", callback_data="vid_png"),
        types.InlineKeyboardButton("▸ ᴠɪᴅᴇᴏ ᴛᴏ ɢɪꜰ", callback_data="vid_gif"),
        types.InlineKeyboardButton("▸ ᴇxᴛʀᴀᴄᴛ ᴍᴘ3 ᴀᴜᴅɪᴏ", callback_data="vid_mp3")
    )
    markup.add(types.InlineKeyboardButton("◂ ᴍᴀɪɴ ᴍᴇɴᴜ", callback_data="menu_main"))
    return markup

def zip_studio_keyboard(count=0):
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton(f"✓ ᴄʀᴇᴀᴛᴇ ᴢɪᴘ ({count})", callback_data="zip_build"),
        types.InlineKeyboardButton("✕ ᴄʟᴇᴀʀ Qᴜᴇᴜᴇ", callback_data="zip_clear")
    )
    markup.add(types.InlineKeyboardButton("▸ ᴇxᴛʀᴀᴄᴛ ᴢɪᴘ ꜰɪʟᴇ", callback_data="zip_extract"))
    markup.add(types.InlineKeyboardButton("◂ ᴍᴀɪɴ ᴍᴇɴᴜ", callback_data="menu_main"))
    return markup

def doc_studio_keyboard():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("▸ ᴛᴇxᴛ ᴛᴏ .ᴛxᴛ ꜰɪʟᴇ", callback_data="doc_txt"),
        types.InlineKeyboardButton("▸ ᴛᴇxᴛ ᴛᴏ .ʜᴛᴍʟ", callback_data="doc_html"),
        types.InlineKeyboardButton("▸ ᴛᴇxᴛ ᴛᴏ .ᴊꜱᴏɴ", callback_data="doc_json"),
        types.InlineKeyboardButton("▸ ᴛᴇxᴛ ᴛᴏ .ᴘʏ", callback_data="doc_py")
    )
    markup.add(types.InlineKeyboardButton("◂ ᴍᴀɪɴ ᴍᴇɴᴜ", callback_data="menu_main"))
    return markup

def admin_panel_keyboard():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("◈ ᴜᴘᴅᴀᴛᴇ ʙᴀɴɴᴇʀ", callback_data="adm_banner"),
        types.InlineKeyboardButton("◈ ᴜᴘᴅᴀᴛᴇ ᴡᴇʟᴄᴏᴍᴇ", callback_data="adm_welcome")
    )
    markup.add(
        types.InlineKeyboardButton("◈ ᴀᴅᴅ ᴀᴅᴍɪɴ", callback_data="adm_add_admin"),
        types.InlineKeyboardButton("◈ ᴀᴅᴍɪɴ ʟɪꜱᴛ", callback_data="adm_list_admins")
    )
    markup.add(
        types.InlineKeyboardButton("◈ ʙᴀɴ ᴜꜱᴇʀ", callback_data="adm_ban_user"),
        types.InlineKeyboardButton("◈ ᴜɴʙᴀɴ ᴜꜱᴇʀ", callback_data="adm_unban_user")
    )
    markup.add(
        types.InlineKeyboardButton("◈ ꜱᴛᴀᴛɪꜱᴛɪᴄꜱ", callback_data="adm_stats"),
        types.InlineKeyboardButton("◈ ʙʀᴏᴀᴅᴄᴀꜱᴛ", callback_data="adm_broadcast")
    )
    markup.add(
        types.InlineKeyboardButton("◈ ɢᴇᴛ ʙᴀᴄᴋᴜᴘ", callback_data="adm_export"),
        types.InlineKeyboardButton("◈ ʀᴇꜱᴛᴏʀᴇ ᴅʙ", callback_data="adm_restore_db")
    )
    markup.add(
        types.InlineKeyboardButton("◈ ʙᴀɴɴᴇᴅ ʟɪꜱᴛ", callback_data="adm_banned_list"),
        types.InlineKeyboardButton("◂ ᴍᴀɪɴ ᴍᴇɴᴜ", callback_data="menu_main")
    )
    return markup

def back_keyboard(target="menu_main"):
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("◂ ʙᴀᴄᴋ", callback_data=target))
    return markup

# ═══════════════════════════════════════
# 🚀 START COMMAND & WELCOME RENDERER
# ═══════════════════════════════════════
@bot.message_handler(commands=['start'])
def handle_start(message):
    user = message.from_user
    chat_id = message.chat.id

    db_user = db_query("SELECT is_banned FROM users WHERE user_id = ?", (user.id,), fetchone=True)
    if db_user and db_user[0] == 1:
        bot.send_message(chat_id, "┌ ── ✕ ᴀᴄᴄᴇꜱꜱ ᴅᴇɴɪᴇᴅ ──\n└ ʏᴏᴜʀ ᴀᴄᴄᴏᴜɴᴛ ɪꜱ ʙᴀɴɴᴇᴅ ꜰʀᴏᴍ ᴛʜɪꜱ ꜱʏꜱᴛᴇᴍ.", parse_mode="HTML")
        return

    if not db_user:
        date_str = datetime.now().strftime("%Y-%m-%d")
        db_query("INSERT INTO users (user_id, username, joined_date) VALUES (?, ?, ?)", 
                 (user.id, user.username, date_str), commit=True)

    user_states.pop(user.id, None)
    render_main_menu(chat_id, user)

def render_main_menu(chat_id, user, message_id=None):
    welcome_text = get_setting("welcome_text")
    banner_id = get_setting("welcome_banner")
    banner_type = get_setting("welcome_banner_type") or "photo"
    markup = main_menu_keyboard(user.id)

    text = (
        "┌ ── ❖ ❮ ᴜɴɪᴠᴇʀꜱᴀʟ ꜰɪʟᴇ ᴇɴɢɪɴᴇ ❯ ❖ ──\n"
        f"├ {welcome_text}\n"
        "│\n"
        f"├ ◈ ᴏᴘᴇʀᴀᴛᴏʀ: <code>{user.first_name}</code>\n"
        f"├ ◈ ᴜꜱᴇʀ ɪᴅ: <code>{user.id}</code>\n"
        f"└ ◈ ᴅᴇᴠ: @{DEV_USERNAME}"
    )

    if banner_id and not message_id:
        try:
            if banner_type == "photo":
                bot.send_photo(chat_id, banner_id, caption=text, reply_markup=markup, parse_mode="HTML")
                return
            elif banner_type == "video":
                bot.send_video(chat_id, banner_id, caption=text, reply_markup=markup, parse_mode="HTML")
                return
            elif banner_type == "animation":
                bot.send_animation(chat_id, banner_id, caption=text, reply_markup=markup, parse_mode="HTML")
                return
        except Exception:
            pass

    if message_id:
        update_ui(chat_id, message_id, text, markup)
    else:
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")

# ═══════════════════════════════════════
# 🕹️ INLINE CALLBACK ROUTER
# ═══════════════════════════════════════
@bot.callback_query_handler(func=lambda call: True)
def handle_callbacks(call):
    user = call.from_user
    chat_id = call.message.chat.id
    message_id = call.message.message_id
    data = call.data

    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass

    if data == "menu_main":
        user_states.pop(user.id, None)
        render_main_menu(chat_id, user, message_id)

    # CATEGORY MENUS
    elif data == "cat_image":
        text = (
            "┌ ── ◈ <b>ɪᴍᴀɢᴇ ᴄᴏɴᴠᴇʀꜱɪᴏɴ ꜱᴛᴜᴅɪᴏ</b>\n"
            "├ ᴄᴏɴᴠᴇʀᴛ ᴀɴʏ ɪᴍᴀɢᴇ ᴛᴏ ʜɪɢʜ-Qᴜᴀʟɪᴛʏ ᴘɴɢ, ᴊᴘɢ, ᴡᴇʙᴘ, ɪᴄᴏ, ᴘᴅꜰ ᴏʀ ᴀꜱᴄɪɪ ᴛxᴛ.\n"
            "└ ▸ ꜱᴇʟᴇᴄᴛ ᴛᴀʀɢᴇᴛ ꜰᴏʀᴍᴀᴛ ʙᴇʟᴏᴡ:"
        )
        update_ui(chat_id, message_id, text, image_studio_keyboard())

    elif data == "cat_media":
        text = (
            "┌ ── ❖ <b>ᴠɪᴅᴇᴏ & ᴀᴜᴅɪᴏ ᴇɴɢɪɴᴇ</b>\n"
            "├ ᴇxᴛʀᴀᴄᴛ ʜᴅ ᴊᴘɢ/ᴘɴɢ ꜰʀᴀᴍᴇꜱ, ɢɪꜰ ᴀɴɪᴍᴀᴛɪᴏɴꜱ ᴏʀ ᴍᴘ3 ᴀᴜᴅɪᴏ ꜰʀᴏᴍ ᴠɪᴅᴇᴏꜱ.\n"
            "└ ▸ ꜱᴇʟᴇᴄᴛ ᴛᴀʀɢᴇᴛ ᴏᴘᴇʀᴀᴛɪᴏɴ:"
        )
        update_ui(chat_id, message_id, text, media_studio_keyboard())

    elif data == "cat_zip":
        q_count = len(zip_queues.get(user.id, []))
        user_states[user.id] = {"mode": "zip_collect"}
        text = (
            "┌ ── ▣ <b>ᴢɪᴘ ᴀʀᴄʜɪᴠᴇ ᴍᴀɴᴀɢᴇʀ</b>\n"
            "├ ꜱᴇɴᴅ ᴀɴʏ ꜰɪʟᴇꜱ, ᴘʜᴏᴛᴏꜱ, ᴠɪᴅᴇᴏꜱ ᴏʀ ᴅᴏᴄᴜᴍᴇɴᴛꜱ ɴᴏᴡ.\n"
            f"├ ◈ ᴄᴜʀʀᴇɴᴛ ꜰɪʟᴇꜱ ɪɴ Qᴜᴇᴜᴇ: <code>{q_count}</code>\n"
            "└ ▸ ᴄʟɪᴄᴋ <b>ᴄʀᴇᴀᴛᴇ ᴢɪᴘ</b> ᴡʜᴇɴ ʀᴇᴀᴅʏ."
        )
        update_ui(chat_id, message_id, text, zip_studio_keyboard(q_count))

    elif data == "cat_doc":
        text = (
            "┌ ── ▤ <b>ᴛᴇxᴛ & ᴅᴏᴄᴜᴍᴇɴᴛ ɢᴇɴᴇʀᴀᴛᴏʀ</b>\n"
            "├ ᴄʀᴇᴀᴛᴇ ɪɴꜱᴛᴀɴᴛ .ᴛxᴛ, .ʜᴛᴍʟ, .ᴊꜱᴏɴ ᴏʀ .ᴘʏ ꜰɪʟᴇꜱ ꜰʀᴏᴍ ʀᴀᴡ ᴛᴇxᴛ.\n"
            "└ ▸ ꜱᴇʟᴇᴄᴛ ꜰɪʟᴇ ᴇxᴛᴇɴꜱɪᴏɴ:"
        )
        update_ui(chat_id, message_id, text, doc_studio_keyboard())

    # IMAGE CONVERSION TRIGGERS
    elif data.startswith("img_"):
        fmt = data.split("_")[1]
        user_states[user.id] = {"mode": "image_convert", "target": fmt}
        text = (
            f"┌ ── ◈ <b>ɪᴍᴀɢᴇ ➔ {fmt.upper()} ᴍᴏᴅᴇ</b>\n"
            "├ ᴜᴘʟᴏᴀᴅ ᴀɴʏ ᴘʜᴏᴛᴏ ᴏʀ ɪᴍᴀɢᴇ ᴅᴏᴄᴜᴍᴇɴᴛ ɴᴏᴡ.\n"
            "└ ▸ ʜɪɢʜ-Qᴜᴀʟɪᴛʏ ᴘʀᴏᴄᴇꜱꜱɪɴɢ ᴇɴᴀʙʟᴇᴅ."
        )
        update_ui(chat_id, message_id, text, back_keyboard("cat_image"))

    # MEDIA CONVERSION TRIGGERS
    elif data.startswith("vid_"):
        fmt = data.split("_")[1]
        user_states[user.id] = {"mode": "media_convert", "target": fmt}
        text = (
            f"┌ ── ❖ <b>ᴠɪᴅᴇᴏ ➔ {fmt.upper()} ᴍᴏᴅᴇ</b>\n"
            "├ ᴜᴘʟᴏᴀᴅ ᴀɴʏ ᴠɪᴅᴇᴏ ꜰɪʟᴇ ɴᴏᴡ.\n"
            "└ ▸ ꜰꜰᴍᴘᴇɢ ʜᴅ ᴇɴɢɪɴᴇ ʀᴇᴀᴅʏ."
        )
        update_ui(chat_id, message_id, text, back_keyboard("cat_media"))

    # ZIP ACTIONS
    elif data == "zip_build":
        files = zip_queues.get(user.id, [])
        if not files:
            bot.send_message(chat_id, "┌ ── ✕ <b>Qᴜᴇᴜᴇ ᴇᴍᴘᴛʏ</b>\n└ ꜱᴇɴᴅ ᴀᴛ ʟᴇᴀꜱᴛ 1 ꜰɪʟᴇ ꜰɪʀꜱᴛ.", parse_mode="HTML")
            return
        
        wait_msg = bot.send_message(chat_id, "┌ ── ◈ <b>ᴄᴏᴍᴘʀᴇꜱꜱɪɴɢ ᴢɪᴘ</b>\n└ ɪɴɪᴛɪᴀʟɪᴢɪɴɢ...")
        block_loader(chat_id, wait_msg.message_id, "ʙᴜɪʟᴅɪɴɢ ᴢɪᴘ ᴀʀᴄʜɪᴠᴇ")
        
        zip_filename = os.path.join(TEMP_DIR, f"Archive_{user.id}_{int(time.time())}.zip")
        try:
            with zipfile.ZipFile(zip_filename, 'w', zipfile.ZIP_DEFLATED) as zf:
                for fpath, fname in files:
                    if os.path.exists(fpath):
                        zf.write(fpath, arcname=fname)
            
            with open(zip_filename, "rb") as doc:
                bot.send_document(
                    chat_id, 
                    doc, 
                    caption=(
                        "┌ ── ▣ <b>ᴢɪᴘ ᴀʀᴄʜɪᴠᴇ ᴄʀᴇᴀᴛᴇᴅ</b>\n"
                        f"├ ◈ ᴛᴏᴛᴀʟ ꜰɪʟᴇꜱ: <code>{len(files)}</code>\n"
                        f"└ ◈ ᴅᴇᴠ: @{DEV_USERNAME}"
                    ),
                    reply_markup=main_menu_keyboard(user.id),
                    parse_mode="HTML"
                )
        except Exception as e:
            bot.send_message(chat_id, f"┌ ── ✕ <b>ᴇʀʀᴏʀ</b>\n└ {e}", parse_mode="HTML")
        finally:
            for fpath, _ in files:
                if os.path.exists(fpath): os.remove(fpath)
            if os.path.exists(zip_filename): os.remove(zip_filename)
            zip_queues[user.id] = []
            user_states.pop(user.id, None)
            try: bot.delete_message(chat_id, wait_msg.message_id)
            except: pass

    elif data == "zip_clear":
        files = zip_queues.get(user.id, [])
        for fpath, _ in files:
            if os.path.exists(fpath): os.remove(fpath)
        zip_queues[user.id] = []
        update_ui(
            chat_id, 
            message_id, 
            "┌ ── ▣ <b>Qᴜᴇᴜᴇ ᴄʟᴇᴀʀᴇᴅ</b>\n└ ꜱᴇɴᴅ ɴᴇᴡ ꜰɪʟᴇꜱ ᴛᴏ ᴀᴅᴅ ᴛᴏ ᴢɪᴘ.", 
            zip_studio_keyboard(0)
        )

    elif data == "zip_extract":
        user_states[user.id] = {"mode": "zip_extract"}
        update_ui(
            chat_id, 
            message_id, 
            "┌ ── ▣ <b>ᴢɪᴘ ᴇxᴛʀᴀᴄᴛᴏʀ</b>\n└ ᴜᴘʟᴏᴀᴅ ᴀ <code>.zip</code> ꜰɪʟᴇ ᴛᴏ ᴜɴᴘᴀᴄᴋ ɪᴛꜱ ᴄᴏɴᴛᴇɴᴛꜱ.", 
            back_keyboard("cat_zip")
        )

    # DOC GENERATOR TRIGGERS
    elif data.startswith("doc_"):
        ext = data.split("_")[1]
        user_states[user.id] = {"mode": "doc_create", "ext": ext}
        text = (
            f"┌ ── ▤ <b>ᴄʀᴇᴀᴛᴇ .{ext.upper()} ꜰɪʟᴇ</b>\n"
            "├ ꜱᴇɴᴅ ʏᴏᴜʀ ᴛᴇxᴛ ᴄᴏɴᴛᴇɴᴛ ɴᴏᴡ.\n"
            f"└ ▸ ɪᴛ ᴡɪʟʟ ʙᴇ ᴄᴏɴᴠᴇʀᴛᴇᴅ ɪɴᴛᴏ ᴀ <code>.{ext}</code> ꜰɪʟᴇ."
        )
        update_ui(chat_id, message_id, text, back_keyboard("cat_doc"))

    # SUPER ADMIN PANEL
    elif data == "admin_panel" and is_admin(user.id):
        text = (
            "┌ ── ꜱᴜᴘᴇʀ ᴀᴅᴍɪɴ ᴄᴏɴᴛʀᴏʟ ᴘᴀɴᴇʟ ──\n"
            "│\n"
            "├ ᴍᴀɴᴀɢᴇ ʙᴏᴛ ᴄᴏɴꜰɪɢᴜʀᴀᴛɪᴏɴꜱ &\n"
            "ᴅᴀᴛᴀʙᴀꜱᴇ.\n"
            f"└ ◈ ᴅᴇᴠ: @{DEV_USERNAME}"
        )
        update_ui(chat_id, message_id, text, admin_panel_keyboard())

    elif data.startswith("adm_") and is_admin(user.id):
        handle_admin_actions(call)

# ═══════════════════════════════════════
# 👑 SUPER ADMIN PANEL HANDLERS
# ═══════════════════════════════════════
def handle_admin_actions(call):
    chat_id = call.message.chat.id
    message_id = call.message.message_id
    data = call.data
    user_id = call.from_user.id

    if data == "adm_banner":
        user_states[user_id] = {"mode": "adm_banner_input"}
        bot.send_message(chat_id, "┌ ── ◈ <b>ᴜᴘᴅᴀᴛᴇ ʙᴀɴɴᴇʀ</b>\n└ ꜱᴇɴᴅ ᴘʜᴏᴛᴏ, ᴠɪᴅᴇᴏ ᴏʀ ɢɪꜰ ꜰᴏʀ ᴡᴇʟᴄᴏᴍᴇ ʙᴀɴɴᴇʀ:", parse_mode="HTML")

    elif data == "adm_welcome":
        user_states[user_id] = {"mode": "adm_welcome_input"}
        bot.send_message(chat_id, "┌ ── ◈ <b>ᴜᴘᴅᴀᴛᴇ ᴡᴇʟᴄᴏᴍᴇ</b>\n└ ꜱᴇɴᴅ ɴᴇᴡ ᴡᴇʟᴄᴏᴍᴇ ᴛᴇxᴛ:", parse_mode="HTML")

    elif data == "adm_add_admin":
        user_states[user_id] = {"mode": "adm_add_admin_input"}
        bot.send_message(chat_id, "┌ ── ◈ <b>ᴀᴅᴅ ᴀᴅᴍɪɴ</b>\n└ ꜱᴇɴᴅ ᴜꜱᴇʀ ɪᴅ ᴛᴏ ᴘʀᴏᴍᴏᴛᴇ:", parse_mode="HTML")

    elif data == "adm_list_admins":
        admins = db_query("SELECT user_id FROM admins", fetchall=True)
        txt = "┌ ── ◈ <b>ᴀᴅᴍɪɴ ʟɪꜱᴛ</b>\n"
        for a in admins:
            txt += f"├ ▸ <code>{a[0]}</code>\n"
        txt += f"└ ◈ ᴅᴇᴠ: @{DEV_USERNAME}"
        update_ui(chat_id, message_id, txt, back_keyboard("admin_panel"))

    elif data == "adm_ban_user":
        user_states[user_id] = {"mode": "adm_ban_input"}
        bot.send_message(chat_id, "┌ ── ◈ <b>ʙᴀɴ ᴜꜱᴇʀ</b>\n└ ꜱᴇɴᴅ ᴜꜱᴇʀ ɪᴅ ᴛᴏ ʙᴀɴ:", parse_mode="HTML")

    elif data == "adm_unban_user":
        user_states[user_id] = {"mode": "adm_unban_input"}
        bot.send_message(chat_id, "┌ ── ◈ <b>ᴜɴʙᴀɴ ᴜꜱᴇʀ</b>\n└ ꜱᴇɴᴅ ᴜꜱᴇʀ ɪᴅ ᴛᴏ ᴜɴʙᴀɴ:", parse_mode="HTML")

    elif data == "adm_stats":
        u_count = db_query("SELECT COUNT(*) FROM users", fetchone=True)[0]
        a_count = db_query("SELECT COUNT(*) FROM admins", fetchone=True)[0]
        b_count = db_query("SELECT COUNT(*) FROM users WHERE is_banned = 1", fetchone=True)[0]

        text = (
            "┌ ── ◈ <b>ꜱʏꜱᴛᴇᴍ ꜱᴛᴀᴛɪꜱᴛɪᴄꜱ</b>\n"
            f"├ ▸ ᴛᴏᴛᴀʟ ᴜꜱᴇʀꜱ: <code>{u_count}</code>\n"
            f"├ ▸ ᴀᴄᴛɪᴠᴇ ᴀᴅᴍɪɴꜱ: <code>{a_count}</code>\n"
            f"├ ▸ ʙᴀɴɴᴇᴅ ᴜꜱᴇʀꜱ: <code>{b_count}</code>\n"
            f"└ ◈ ᴅᴇᴠ: @{DEV_USERNAME}"
        )
        update_ui(chat_id, message_id, text, back_keyboard("admin_panel"))

    elif data == "adm_broadcast":
        user_states[user_id] = {"mode": "adm_broadcast_input"}
        bot.send_message(chat_id, "┌ ── ◈ <b>ʙʀᴏᴀᴅᴄᴀꜱᴛ</b>\n└ ꜱᴇɴᴅ ᴍᴇꜱꜱᴀɢᴇ ᴏʀ ᴍᴇᴅɪᴀ ᴛᴏ ʙʀᴏᴀᴅᴄᴀꜱᴛ:", parse_mode="HTML")

    elif data == "adm_export":
        if os.path.exists(DB_PATH):
            with open(DB_PATH, "rb") as f:
                bot.send_document(
                    chat_id, 
                    f, 
                    caption=f"┌ ── ◈ <b>ᴅᴀᴛᴀʙᴀꜱᴇ ʙᴀᴄᴋᴜᴘ</b>\n└ ᴅᴇᴠ: @{DEV_USERNAME}",
                    parse_mode="HTML"
                )
        else:
            bot.send_message(chat_id, "┌ ── ✕ <b>ᴇʀʀᴏʀ</b>\n└ ᴅᴀᴛᴀʙᴀꜱᴇ ɴᴏᴛ ꜰᴏᴜɴᴅ.", parse_mode="HTML")

    elif data == "adm_restore_db":
        user_states[user_id] = {"mode": "waiting_db_file"}
        bot.send_message(chat_id, "┌ ── ◈ <b>ʀᴇꜱᴛᴏʀᴇ ᴅʙ</b>\n└ ᴜᴘʟᴏᴀᴅ ᴀ ᴠᴀʟɪᴅ <code>.db</code> ʙᴀᴄᴋᴜᴘ ꜰɪʟᴇ:", parse_mode="HTML")

    elif data == "adm_banned_list":
        banned = db_query("SELECT user_id, username FROM users WHERE is_banned = 1", fetchall=True)
        txt = "┌ ── ◈ <b>ʙᴀɴɴᴇᴅ ʟɪꜱᴛ</b>\n"
        for b in banned:
            txt += f"├ ▸ <code>{b[0]}</code> (@{b[1]})\n"
        if not banned:
            txt += "├ ▸ ɴᴏ ʙᴀɴɴᴇᴅ ᴜꜱᴇʀꜱ.\n"
        txt += f"└ ◈ ᴅᴇᴠ: @{DEV_USERNAME}"
        update_ui(chat_id, message_id, txt, back_keyboard("admin_panel"))

# ═══════════════════════════════════════
# 🔄 FILE, IMAGE & MEDIA PROCESSING ENGINE
# ═══════════════════════════════════════
def convert_image_file(input_path, target_fmt, user_id):
    img = Image.open(input_path)
    out_base = os.path.join(TEMP_DIR, f"conv_{user_id}_{int(time.time())}")

    if target_fmt == "png":
        out_path = f"{out_base}.png"
        img.save(out_path, "PNG", optimize=True)
        return out_path

    elif target_fmt == "jpg":
        out_path = f"{out_base}.jpg"
        rgb_img = img.convert("RGB")
        rgb_img.save(out_path, "JPEG", quality=98, subsampling=0)
        return out_path

    elif target_fmt == "webp":
        out_path = f"{out_base}.webp"
        img.save(out_path, "WEBP", quality=95)
        return out_path

    elif target_fmt == "ico":
        out_path = f"{out_base}.ico"
        img.save(out_path, format="ICO", sizes=[(256, 256), (128, 128), (64, 64)])
        return out_path

    elif target_fmt == "pdf":
        out_path = f"{out_base}.pdf"
        rgb_img = img.convert("RGB")
        rgb_img.save(out_path, "PDF", resolution=300.0)
        return out_path

    elif target_fmt == "gray":
        out_path = f"{out_base}_gray.png"
        gray = ImageOps.grayscale(img)
        gray.save(out_path, "PNG")
        return out_path

    elif target_fmt == "invert":
        out_path = f"{out_base}_invert.png"
        rgb_img = img.convert("RGB")
        inv = ImageOps.invert(rgb_img)
        inv.save(out_path, "PNG")
        return out_path

    elif target_fmt == "ascii":
        out_path = f"{out_base}_art.txt"
        chars = ["@", "#", "S", "%", "?", "*", "+", ";", ":", ",", "."]
        width = 100
        w_percent = (width / float(img.size[0]))
        h_size = int((float(img.size[1]) * float(w_percent)) * 0.55)
        resized = img.resize((width, max(1, h_size))).convert("L")
        pixels = resized.getdata()
        new_pixels = [chars[pixel // 25] for pixel in pixels]
        new_pixels = ''.join(new_pixels)
        ascii_image = "\n".join([new_pixels[index:(index + width)] for index in range(0, len(new_pixels), width)])
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(ascii_image)
        return out_path

    return None

def convert_media_file(input_path, target_fmt, user_id):
    out_base = os.path.join(TEMP_DIR, f"media_{user_id}_{int(time.time())}")
    if target_fmt == "jpg":
        out_path = f"{out_base}.jpg"
        subprocess.run(["ffmpeg", "-y", "-i", input_path, "-vframes", "1", "-q:v", "2", out_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return out_path
    elif target_fmt == "png":
        out_path = f"{out_base}.png"
        subprocess.run(["ffmpeg", "-y", "-i", input_path, "-vframes", "1", out_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return out_path
    elif target_fmt == "gif":
        out_path = f"{out_base}.gif"
        subprocess.run(["ffmpeg", "-y", "-t", "5", "-i", input_path, "-vf", "fps=12,scale=480:-1:flags=lanczos", out_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return out_path
    elif target_fmt == "mp3":
        out_path = f"{out_base}.mp3"
        subprocess.run(["ffmpeg", "-y", "-i", input_path, "-q:a", "0", "-map", "a", out_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return out_path
    return None

def download_telegram_file(message):
    file_id = None
    file_name = f"file_{int(time.time())}"

    if message.photo:
        file_id = message.photo[-1].file_id
        file_name = f"photo_{int(time.time())}.jpg"
    elif message.document:
        file_id = message.document.file_id
        file_name = message.document.file_name or f"doc_{int(time.time())}"
    elif message.video:
        file_id = message.video.file_id
        file_name = message.video.file_name or f"video_{int(time.time())}.mp4"
    elif message.audio:
        file_id = message.audio.file_id
        file_name = message.audio.file_name or f"audio_{int(time.time())}.mp3"
    elif message.voice:
        file_id = message.voice.file_id
        file_name = f"voice_{int(time.time())}.ogg"
    elif message.animation:
        file_id = message.animation.file_id
        file_name = f"anim_{int(time.time())}.mp4"

    if not file_id:
        return None, None

    file_info = bot.get_file(file_id)
    downloaded = bot.download_file(file_info.file_path)
    save_path = os.path.join(TEMP_DIR, f"{message.from_user.id}_{int(time.time())}_{file_name}")
    with open(save_path, "wb") as f:
        f.write(downloaded)
    return save_path, file_name

# ═══════════════════════════════════════
# 📥 MAIN MESSAGE & MEDIA DISPATCHER
# ═══════════════════════════════════════
@bot.message_handler(content_types=['photo', 'video', 'animation', 'document', 'audio', 'voice', 'text'])
def handle_all_messages(message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    state_obj = user_states.get(user_id)

    if not state_obj:
        # Auto-offer quick actions if user drops a file directly without clicking menu
        if message.photo or message.document or message.video or message.audio:
            fpath, fname = download_telegram_file(message)
            if fpath:
                zip_queues.setdefault(user_id, []).append((fpath, fname))
                q_len = len(zip_queues[user_id])
                user_states[user_id] = {"mode": "zip_collect"}
                text = (
                    "┌ ── ▣ <b>ꜰɪʟᴇ ᴀᴅᴅᴇᴅ ᴛᴏ ᴢɪᴘ Qᴜᴇᴜᴇ</b>\n"
                    f"├ ◈ ꜰɪʟᴇ: <code>{fname}</code>\n"
                    f"├ ◈ ᴛᴏᴛᴀʟ ɪɴ Qᴜᴇᴜᴇ: <code>{q_len}</code>\n"
                    "└ ▸ ꜱᴇɴᴅ ᴍᴏʀᴇ ꜰɪʟᴇꜱ ᴏʀ ᴄʟɪᴄᴋ <b>ᴄʀᴇᴀᴛᴇ ᴢɪᴘ</b>."
                )
                bot.send_message(chat_id, text, reply_markup=zip_studio_keyboard(q_len), parse_mode="HTML")
            return
        render_main_menu(chat_id, message.from_user)
        return

    mode = state_obj.get("mode")

    # 1. ZIP COLLECTOR MODE
    if mode == "zip_collect":
        if message.text and not message.text.startswith("/"):
            # Convert raw text into a .txt file inside zip queue
            fname = f"note_{int(time.time())}.txt"
            fpath = os.path.join(TEMP_DIR, f"{user_id}_{fname}")
            with open(fpath, "w", encoding="utf-8") as f:
                f.write(message.text)
            zip_queues.setdefault(user_id, []).append((fpath, fname))
        else:
            fpath, fname = download_telegram_file(message)
            if fpath:
                zip_queues.setdefault(user_id, []).append((fpath, fname))
        
        q_len = len(zip_queues.get(user_id, []))
        bot.send_message(
            chat_id,
            f"┌ ── ✓ <b>ᴀᴅᴅᴇᴅ ᴛᴏ ᴢɪᴘ Qᴜᴇᴜᴇ</b>\n├ ◈ ᴛᴏᴛᴀʟ ꜰɪʟᴇꜱ: <code>{q_len}</code>\n└ ▸ ꜱᴇɴᴅ ᴍᴏʀᴇ ᴏʀ ᴘʀᴇꜱꜱ <b>ᴄʀᴇᴀᴛᴇ ᴢɪᴘ</b>.",
            reply_markup=zip_studio_keyboard(q_len),
            parse_mode="HTML"
        )

    # 2. ZIP EXTRACTOR MODE
    elif mode == "zip_extract":
        if message.document and message.document.file_name.endswith(".zip"):
            wait_msg = bot.send_message(chat_id, "┌ ── ◈ <b>ᴇxᴛʀᴀᴄᴛɪɴɢ ᴢɪᴘ</b>\n└ ᴘʀᴏᴄᴇꜱꜱɪɴɢ...")
            block_loader(chat_id, wait_msg.message_id, "ᴜɴᴘᴀᴄᴋɪɴɢ ᴀʀᴄʜɪᴠᴇ")
            fpath, _ = download_telegram_file(message)
            extract_dir = os.path.join(TEMP_DIR, f"ext_{user_id}_{int(time.time())}")
            os.makedirs(extract_dir, exist_ok=True)
            try:
                with zipfile.ZipFile(fpath, 'r') as zf:
                    zf.extractall(extract_dir)
                sent_count = 0
                for root, _, files in os.walk(extract_dir):
                    for file in files:
                        full_p = os.path.join(root, file)
                        if os.path.getsize(full_p) > 0:
                            with open(full_p, "rb") as doc:
                                bot.send_document(chat_id, doc)
                            sent_count += 1
                bot.send_message(
                    chat_id,
                    f"┌ ── ✓ <b>ᴇxᴛʀᴀᴄᴛɪᴏɴ ᴄᴏᴍᴘʟᴇᴛᴇ</b>\n└ ◈ ᴇxᴛʀᴀᴄᴛᴇᴅ <code>{sent_count}</code> ꜰɪʟᴇꜱ.",
                    reply_markup=main_menu_keyboard(user_id),
                    parse_mode="HTML"
                )
            except Exception as e:
                bot.send_message(chat_id, f"┌ ── ✕ <b>ᴇʀʀᴏʀ</b>\n└ {e}", parse_mode="HTML")
            finally:
                if fpath and os.path.exists(fpath): os.remove(fpath)
                try: bot.delete_message(chat_id, wait_msg.message_id)
                except: pass
            user_states.pop(user_id, None)
        else:
            bot.send_message(chat_id, "┌ ── ✕ <b>ɪɴᴠᴀʟɪᴅ ꜰɪʟᴇ</b>\n└ ᴘʟᴇᴀꜱᴇ ᴜᴘʟᴏᴀᴅ ᴀ <code>.zip</code> ꜰɪʟᴇ.", parse_mode="HTML")

    # 3. IMAGE CONVERSION MODE
    elif mode == "image_convert":
        if message.photo or message.document:
            target_fmt = state_obj.get("target")
            wait_msg = bot.send_message(chat_id, "┌ ── ◈ <b>ᴄᴏɴᴠᴇʀᴛɪɴɢ ɪᴍᴀɢᴇ</b>\n└ ᴘʀᴏᴄᴇꜱꜱɪɴɢ...")
            block_loader(chat_id, wait_msg.message_id, f"ᴄᴏɴᴠᴇʀᴛɪɴɢ ᴛᴏ {target_fmt.upper()}")
            fpath, _ = download_telegram_file(message)
            out_path = None
            try:
                out_path = convert_image_file(fpath, target_fmt, user_id)
                if out_path and os.path.exists(out_path):
                    with open(out_path, "rb") as doc:
                        bot.send_document(
                            chat_id,
                            doc,
                            caption=(
                                f"┌ ── ✓ <b>ᴄᴏɴᴠᴇʀꜱɪᴏɴ ᴄᴏᴍᴘʟᴇᴛᴇ</b>\n"
                                f"├ ◈ ꜰᴏʀᴍᴀᴛ: <code>{target_fmt.upper()}</code>\n"
                                f"└ ◈ ᴅᴇᴠ: @{DEV_USERNAME}"
                            ),
                            reply_markup=image_studio_keyboard(),
                            parse_mode="HTML"
                        )
                else:
                    bot.send_message(chat_id, "┌ ── ✕ <b>ᴄᴏɴᴠᴇʀꜱɪᴏɴ ꜰᴀɪʟᴇᴅ</b>\n└ ᴜɴꜱᴜᴘᴘᴏʀᴛᴇᴅ ɪᴍᴀɢᴇ.", parse_mode="HTML")
            except Exception as e:
                bot.send_message(chat_id, f"┌ ── ✕ <b>ᴇʀʀᴏʀ</b>\n└ {e}", parse_mode="HTML")
            finally:
                if fpath and os.path.exists(fpath): os.remove(fpath)
                if out_path and os.path.exists(out_path): os.remove(out_path)
                try: bot.delete_message(chat_id, wait_msg.message_id)
                except: pass
            user_states.pop(user_id, None)
        else:
            bot.send_message(chat_id, "┌ ── ✕ <b>ɪɴᴠᴀʟɪᴅ ɪɴᴘᴜᴛ</b>\n└ ᴘʟᴇᴀꜱᴇ ꜱᴇɴᴅ ᴀ ᴘʜᴏᴛᴏ ᴏʀ ɪᴍᴀɢᴇ ꜰɪʟᴇ.", parse_mode="HTML")

    # 4. MEDIA CONVERSION MODE
    elif mode == "media_convert":
        if message.video or message.document or message.animation:
            target_fmt = state_obj.get("target")
            wait_msg = bot.send_message(chat_id, "┌ ── ❖ <b>ᴘʀᴏᴄᴇꜱꜱɪɴɢ ᴍᴇᴅɪᴀ</b>\n└ ʀᴇɴᴅᴇʀɪɴɢ...")
            block_loader(chat_id, wait_msg.message_id, f"ᴇxᴛʀᴀᴄᴛɪɴɢ {target_fmt.upper()}")
            fpath, _ = download_telegram_file(message)
            out_path = None
            try:
                out_path = convert_media_file(fpath, target_fmt, user_id)
                if out_path and os.path.exists(out_path):
                    with open(out_path, "rb") as doc:
                        bot.send_document(
                            chat_id,
                            doc,
                            caption=(
                                f"┌ ── ✓ <b>ᴍᴇᴅɪᴀ ᴇxᴛʀᴀᴄᴛᴇᴅ</b>\n"
                                f"├ ◈ ᴏᴜᴛᴘᴜᴛ: <code>{target_fmt.upper()}</code>\n"
                                f"└ ◈ ᴅᴇᴠ: @{DEV_USERNAME}"
                            ),
                            reply_markup=media_studio_keyboard(),
                            parse_mode="HTML"
                        )
                else:
                    bot.send_message(chat_id, "┌ ── ✕ <b>ᴇʀʀᴏʀ</b>\n└ ᴍᴇᴅɪᴀ ᴘʀᴏᴄᴇꜱꜱɪɴɢ ꜰᴀɪʟᴇᴅ.", parse_mode="HTML")
            except Exception as e:
                bot.send_message(chat_id, f"┌ ── ✕ <b>ᴇʀʀᴏʀ</b>\n└ {e}", parse_mode="HTML")
            finally:
                if fpath and os.path.exists(fpath): os.remove(fpath)
                if out_path and os.path.exists(out_path): os.remove(out_path)
                try: bot.delete_message(chat_id, wait_msg.message_id)
                except: pass
            user_states.pop(user_id, None)
        else:
            bot.send_message(chat_id, "┌ ── ✕ <b>ɪɴᴠᴀʟɪᴅ ɪɴᴘᴜᴛ</b>\n└ ᴘʟᴇᴀꜱᴇ ꜱᴇɴᴅ ᴀ ᴠɪᴅᴇᴏ ꜰɪʟᴇ.", parse_mode="HTML")

    # 5. DOCUMENT GENERATOR MODE
    elif mode == "doc_create":
        if message.text:
            ext = state_obj.get("ext", "txt")
            out_path = os.path.join(TEMP_DIR, f"Generated_{int(time.time())}.{ext}")
            try:
                with open(out_path, "w", encoding="utf-8") as f:
                    f.write(message.text)
                with open(out_path, "rb") as doc:
                    bot.send_document(
                        chat_id,
                        doc,
                        caption=f"┌ ── ✓ <b>ꜰɪʟᴇ ɢᴇɴᴇʀᴀᴛᴇᴅ</b>\n├ ◈ ᴛʏᴘᴇ: <code>.{ext.upper()}</code>\n└ ◈ ᴅᴇᴠ: @{DEV_USERNAME}",
                        reply_markup=doc_studio_keyboard(),
                        parse_mode="HTML"
                    )
            finally:
                if os.path.exists(out_path): os.remove(out_path)
            user_states.pop(user_id, None)
        else:
            bot.send_message(chat_id, "┌ ── ✕ <b>ɪɴᴠᴀʟɪᴅ ɪɴᴘᴜᴛ</b>\n└ ᴘʟᴇᴀꜱᴇ ꜱᴇɴᴅ ᴛᴇxᴛ ᴄᴏɴᴛᴇɴᴛ.", parse_mode="HTML")

    # 6. ADMIN INPUT HANDLERS
    elif mode == "adm_banner_input" and is_admin(user_id):
        if message.photo:
            set_setting("welcome_banner", message.photo[-1].file_id)
            set_setting("welcome_banner_type", "photo")
            bot.send_message(chat_id, "┌ ── ✓ <b>ʙᴀɴɴᴇʀ ᴜᴘᴅᴀᴛᴇᴅ</b>\n└ ᴘʜᴏᴛᴏ ʙᴀɴɴᴇʀ ꜱᴀᴠᴇᴅ.", parse_mode="HTML")
        elif message.video:
            set_setting("welcome_banner", message.video.file_id)
            set_setting("welcome_banner_type", "video")
            bot.send_message(chat_id, "┌ ── ✓ <b>ʙᴀɴɴᴇʀ ᴜᴘᴅᴀᴛᴇᴅ</b>\n└ ᴠɪᴅᴇᴏ ʙᴀɴɴᴇʀ ꜱᴀᴠᴇᴅ.", parse_mode="HTML")
        elif message.animation:
            set_setting("welcome_banner", message.animation.file_id)
            set_setting("welcome_banner_type", "animation")
            bot.send_message(chat_id, "┌ ── ✓ <b>ʙᴀɴɴᴇʀ ᴜᴘᴅᴀᴛᴇᴅ</b>\n└ ɢɪꜰ ʙᴀɴɴᴇʀ ꜱᴀᴠᴇᴅ.", parse_mode="HTML")
        user_states.pop(user_id, None)

    elif mode == "adm_welcome_input" and is_admin(user_id):
        if message.text:
            set_setting("welcome_text", message.text)
            bot.send_message(chat_id, "┌ ── ✓ <b>ᴡᴇʟᴄᴏᴍᴇ ᴜᴘᴅᴀᴛᴇᴅ</b>\n└ ɴᴇᴡ ᴡᴇʟᴄᴏᴍᴇ ᴛᴇxᴛ ꜱᴀᴠᴇᴅ.", parse_mode="HTML")
        user_states.pop(user_id, None)

    elif mode == "adm_add_admin_input" and is_admin(user_id):
        try:
            aid = int(message.text.strip())
            db_query("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (aid,), commit=True)
            bot.send_message(chat_id, f"┌ ── ✓ <b>ᴀᴅᴍɪɴ ᴀᴅᴅᴇᴅ</b>\n└ ᴜꜱᴇʀ <code>{aid}</code> ᴘʀᴏᴍᴏᴛᴇᴅ.", parse_mode="HTML")
        except Exception:
            bot.send_message(chat_id, "┌ ── ✕ <b>ᴇʀʀᴏʀ</b>\n└ ɪɴᴠᴀʟɪᴅ ɴᴜᴍᴇʀɪᴄ ɪᴅ.", parse_mode="HTML")
        user_states.pop(user_id, None)

    elif mode == "adm_ban_input" and is_admin(user_id):
        try:
            target = int(message.text.strip())
            db_query("UPDATE users SET is_banned = 1 WHERE user_id = ?", (target,), commit=True)
            bot.send_message(chat_id, f"┌ ── ✓ <b>ᴜꜱᴇʀ ʙᴀɴɴᴇᴅ</b>\n└ ɪᴅ <code>{target}</code> ʙʟᴏᴄᴋᴇᴅ.", parse_mode="HTML")
        except Exception:
            bot.send_message(chat_id, "┌ ── ✕ <b>ᴇʀʀᴏʀ</b>\n└ ɪɴᴠᴀʟɪᴅ ɴᴜᴍᴇʀɪᴄ ɪᴅ.", parse_mode="HTML")
        user_states.pop(user_id, None)

    elif mode == "adm_unban_input" and is_admin(user_id):
        try:
            target = int(message.text.strip())
            db_query("UPDATE users SET is_banned = 0 WHERE user_id = ?", (target,), commit=True)
            bot.send_message(chat_id, f"┌ ── ✓ <b>ᴜꜱᴇʀ ᴜɴʙᴀɴɴᴇᴅ</b>\n└ ɪᴅ <code>{target}</code> ʀᴇꜱᴛᴏʀᴇᴅ.", parse_mode="HTML")
        except Exception:
            bot.send_message(chat_id, "┌ ── ✕ <b>ᴇʀʀᴏʀ</b>\n└ ɪɴᴠᴀʟɪᴅ ɴᴜᴍᴇʀɪᴄ ɪᴅ.", parse_mode="HTML")
        user_states.pop(user_id, None)

    elif mode == "adm_broadcast_input" and is_admin(user_id):
        users = db_query("SELECT user_id FROM users", fetchall=True)
        success = 0
        for u in users:
            try:
                bot.copy_message(u[0], chat_id, message.message_id)
                success += 1
            except Exception:
                pass
        bot.send_message(chat_id, f"┌ ── ✓ <b>ʙʀᴏᴀᴅᴄᴀꜱᴛ ᴄᴏᴍᴘʟᴇᴛᴇ</b>\n└ ᴅᴇʟɪᴠᴇʀᴇᴅ ᴛᴏ <code>{success}</code> ᴜꜱᴇʀꜱ.", parse_mode="HTML")
        user_states.pop(user_id, None)

    elif mode == "waiting_db_file" and is_admin(user_id):
        if message.document and message.document.file_name.endswith('.db'):
            try:
                file_info = bot.get_file(message.document.file_id)
                downloaded_file = bot.download_file(file_info.file_path)
                with open(DB_PATH, 'wb') as new_db:
                    new_db.write(downloaded_file)
                bot.send_message(chat_id, "┌ ── ✓ <b>ᴅᴀᴛᴀʙᴀꜱᴇ ʀᴇꜱᴛᴏʀᴇᴅ</b>\n└ ᴀʟʟ ꜱᴇᴛᴛɪɴɢꜱ & ᴜꜱᴇʀꜱ ʀᴇᴄᴏᴠᴇʀᴇᴅ.", parse_mode="HTML")
            except Exception as e:
                bot.send_message(chat_id, f"┌ ── ✕ <b>ʀᴇꜱᴛᴏʀᴇ ᴇʀʀᴏʀ</b>\n└ {e}", parse_mode="HTML")
        else:
            bot.send_message(chat_id, "┌ ── ✕ <b>ɪɴᴠᴀʟɪᴅ ꜰɪʟᴇ</b>\n└ ᴜᴘʟᴏᴀᴅ ᴀ ᴠᴀʟɪᴅ <code>.db</code> ꜰɪʟᴇ.", parse_mode="HTML")
        user_states.pop(user_id, None)

# ═══════════════════════════════════════
# 🌐 FLASK WEB SERVICE & WEBHOOK
# ═══════════════════════════════════════
@app.route("/", methods=["GET", "POST"])
def webhook():
    if request.method == "POST":
        json_str = request.get_data().decode('utf-8')
        update = telebot.types.Update.de_json(json_str)
        bot.process_new_updates([update])
        return "OK", 200
    return "Universal File & Media Engine: ONLINE", 200

def setup_bot_connection():
    if RENDER_URL:
        target_url = RENDER_URL if RENDER_URL.endswith("/") else RENDER_URL + "/"
        bot.remove_webhook()
        time.sleep(1)
        bot.set_webhook(url=target_url)
        logger.info(f"Webhook active at: {target_url}")
    else:
        bot.remove_webhook()
        threading.Thread(target=bot.infinity_polling, kwargs={"skip_pending": True}, daemon=True).start()

if __name__ == "__main__":
    init_db()
    setup_bot_connection()
    threading.Thread(target=auto_backup_task, daemon=True).start()
    app.run(host="0.0.0.0", port=PORT)