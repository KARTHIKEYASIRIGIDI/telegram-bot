import os
import logging
import threading
import subprocess
import re
import sys
import asyncio
import signal
import json
import time
import shutil
import zipfile
from datetime import datetime
from flask import Flask, jsonify
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes, CallbackQueryHandler

# --- Keep Alive Logic ---
app = Flask(__name__)
HOSTED_URLS = {}  # Store hosted URLs {user_id: {script_name: url}}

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

# Store running processes: {user_id: [process_info, ...]}
running_scripts = {}
# Store approved users: {user_id: True}
approved_users = {}
# Store user queries: {user_id: [query, ...]}
user_queries = {}

def generate_hosting_url(script_name, user_id, port=None):
    """Generate a live hosting URL for the script"""
    if port is None:
        port = 5000 + len(running_scripts.get(user_id, []))
    
    # IMPORTANT: Change this to your Render URL after deployment
    base_url = "https://your-bot-name.onrender.com"  # ← CHANGE THIS!
    return f"{base_url}/scripts/{user_id}/{script_name.replace('.py', '').replace('.js', '')}"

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

# --- FIXED: Custom function to run bot with event loop ---
def run_bot():
    """Run the bot with proper event loop handling"""
    try:
        # Create new event loop
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
        # Build application
        application = ApplicationBuilder().token(TOKEN)\
            .connect_timeout(60)\
            .read_timeout(60)\
            .write_timeout(60)\
            .build()
            
        # Add handlers
        application.add_handler(CommandHandler('start', start))
        application.add_handler(CommandHandler('install', install_module))
        application.add_handler(CommandHandler('stop', stop_script))
        application.add_handler(CallbackQueryHandler(button_handler))
        application.add_handler(MessageHandler(filters.Document.ALL | filters.TEXT & (~filters.COMMAND), handle_message))
        application.add_error_handler(error_handler)
        
        print("🤖 PANDU BOT IS NOW STARTED! 🚀")
        print("📌 Bot is running and ready to host scripts!")
        
        # Run with the event loop
        loop.run_until_complete(application.initialize())
        loop.run_until_complete(application.start())
        loop.run_until_complete(application.updater.start_polling())
        
        # Keep running
        loop.run_forever()
        
    except Exception as e:
        logger.error(f"Bot error: {e}")
        raise

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    if user_id != OWNER_ID and user_id not in approved_users:
        await update.message.reply_text("🔐 Access Restricted. Please enter the password to use this bot.")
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
    
    await update.message.reply_text(welcome_text, reply_markup=reply_markup, parse_mode='Markdown')
    await update.message.reply_text("✨ *Bot is ready!*", reply_markup=inline_markup, parse_mode='Markdown')

