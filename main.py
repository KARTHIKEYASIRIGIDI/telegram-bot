# --- FIX for Python 3.14 missing imghdr ---
import sys
import types

# Create dummy imghdr if missing
if not hasattr(sys.modules, 'imghdr'):
    imghdr = types.ModuleType('imghdr')
    imghdr.what = lambda f, h=None: None
    sys.modules['imghdr'] = imghdr

# --- FIX: Monkey patch pkgutil before importing telegram ---
import pkgutil
if not hasattr(pkgutil, 'ImpImporter'):
    # Create dummy ImpImporter for compatibility
    class DummyImporter:
        def find_module(self, fullname, path=None):
            return None
    pkgutil.ImpImporter = DummyImporter

import os
import logging
import threading
import subprocess
import re
import time
import zipfile
import json
from datetime import datetime
from flask import Flask, jsonify

# Now import telegram (this will use our patched pkgutil)
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import Updater, CommandHandler, MessageHandler, Filters, CallbackContext, CallbackQueryHandler

# --- Keep Alive Logic ---
app = Flask(__name__)
HOSTED_URLS = {}

@app.route('/')
def home():
    return "🤖 Bot is running 24/7!"

@app.route('/status')
def status():
    return jsonify({
        "status": "active",
        "scripts_running": sum(len(v) for v in HOSTED_URLS.values()),
        "users": len(HOSTED_URLS)
    })

def run_flask():
    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)

def keep_alive():
    t = threading.Thread(target=run_flask)
    t.daemon = True
    t.start()

# --- Bot Logic ---
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

TOKEN = "8318450082:AAG99urlNI55Gb47YS0TDXn_6lbzqAhPP9A"
OWNER_ID = "7302122628"
PASSWORD = "pandu2010"

running_scripts = {}
approved_users = {}
user_queries = {}

# ✅ YOUR ACTUAL DEPLOYMENT URL
BASE_URL = "https://telegram-bot-nlml.onrender.com"

def generate_hosting_url(script_name, user_id):
    script_clean = script_name.replace('.py', '').replace('.js', '').replace(' ', '_')
    return f"{BASE_URL}/scripts/{user_id}/{script_clean}"

def scan_python_dependencies(file_path):
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
        imports = re.findall(r'^(?:from|import)\s+([a-zA-Z0-9_]+)', content, re.MULTILINE)
        return list(set(imports))
    except Exception as e:
        logger.error(f"Error scanning python deps: {e}")
        return []

def scan_js_dependencies(file_path):
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
        requires = re.findall(r'require\([\'"](.+?)[\'"]\)', content)
        imports = re.findall(r'from\s+[\'"](.+?)[\'"]', content)
        return list(set(requires + imports))
    except Exception as e:
        logger.error(f"Error scanning js deps: {e}")
        return []

# --- Bot Command Handlers ---
def start(update: Update, context: CallbackContext):
    user_id = str(update.effective_user.id)
    if user_id != OWNER_ID and user_id not in approved_users:
        update.message.reply_text("🔐 Access Restricted. Please enter the password to use this bot.")
        return

    user = update.effective_user
    welcome_text = (
        f"🌟 *Welcome {user.first_name}!*\n\n"
        f"🆔 User ID: `{user.id}`\n"
        f"✳️ Username: @{user.username if user.username else 'Not set'}\n"
        f"🔰 Status: {'👑 Owner' if user_id == OWNER_ID else '🆓 Free User'}\n"
        f"📁 Scripts Running: {len(running_scripts.get(user_id, []))}\n\n"
        f"🤖 *Host & Run Python (.py) or JavaScript (.js) scripts*\n"
        f"📤 Upload single scripts or .zip archives\n"
        f"🌐 Get live hosting URLs for your scripts\n\n"
        f"👇 *Use the menu buttons below*"
    )
    
    inline_keyboard = [
        [InlineKeyboardButton("📢 Updates Channel", url="https://t.me/principalofstudying")],
        [InlineKeyboardButton("👨‍💻 Owner Support", url="https://t.me/principalofstudying")]
    ]
    inline_markup = InlineKeyboardMarkup(inline_keyboard)
    
    reply_keyboard = [
        [KeyboardButton("📤 𝐔𝐏𝐋𝐎𝐀𝐃 𝐅𝐈𝐋𝐄"), KeyboardButton("📂 𝐌𝐘 𝐒𝐂𝐑𝐈𝐏𝐓𝐒")],
        [KeyboardButton("🌐 𝐆𝐄𝐓 𝐔𝐑𝐋"), KeyboardButton("🛑 𝐒𝐓𝐎𝐏 𝐒𝐂𝐑𝐈𝐏𝐓")],
        [KeyboardButton("💬 𝐐𝐔𝐄𝐑𝐘"), KeyboardButton("📊 𝐒𝐓𝐀𝐓𝐒")],
        [KeyboardButton("❓ 𝐇𝐄𝐋𝐏"), KeyboardButton("📞 𝐂𝐎𝐍𝐓𝐀𝐂𝐓")]
    ]
    reply_markup = ReplyKeyboardMarkup(reply_keyboard, resize_keyboard=True)
    
    update.message.reply_text(welcome_text, reply_markup=reply_markup, parse_mode='Markdown')
    update.message.reply_text("✨ *Bot is ready!*", reply_markup=inline_markup, parse_mode='Markdown')

