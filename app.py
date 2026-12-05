import os
import random
import sqlite3
import threading
import time
import asyncio
from flask import Flask, render_template, request, jsonify
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))
WEB_APP_URL = os.environ.get("RENDER_EXTERNAL_URL", "")

ACCOUNT_NAME = "Mesenbet Getaneh"
CBE_ACCOUNT = "1000379537859"
TELEBIRR_PHONE = "0923966644"

BET_AMOUNT = 20.0
COMMISSION_RATE = 0.20

conn = sqlite3.connect("bingo.db", check_same_thread=False)
cursor = conn.cursor()

cursor.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, name TEXT, balance REAL DEFAULT 0.0)")
cursor.execute("CREATE TABLE IF NOT EXISTS admin_earnings (id INTEGER PRIMARY KEY AUTOINCREMENT, total_pot REAL, commission REAL, winner_prize REAL, winner_id INTEGER, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
conn.commit()

def get_user(user_id):
    cursor.execute("SELECT name, balance FROM users WHERE user_id=?", (user_id,))
    return cursor.fetchone()

def update_balance(user_id, amount):
    cursor.execute("UPDATE users SET balance = balance + ? WHERE user_id=?", (amount, user_id))
    conn.commit()

app = Flask(__name__)

game_state = {"status": "WAITING", "players": {}, "taken_cards": {}, "called_numbers": [], "countdown": 20, "winner_info": None}

def generate_bingo_card(card_num):
    random.seed(card_num)
    ranges = [(1, 15), (16, 30), (31, 45), (46, 60), (61, 75)]
    grid = [random.sample(range(r_min, r_max + 1), 5) for r_min, r_max in ranges]
    grid[2][2] = 0
    random.seed()
    return grid

def check_bingo_win(grid, called):
    called_set = set(called)
    called_set.add(0)
    for i in range(5):
        if all(grid[col][i] in called_set for col in range(5)) or all(grid[i][row] in called_set for row in range(5)): return True
    if all(grid[i][i] in called_set for i in range(5)) or all(grid[i][4 - i] in called_set for i in range(5)): return True
    return False

def reset_game():
    game_state.update({"status": "WAITING", "players": {}, "taken_cards": {}, "called_numbers": [], "countdown": 20, "winner_info": None})

def game_loop():
    while True:
        if game_state["status"] == "WAITING":
            if len(game_state["players"]) >= 2:
                game_state["countdown"] -= 1
                if game_state["countdown"] <= 0:
                    game_state["status"] = "PLAYING"
                    game_state["called_numbers"] = []
            else:
                game_state["countdown"] = 20
            time.sleep(1)
        elif game_state["status"] == "PLAYING":
            available = [n for n in range(1, 76) if n not in game_state["called_numbers"]]
            if not available:
                reset_game()
                continue
            num = random.choice(available)
            game_state["called_numbers"].append(num)
            time.sleep(3)
        elif game_state["status"] == "GAME_OVER":
            time.sleep(5)
            reset_game()

@app.route("/")
def index():
    user_id = request.args.get("user_id", 0, type=int)
    user = get_user(user_id)
    balance = user[1] if user else 0.0
    return render_template("index.html", user_id=user_id, balance=balance, bet=BET_AMOUNT)

@app.route("/api/state")
def api_state():
    user_id = request.args.get("user_id", 0, type=int)
    user = get_user(user_id)
    total_pot = len(game_state["players"]) * BET_AMOUNT
    derash = total_pot * (1 - COMMISSION_RATE)
    my_player = game_state["players"].get(user_id)
    return jsonify({"status": game_state["status"], "countdown": game_state["countdown"], "taken_cards": list(game_state["taken_cards"].keys()), "called_numbers": game_state["called_numbers"], "derash": derash, "balance": user[1] if user else 0.0, "my_card": my_player, "winner_info": game_state["winner_info"]})

@app.route("/api/select_card", methods=["POST"])
def api_select_card():
    data = request.json
    user_id = int(data.get("user_id", 0))
    card_num = int(data.get("card_num", 0))
    if game_state["status"] != "WAITING": return jsonify({"ok": False, "msg": "ጨዋታ ተጀምሯል! ቀጣይ ዙር ይጠብቁ።"})
    if card_num in game_state["taken_cards"]: return jsonify({"ok": False, "msg": "ይህ ካርቴላ ተይዟል! ሌላ ይምረጡ።"})
    if user_id in game_state["players"]: return jsonify({"ok": False, "msg": "ቀድመው ካርቴላ መርጠዋል!"})
    user = get_user(user_id)
    if not user or user[1] < BET_AMOUNT: return jsonify({"ok": False, "msg": "በቂ ቀሪ ሂሳብ የለዎትም! እባክዎ ቦቱ ላይ Deposit ያድርጉ።"})
    update_balance(user_id, -BET_AMOUNT)
    grid = generate_bingo_card(card_num)
    game_state["players"][user_id] = {"card_num": card_num, "grid": grid}
    game_state["taken_cards"][card_num] = user_id
    return jsonify({"ok": True, "card_num": card_num, "grid": grid, "new_balance": user[1] - BET_AMOUNT})

@app.route("/api/claim_bingo", methods=["POST"])
def api_claim_bingo():
    data = request.json
    user_id = int(data.get("user_id", 0))
    if game_state["status"] != "PLAYING" or user_id not in game_state["players"]: return jsonify({"ok": False, "msg": "ጨዋታው ገና አልተጀመረም ወይም ካርቴላ አልመረጡም!"})
    player = game_state["players"][user_id]
    if check_bingo_win(player["grid"], game_state["called_numbers"]):
        total_pot = len(game_state["players"]) * BET_AMOUNT
        commission = total_pot * COMMISSION_RATE
        winner_prize = total_pot - commission
        update_balance(user_id, winner_prize)
        cursor.execute("INSERT INTO admin_earnings (total_pot, commission, winner_prize, winner_id) VALUES (?, ?, ?, ?)", (total_pot, commission, winner_prize, user_id))
        conn.commit()
        winner_user = get_user(user_id)
        game_state["winner_info"] = {"winner_name": winner_user[0] if winner_user else "ተጫዋች", "card_num": player["card_num"], "prize": winner_prize}
        game_state["status"] = "GAME_OVER"
        return jsonify({"ok": True, "msg": "እንኳን ደስ አለዎት! አሸንፈዋል!"})
    else:
        return jsonify({"ok": False, "msg": "❌ ቢንጎ አልሞላም! ቁጥሮችዎን በደንብ ያረጋግጡ።"})

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    cursor.execute("INSERT OR IGNORE INTO users (user_id, name) VALUES (?, ?)", (user.id, user.first_name))
    conn.commit()
    keyboard = [
        [InlineKeyboardButton("🎮 ቢንጎ ተጫወት (Play Bingo)", web_app=WebAppInfo(url=f"{WEB_APP_URL}?user_id={user.id}"))],
        [InlineKeyboardButton("💰 ብር አስገባ (Deposit)", callback_data="deposit"), InlineKeyboardButton("💳 ቀሪ ሂሳብ (Balance)", callback_data="balance")],
        [InlineKeyboardButton("💸 ብር አውጣ (Withdraw)", callback_data="withdraw")]
    ]
    await update.message.reply_text(f"ሰላም {user.first_name}! እንኳን ወደ ቢንጎ ጨዋታ በደህና መጡ።\n• መደብ: **{BET_AMOUNT} ብር**\n• አሸናፊው 80% ደራሽ ይወስዳል!", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    if query.data == "balance":
        user = get_user(user_id)
        await query.message.reply_text(f"💳 ቀሪ ሂሳብዎ: **{user[1] if user else 0.0} ብር** ነው።", parse_mode="Markdown")
    elif query.data == "deposit":
        await query.message.reply_text(f"💰 **ብር ለማስገባት**\n\nከታች ባሉት አካውንቶች ብር ካስገቡ በኋላ የደረሰኙን **ፎቶ** ወይም **Transaction ID** እዚህ ይላኩ።\n\n👤 **ስም:** `{ACCOUNT_NAME}`\n🏦 **CBE:** `{CBE_ACCOUNT}`\n📱 **Telebirr:** `{TELEBIRR_PHONE}`", parse_mode="Markdown")
    elif query.data == "withdraw":
        user = get_user(user_id)
        bal = user[1] if user else 0.0
        if bal < 50:
            await query.message.reply_text("❌ ብር ለማውጣት ቢያንስ **50 ብር** ሊኖርዎት ይገባል።", parse_mode="Markdown")
        else:
            context.user_data["awaiting_withdraw"] = True
            await query.message.reply_text(f"💸 ቀሪ ሂሳብዎ **{bal} ብር** ነው።\nማውጣት የሚፈልጉትን **የብር መጠን**፣ **ስምዎን** እና **የቴሌብር/CBE አካውንትዎን** ይጻፉ።", parse_mode="Markdown")
    elif query.data.startswith("approve_"):
        if user_id != ADMIN_ID: return
        _, target_id, amount = query.data.split("_")
        update_balance(int(target_id), float(amount))
        try: await query.edit_message_caption(caption=f"✅ {amount} ብር ለተጠቃሚ {target_id} ጸድቋል!")
        except Exception: await query.edit_message_text(text=f"✅ {amount} ብር ለተጠቃሚ {target_id} ጸድቋል!")
        await context.bot.send_message(chat_id=int(target_id), text=f"🎉 ያስገቡት **{amount} ብር** ወደ ሂሳብዎ ገብቷል!", parse_mode="Markdown")

async def handle_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if context.user_data.get("awaiting_withdraw") and update.message.text:
        context.user_data["awaiting_withdraw"] = False
        bal = get_user(user.id)[1]
        await context.bot.send_message(chat_id=ADMIN_ID, text=f"🚨 **የብር ማውጫ ጥያቄ (Withdraw)**\nተጠቃሚ: {user.first_name} (`{user.id}`)\nቀሪ ሂሳብ: {bal} ብር\nመረጃ:\n{update.message.text}", parse_mode="Markdown")
        return await update.message.reply_text("✅ ጥያቄዎ ለአስተዳዳሪ ተልኳል። በጥቂት ደቂቃዎች ውስጥ ይላክልዎታል።")

    keyboard = [[InlineKeyboardButton("✅ +50", callback_data=f"approve_{user.id}_50"), InlineKeyboardButton("✅ +100", callback_data=f"approve_{user.id}_100"), InlineKeyboardButton("✅ +200", callback_data=f"approve_{user.id}_200"), InlineKeyboardButton("✅ +500", callback_data=f"approve_{user.id}_500")]]
    if update.message.photo: await context.bot.send_photo(chat_id=ADMIN_ID, photo=update.message.photo[-1].file_id, caption=f"📩 አዲስ ደረሰኝ ከ {user.first_name} (`{user.id}`)", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    elif update.message.text: await context.bot.send_message(chat_id=ADMIN_ID, text=f"📩 የክፍያ መልዕክት ከ {user.first_name} (`{user.id}`):\n{update.message.text}", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