async def handle_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle user queries and provide intelligent responses"""
    user_id = str(update.effective_user.id)
    text = update.message.text
    
    if user_id != OWNER_ID and user_id not in approved_users:
        await update.message.reply_text("🔐 Access Restricted. Please enter the password first.")
        return
    
    # Store the query
    if user_id not in user_queries:
        user_queries[user_id] = []
    user_queries[user_id].append({"query": text, "time": datetime.now().strftime("%Y-%m-%d %H:%M")})
    
    # Intelligent responses based on keywords
    text_lower = text.lower()
    
    if "hello" in text_lower or "hi" in text_lower:
        response = "👋 Hello! How can I help you today?"
    elif "help" in text_lower or "problem" in text_lower:
        response = "🆘 Need help?\n\n1. Upload your .py or .js file\n2. Wait for it to host\n3. Get the URL\n4. Use it!\n\nContact @principalofstudying for more help."
    elif "url" in text_lower or "link" in text_lower:
        response = "🌐 To get your script URL:\n1. Upload your script\n2. Click '𝐆𝐄𝐓 𝐔𝐑𝐋'\n3. Select your script\n4. Copy the URL!"
    elif "stop" in text_lower or "kill" in text_lower:
        response = "🛑 To stop a script:\n1. Click '𝐒𝐓𝐎𝐏 𝐒𝐂𝐑𝐈𝐏𝐓'\n2. Select the script to stop"
    elif "error" in text_lower or "not working" in text_lower:
        response = "❌ If your script isn't working:\n1. Check the error log\n2. Make sure dependencies are installed\n3. Try stopping and restarting\n4. Contact support if issue persists"
    else:
        response = f"💬 I received your query. I'll get back to you shortly!\nContact @principalofstudying for immediate support."
    
    await update.message.reply_text(response, parse_mode='Markdown')

async def get_url(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Generate and display hosting URL for scripts"""
    user_id = str(update.effective_user.id)
    
    if user_id != OWNER_ID and user_id not in approved_users:
        await update.message.reply_text("🔐 Access Restricted. Please enter the password first.")
        return
    
    scripts = running_scripts.get(user_id, [])
    running_scripts_list = [s for s in scripts if s["proc"].poll() is None]
    
    if not running_scripts_list:
        await update.message.reply_text("❌ You have no scripts running.\nUpload a script first to get a URL.")
        return
    
    # Generate URLs for all running scripts
    url_message = "🌐 *Your Script URLs:*\n\n"
    for i, script in enumerate(running_scripts_list):
        port = 5000 + i + 1
        url = generate_hosting_url(script["name"], user_id, port)
        url_message += f"📄 *{script['name']}*\n🔗 `{url}`\n\n"
    
    url_message += "\n⚠️ *Note:* The URL may take 1-2 minutes to become active."
    
    await update.message.reply_text(url_message, parse_mode='Markdown')