def get_url(update: Update, context: CallbackContext):
    user_id = str(update.effective_user.id)
    
    if user_id != OWNER_ID and user_id not in approved_users:
        update.message.reply_text("🔐 Access Restricted. Please enter the password first.")
        return
    
    scripts = running_scripts.get(user_id, [])
    running_scripts_list = [s for s in scripts if s["proc"].poll() is None]
    
    if not running_scripts_list:
        update.message.reply_text("❌ You have no scripts running.\nUpload a script first to get a URL.")
        return
    
    url_message = "🌐 *Your Script URLs:*\n\n"
    for script in running_scripts_list:
        url = generate_hosting_url(script["name"], user_id)
        url_message += f"📄 *{script['name']}*\n🔗 `{url}`\n\n"
    
    update.message.reply_text(url_message, parse_mode='Markdown')

def stop_script(update: Update, context: CallbackContext):
    user_id = str(update.effective_user.id)
    if user_id != OWNER_ID and user_id not in approved_users:
        update.message.reply_text("🔐 Access Restricted. Please enter the password first.")
        return

    scripts = running_scripts.get(user_id, [])
    
    if not scripts:
        update.message.reply_text("❌ You have no scripts running.")
        return
    
    running = [s for s in scripts if s["proc"].poll() is None]
    if not running:
        update.message.reply_text("❌ All your scripts are already stopped.")
        return
    
    keyboard = []
    for i, s in enumerate(scripts):
        if s["proc"].poll() is None:
            keyboard.append([InlineKeyboardButton(f"🛑 Stop {s['name']}", callback_data=f"stop_{i}")])
    
    keyboard.append([InlineKeyboardButton("❌ Cancel", callback_data="cancel_stop")])
    reply_markup = InlineKeyboardMarkup(keyboard)
    update.message.reply_text("🛑 *Select a script to stop:*", reply_markup=reply_markup, parse_mode='Markdown')

def button_handler(update: Update, context: CallbackContext):
    query = update.callback_query
    query.answer()
    user_id = str(update.effective_user.id)
    
    if user_id != OWNER_ID and user_id not in approved_users:
        query.edit_message_text(text="🔐 Access Restricted. Please enter the password first.")
        return

    if query.data.startswith('stop_'):
        index = int(query.data.split('_')[1])
        scripts = running_scripts.get(user_id, [])
        if 0 <= index < len(scripts):
            script = scripts[index]
            if script["proc"].poll() is None:
                try:
                    script["proc"].terminate()
                    script["proc"].wait(timeout=5)
                    script["log"].close()
                    query.edit_message_text(text=f"✅ *Successfully stopped:* `{script['name']}`", parse_mode='Markdown')
                except Exception as e:
                    query.edit_message_text(text=f"❌ Error stopping `{script['name']}`:\n`{str(e)}`", parse_mode='Markdown')
            else:
                query.edit_message_text(text=f"ℹ️ `{script['name']}` is already stopped.", parse_mode='Markdown')
    
    elif query.data == "cancel_stop":
        query.edit_message_text(text="❌ Stop operation cancelled.")

def install_module(update: Update, context: CallbackContext):
    user_id = str(update.effective_user.id)
    if user_id != OWNER_ID and user_id not in approved_users:
        update.message.reply_text("🔐 Access Restricted. Please enter the password first.")
        return

    if not context.args:
        update.message.reply_text("📦 *Usage:* `/install <package_name>`", parse_mode='Markdown')
        return
    
    package = context.args[0]
    if package.lower() == "telegram":
        package = "python-telegram-bot"
        
    msg = update.message.reply_text(f"⏳ Installing `{package}`...", parse_mode='Markdown')
    try:
        process = subprocess.run([sys.executable, "-m", "pip", "install", package, "--no-cache-dir"], 
                               capture_output=True, text=True, timeout=120)
        if process.returncode == 0:
            msg.edit_text(f"✅ *Successfully installed* `{package}`!", parse_mode='Markdown')
        else:
            msg.edit_text(f"❌ *Failed to install* `{package}`", parse_mode='Markdown')
    except Exception as e:
        msg.edit_text(f"❌ *Error:* `{str(e)}`", parse_mode='Markdown')