async def stop_script(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    if user_id != OWNER_ID and user_id not in approved_users:
        await update.message.reply_text("🔐 Access Restricted. Please enter the password first.")
        return

    scripts = running_scripts.get(user_id, [])
    
    if not scripts:
        await update.message.reply_text("❌ You have no scripts running.")
        return
    
    running = [s for s in scripts if s["proc"].poll() is None]
    if not running:
        await update.message.reply_text("❌ All your scripts are already stopped.")
        return
    
    keyboard = []
    for i, s in enumerate(scripts):
        if s["proc"].poll() is None:
            keyboard.append([InlineKeyboardButton(f"🛑 Stop {s['name']}", callback_data=f"stop_{i}")])
    
    keyboard.append([InlineKeyboardButton("❌ Cancel", callback_data="cancel_stop")])
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text("🛑 *Select a script to stop:*", reply_markup=reply_markup, parse_mode='Markdown')

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = str(update.effective_user.id)
    
    if user_id != OWNER_ID and user_id not in approved_users:
        await query.edit_message_text(text="🔐 Access Restricted. Please enter the password first.")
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
                    
                    if "url" in script:
                        if user_id in HOSTED_URLS and script["name"] in HOSTED_URLS[user_id]:
                            del HOSTED_URLS[user_id][script["name"]]
                    
                    await query.edit_message_text(text=f"✅ *Successfully stopped:* `{script['name']}`", parse_mode='Markdown')
                except Exception as e:
                    await query.edit_message_text(text=f"❌ Error stopping `{script['name']}`:\n`{str(e)}`", parse_mode='Markdown')
            else:
                await query.edit_message_text(text=f"ℹ️ `{script['name']}` is already stopped.", parse_mode='Markdown')
        else:
            await query.edit_message_text(text="❌ Script index not found.")
    
    elif query.data == "cancel_stop":
        await query.edit_message_text(text="❌ Stop operation cancelled.")

async def install_module(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    if user_id != OWNER_ID and user_id not in approved_users:
        await update.message.reply_text("🔐 Access Restricted. Please enter the password first.")
        return

    if not context.args:
        await update.message.reply_text("📦 *Usage:* `/install <package_name>`", parse_mode='Markdown')
        return
    
    package = context.args[0]
    if package.lower() == "telegram":
        package = "python-telegram-bot"
        
    msg = await update.message.reply_text(f"⏳ Installing `{package}`...", parse_mode='Markdown')
    try:
        process = subprocess.run([sys.executable, "-m", "pip", "install", package, "--no-cache-dir"], 
                               capture_output=True, text=True, timeout=120)
        if process.returncode == 0:
            await msg.edit_text(f"✅ *Successfully installed* `{package}`!", parse_mode='Markdown')
        else:
            await msg.edit_text(f"❌ *Failed to install* `{package}`:\n`{process.stderr[:300]}`", parse_mode='Markdown')
    except subprocess.TimeoutExpired:
        await msg.edit_text(f"⏰ *Installation timeout* for `{package}`", parse_mode='Markdown')
    except Exception as e:
        await msg.edit_text(f"❌ *Error:* `{str(e)}`", parse_mode='Markdown')

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    user_id = str(update.effective_user.id)
    
    # Password check
    if user_id != OWNER_ID and user_id not in approved_users:
        if text == PASSWORD:
            approved_users[user_id] = True
            await update.message.reply_text("✅ *Password correct!* You are now approved.\nSend /start to begin.", parse_mode='Markdown')
        else:
            await update.message.reply_text("🔐 Access Restricted. Please enter the correct password.")
        return

    # Menu button handlers
    if text == "📤 𝐔𝐏𝐋𝐎𝐀𝐃 𝐅𝐈𝐋𝐄":
        await update.message.reply_text("📤 *Send your file:*\n\nSupported formats:\n• `.py` - Python scripts\n• `.js` - JavaScript scripts\n• `.zip` - Multiple files\n\n⚠️ Max size: 50MB", parse_mode='Markdown')
    
    elif text == "📂 𝐌𝐘 𝐒𝐂𝐑𝐈𝐏𝐓𝐒":
        scripts = running_scripts.get(user_id, [])
        if not scripts:
            await update.message.reply_text("📂 You have no scripts.")
        else:
            status_msg = "📂 *Your Scripts:*\n\n"
            for i, s in enumerate(scripts, 1):
                status = "🟢 Running" if s["proc"].poll() is None else "🔴 Stopped"
                status_msg += f"{i}. *{s['name']}*\n   Status: {status}\n"
                if "url" in s:
                    status_msg += f"   URL: `{s['url']}`\n"
                status_msg += "\n"
            await update.message.reply_text(status_msg, parse_mode='Markdown')
    
    elif text == "🌐 𝐆𝐄𝐓 𝐔𝐑𝐋":
        await get_url(update, context)
    
    elif text == "🛑 𝐒𝐓𝐎𝐏 𝐒𝐂𝐑𝐈𝐏𝐓":
        await stop_script(update, context)
    
    elif text == "💬 𝐐𝐔𝐄𝐑𝐘":
        await update.message.reply_text("💬 *Ask me anything!*\n\nType your question or issue, and I'll help you.", parse_mode='Markdown')
    
    elif text == "📊 𝐒𝐓𝐀𝐓𝐒":
        total_scripts = sum(len(v) for v in running_scripts.values())
        total_users = len(running_scripts)
        total_queries = sum(len(v) for v in user_queries.values())
        
        stats = (
            "📊 *Bot Statistics:*\n\n"
            f"👥 Total Users: {total_users}\n"
            f"📄 Total Scripts: {total_scripts}\n"
            f"💬 Total Queries: {total_queries}\n"
            f"🟢 Active Scripts: {len([s for scripts in running_scripts.values() for s in scripts if s['proc'].poll() is None])}\n"
            f"⚡ Bot Status: Online\n\n"
            f"✨ *Your Stats:*\n"
            f"📁 Your Scripts: {len(running_scripts.get(user_id, []))}\n"
            f"💬 Your Queries: {len(user_queries.get(user_id, []))}"
        )
        await update.message.reply_text(stats, parse_mode='Markdown')
    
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
        await update.message.reply_text(help_text, parse_mode='Markdown')
    
    elif text == "📞 𝐂𝐎𝐍𝐓𝐀𝐂𝐓":
        contact_text = (
            "📞 *Contact & Support:*\n\n"
            "👨‍💻 *Owner:* @principalofstudying\n"
            "📢 *Channel:* @principalofstudying\n"
            "💬 *Support:* DM @principalofstudying\n\n"
            "⏰ *Response Time:* 1-6 hours"
        )
        await update.message.reply_text(contact_text, parse_mode='Markdown')
    
    elif update.message.document:
        doc = update.message.document
        file_name = doc.file_name
        file_size = doc.file_size
        
        if file_size > 50 * 1024 * 1024:
            await update.message.reply_text("❌ File too large! Maximum size is 50MB.")
            return
        
        os.makedirs("downloads", exist_ok=True)
        file_path = os.path.join("downloads", file_name)
        
        msg = await update.message.reply_text(f"⏳ Processing `{file_name}`...", parse_mode='Markdown')
        
        try:
            new_file = await context.bot.get_file(doc.file_id)
            await new_file.download_to_drive(file_path)
            
            if file_name.endswith('.zip'):
                await msg.edit_text("📦 Extracting ZIP file...")
                extract_dir = os.path.join("downloads", file_name.replace('.zip', ''))
                os.makedirs(extract_dir, exist_ok=True)
                with zipfile.ZipFile(file_path, 'r') as zip_ref:
                    zip_ref.extractall(extract_dir)
                await msg.edit_text(f"✅ ZIP extracted!")
                main_files = []
                for root, dirs, files in os.walk(extract_dir):
                    for f in files:
                        if f.endswith(('.py', '.js')):
                            main_files.append(os.path.join(root, f))
                if main_files:
                    file_path = main_files[0]
                else:
                    await msg.edit_text("❌ No Python or JS files found in ZIP!")
                    return
            
            await msg.edit_text(f"🔍 Scanning dependencies...")
            
            if file_name.endswith('.py'):
                deps = scan_python_dependencies(file_path)
                cmd = [sys.executable, file_path]
            elif file_name.endswith('.js'):
                deps = scan_js_dependencies(file_path)
                cmd = ["node", file_path]
            else:
                await msg.edit_text("❌ Unsupported file type.")
                return

            if deps:
                await msg.edit_text(f"📦 Installing {len(deps)} dependencies...")
                for dep in deps:
                    if dep == "telegram":
                        dep = "python-telegram-bot"
                    try:
                        subprocess.run([sys.executable, "-m", "pip", "install", dep, "--no-cache-dir"], 
                                     capture_output=True, timeout=120)
                    except Exception:
                        pass

            await msg.edit_text(f"🚀 Launching `{file_name}`...")
            
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONLEGACYWINDOWSSTDIO"] = "utf-8"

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
                "url": url,
                "start_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
            running_scripts[user_id].append(script_info)
            
            if user_id not in HOSTED_URLS:
                HOSTED_URLS[user_id] = {}
            HOSTED_URLS[user_id][file_name] = url
            
            await asyncio.sleep(4)
            
            if proc.poll() is not None:
                log_file.close()
                with open(f"{file_path}.log", "r", encoding="utf-8", errors="ignore") as f:
                    error_log = f.read()[-500:]
                await msg.edit_text(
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
                    f"⏰ Started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
                )
                await msg.edit_text(success_msg, parse_mode='Markdown')
                
        except Exception as e:
            await msg.edit_text(f"❌ *Error:* `{str(e)}`", parse_mode='Markdown')
            logger.error(f"Error processing file: {e}")
    
    else:
        await handle_query(update, context)

async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    logger.warning(f'Update "{update}" caused error "{context.error}"')

# --- Main Execution ---
if __name__ == '__main__':
    if not TOKEN:
        print("Error: TELEGRAM_BOT_TOKEN not found.")
        keep_alive()
        while True:
            time.sleep(60)
    else:
        keep_alive()
        print("🚀 Starting bot...")
        # Run the bot with the fixed function
        run_bot()