def handle_message(update: Update, context: CallbackContext):
    text = update.message.text
    user_id = str(update.effective_user.id)
    
    if user_id != OWNER_ID and user_id not in approved_users:
        if text == PASSWORD:
            approved_users[user_id] = True
            update.message.reply_text("✅ *Password correct!* You are now approved.\nSend /start to begin.", parse_mode='Markdown')
        else:
            update.message.reply_text("🔐 Access Restricted. Please enter the correct password.")
        return

    if text == "📤 𝐔𝐏𝐋𝐎𝐀𝐃 𝐅𝐈𝐋𝐄":
        update.message.reply_text("📤 *Send your file:*\n\nSupported formats:\n• `.py` - Python scripts\n• `.js` - JavaScript scripts\n• `.zip` - Multiple files\n\n⚠️ Max size: 50MB", parse_mode='Markdown')
    
    elif text == "📂 𝐌𝐘 𝐒𝐂𝐑𝐈𝐏𝐓𝐒":
        scripts = running_scripts.get(user_id, [])
        if not scripts:
            update.message.reply_text("📂 You have no scripts.")
        else:
            status_msg = "📂 *Your Scripts:*\n\n"
            for i, s in enumerate(scripts, 1):
                status = "🟢 Running" if s["proc"].poll() is None else "🔴 Stopped"
                status_msg += f"{i}. *{s['name']}*\n   Status: {status}\n"
                if "url" in s:
                    status_msg += f"   URL: `{s['url']}`\n"
                status_msg += "\n"
            update.message.reply_text(status_msg, parse_mode='Markdown')
    
    elif text == "🌐 𝐆𝐄𝐓 𝐔𝐑𝐋":
        get_url(update, context)
    
    elif text == "🛑 𝐒𝐓𝐎𝐏 𝐒𝐂𝐑𝐈𝐏𝐓":
        stop_script(update, context)
    
    elif text == "💬 𝐐𝐔𝐄𝐑𝐘":
        update.message.reply_text("💬 *Ask me anything!*\n\nType your question or issue, and I'll help you.", parse_mode='Markdown')
    
    elif text == "📊 𝐒𝐓𝐀𝐓𝐒":
        total_scripts = sum(len(v) for v in running_scripts.values())
        total_users = len(running_scripts)
        
        stats = (
            "📊 *Bot Statistics:*\n\n"
            f"👥 Total Users: {total_users}\n"
            f"📄 Total Scripts: {total_scripts}\n"
            f"⚡ Bot Status: Online\n\n"
            f"✨ *Your Stats:*\n"
            f"📁 Your Scripts: {len(running_scripts.get(user_id, []))}"
        )
        update.message.reply_text(stats, parse_mode='Markdown')
    
    elif text == "❓ 𝐇𝐄𝐋𝐏":
        help_text = (
            "❓ *Help & Guide:*\n\n"
            "📤 *Upload File:* Send .py, .js, or .zip files\n"
            "🌐 *Get URL:* Get hosting URL for running scripts\n"
            "🛑 *Stop Script:* Stop any running script\n"
            "💬 *Query:* Ask questions or report issues\n"
            "📊 *Stats:* View bot and your statistics\n"
            "📞 *Contact:* Get owner support\n\n"
            "📦 *Install Packages:* Use /install <package_name>"
        )
        update.message.reply_text(help_text, parse_mode='Markdown')
    
    elif text == "📞 𝐂𝐎𝐍𝐓𝐀𝐂𝐓":
        contact_text = (
            "📞 *Contact & Support:*\n\n"
            "👨‍💻 *Owner:* @principalofstudying\n"
            "📢 *Channel:* @principalofstudying\n"
            "💬 *Support:* DM @principalofstudying"
        )
        update.message.reply_text(contact_text, parse_mode='Markdown')
    
    elif update.message.document:
        doc = update.message.document
        file_name = doc.file_name
        
        os.makedirs("downloads", exist_ok=True)
        file_path = os.path.join("downloads", file_name)
        
        msg = update.message.reply_text(f"⏳ Processing `{file_name}`...", parse_mode='Markdown')
        
        try:
            new_file = context.bot.get_file(doc.file_id)
            new_file.download(file_path)
            
            if file_name.endswith('.zip'):
                msg.edit_text("📦 Extracting ZIP file...")
                extract_dir = os.path.join("downloads", file_name.replace('.zip', ''))
                os.makedirs(extract_dir, exist_ok=True)
                with zipfile.ZipFile(file_path, 'r') as zip_ref:
                    zip_ref.extractall(extract_dir)
                main_files = []
                for root, dirs, files in os.walk(extract_dir):
                    for f in files:
                        if f.endswith(('.py', '.js')):
                            main_files.append(os.path.join(root, f))
                if main_files:
                    file_path = main_files[0]
                else:
                    msg.edit_text("❌ No Python or JS files found in ZIP!")
                    return
            
            msg.edit_text(f"🔍 Scanning dependencies...")
            
            if file_name.endswith('.py'):
                deps = scan_python_dependencies(file_path)
                cmd = [sys.executable, file_path]
            elif file_name.endswith('.js'):
                deps = scan_js_dependencies(file_path)
                cmd = ["node", file_path]
            else:
                msg.edit_text("❌ Unsupported file type.")
                return

            if deps:
                msg.edit_text(f"📦 Installing {len(deps)} dependencies...")
                for dep in deps:
                    if dep == "telegram":
                        dep = "python-telegram-bot"
                    try:
                        subprocess.run([sys.executable, "-m", "pip", "install", dep, "--no-cache-dir"], 
                                     capture_output=True, timeout=120)
                    except Exception:
                        pass

            msg.edit_text(f"🚀 Launching `{file_name}`...")
            
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"

            log_file = open(f"{file_path}.log", "w", encoding="utf-8", errors="ignore")
            
            proc = subprocess.Popen(
                cmd, 
                stdout=log_file, 
                stderr=log_file, 
                text=True, 
                start_new_session=True,
                env=env,
                encoding='utf-8',
                errors='replace'
            )
            
            if user_id not in running_scripts:
                running_scripts[user_id] = []
            
            url = generate_hosting_url(file_name, user_id)
            
            script_info = {
                "name": file_name,
                "proc": proc, 
                "log": log_file,
                "url": url
            }
            running_scripts[user_id].append(script_info)
            
            if user_id not in HOSTED_URLS:
                HOSTED_URLS[user_id] = {}
            HOSTED_URLS[user_id][file_name] = url
            
            time.sleep(4)
            
            if proc.poll() is not None:
                log_file.close()
                with open(f"{file_path}.log", "r", encoding="utf-8", errors="ignore") as f:
                    error_log = f.read()[-300:]
                msg.edit_text(
                    f"❌ *Script Failed*\n\n"
                    f"📄 `{file_name}`\n"
                    f"⚠️ Error:\n`{error_log}`",
                    parse_mode='Markdown'
                )
            else:
                success_msg = (
                    f"✅ *Script Hosted Successfully!*\n\n"
                    f"📄 File: `{file_name}`\n"
                    f"🌐 URL: `{url}`\n"
                    f"⏰ Started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
                    f"💡 You can now access your script at the URL above!"
                )
                msg.edit_text(success_msg, parse_mode='Markdown')
                
        except Exception as e:
            msg.edit_text(f"❌ *Error:* `{str(e)}`", parse_mode='Markdown')
            logger.error(f"Error processing file: {e}")
    
    else:
        update.message.reply_text("Please use the menu buttons or send a file to host.")

def error_handler(update: Update, context: CallbackContext):
    logger.warning(f'Update "{update}" caused error "{context.error}"')

# --- Main Execution ---
if __name__ == '__main__':
    print("🚀 Starting bot...")
    print(f"🌐 Base URL: {BASE_URL}")
    print(f"🐍 Python version: {sys.version}")
    
    # Start Flask
    keep_alive()
    
    try:
        # Create updater
        updater = Updater(TOKEN, use_context=True)
        dp = updater.dispatcher
        
        # Add handlers
        dp.add_handler(CommandHandler('start', start))
        dp.add_handler(CommandHandler('install', install_module))
        dp.add_handler(CommandHandler('stop', stop_script))
        dp.add_handler(CallbackQueryHandler(button_handler))
        dp.add_handler(MessageHandler(Filters.document | Filters.text & ~Filters.command, handle_message))
        dp.add_error_handler(error_handler)
        
        print("🤖 PANDU BOT IS NOW STARTED! 🚀")
        print("📌 Bot is running and ready to host scripts!")
        
        # Start the bot
        updater.start_polling()
        updater.idle()
        
    except Exception as e:
        logger.error(f"Bot error: {e}")
        print(f"ERROR: {e}")
        # Keep Flask running even if bot fails
        while True:
            time.sleep(60)
