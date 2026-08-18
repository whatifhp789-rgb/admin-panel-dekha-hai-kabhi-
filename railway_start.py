# railway_start.py – FINAL (Single Instance + No Duplicate + Full Logging)

import os
import json
import time
import random
import threading
import requests
import logging
from flask import Flask, request, render_template_string, jsonify
import fcntl  # For file locking

# ==================== CONFIG ====================
BOT_TOKEN = "8893379278:AAEOIQF5fdrGtWqikRDr2_hiBxbBjjzKlLM"  # <-- REPLACE WITH YOUR TOKEN
OWNER_IDS = [7130712170]  # <-- REPLACE WITH YOUR CHAT_ID
DATA_FILE = "data.json"
LOCK_FILE = "polling.lock"
API = "https://api.telegram.org"

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

app = Flask(__name__)

# ==================== DATA HELPERS ====================
def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r") as f:
            data = json.load(f)
        old_token = data.get("settings", {}).get("bot_token", "")
        if old_token and old_token != BOT_TOKEN:
            for p in data.get("payments", []):
                if p.get("status") == "approved":
                    p["status"] = "pending"
            data["settings"]["bot_token"] = BOT_TOKEN
            save_data(data)
            logger.info("🔄 Token changed – approved payments reset.")
        if "processed_updates" not in data:
            data["processed_updates"] = []
        return data
    else:
        return {
            "settings": {
                "bot_token": BOT_TOKEN,
                "upi_id": "your-upi@paytm",
                "welcome_text": "🔥 Welcome to Sanju Store!",
                "access_link": "https://your-access-link.com",
                "custom_qr_file_id": "",
                "submitted_gif_file_id": "",
                "demo_channel_id": "",
                "web_app_url": "https://web-production-18dec.up.railway.app",
                "support_contact": "@admin"
            },
            "plans": [],
            "payments": [],
            "media": [],
            "state": {},
            "offset": 0,
            "processed_updates": []
        }

def save_data(data):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=2)

def get_setting(key):
    return load_data()["settings"].get(key)

def set_setting(key, value):
    d = load_data()
    d["settings"][key] = value
    save_data(d)

def get_plans(active_only=False):
    d = load_data()
    plans = d.get("plans", [])
    if active_only:
        plans = [p for p in plans if p.get("active", 1)]
    return plans

def add_payment(order_code, chat_id, username, full_name, plan_label, price):
    d = load_data()
    new_id = max([p["id"] for p in d.get("payments", [])] + [0]) + 1
    d.setdefault("payments", []).append({
        "id": new_id,
        "order_code": order_code,
        "chat_id": str(chat_id),
        "username": username,
        "full_name": full_name,
        "plan_label": plan_label,
        "price": price,
        "photo_file_id": "",
        "status": "selected",
        "created_at": time.time()
    })
    save_data(d)
    return new_id

def update_payment(payment_id, **kwargs):
    d = load_data()
    for p in d.get("payments", []):
        if p["id"] == payment_id:
            for k, v in kwargs.items():
                p[k] = v
            break
    save_data(d)

def get_payment_by_order(code):
    d = load_data()
    for p in d.get("payments", []):
        if p["order_code"] == code:
            return p
    return None

def new_order_code():
    for _ in range(50):
        code = str(random.randint(1000, 9999))
        if not get_payment_by_order(code):
            return code
    return str(random.randint(1000, 9999))

def is_admin(chat_id):
    return int(chat_id) in OWNER_IDS

def media_list(scope):
    d = load_data()
    return [m for m in d.get("media", []) if m.get("scope") == scope]

# ==================== OFFSET HELPERS (persistent) ====================
def get_offset():
    d = load_data()
    return d.get("offset", 0)

def set_offset(val):
    d = load_data()
    d["offset"] = val
    save_data(d)

def get_processed_updates():
    d = load_data()
    return d.get("processed_updates", [])

def add_processed_update(update_id):
    d = load_data()
    processed = d.get("processed_updates", [])
    if update_id not in processed:
        processed.append(update_id)
        if len(processed) > 1000:
            processed = processed[-500:]
        d["processed_updates"] = processed
        save_data(d)

# ==================== TELEGRAM HELPERS ====================
def call(method, **payload):
    token = get_setting("bot_token")
    try:
        res = requests.post(f"{API}/bot{token}/{method}", json=payload, timeout=30)
        return res.json()
    except Exception as e:
        logger.error(f"call error: {e}")
        return {"ok": False}

def send(chat_id, text, keyboard=None):
    args = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if keyboard:
        args["reply_markup"] = keyboard
    return call("sendMessage", **args)

def send_photo(chat_id, file_id, caption="", keyboard=None):
    args = {"chat_id": chat_id, "photo": file_id, "caption": caption[:1024], "parse_mode": "HTML"}
    if keyboard:
        args["reply_markup"] = keyboard
    return call("sendPhoto", **args)

def send_video(chat_id, file_id, caption="", keyboard=None):
    args = {"chat_id": chat_id, "video": file_id, "caption": caption[:1024], "parse_mode": "HTML"}
    if keyboard:
        args["reply_markup"] = keyboard
    return call("sendVideo", **args)

def send_animation(chat_id, file_id, caption="", keyboard=None):
    args = {"chat_id": chat_id, "animation": file_id, "caption": caption[:1024], "parse_mode": "HTML"}
    if keyboard:
        args["reply_markup"] = keyboard
    return call("sendAnimation", **args)

def send_media_group(chat_id, items, caption=""):
    if not items:
        return
    items = items[:10]
    if len(items) == 1:
        item = items[0]
        if item["kind"] == "photo":
            return send_photo(chat_id, item["file_id"], caption=caption)
        elif item["kind"] == "video":
            return send_video(chat_id, item["file_id"], caption=caption)
        else:
            return None
    else:
        media_group = []
        for i, item in enumerate(items):
            entry = {"type": item["kind"], "media": item["file_id"]}
            if i == 0 and caption:
                entry["caption"] = caption[:1024]
                entry["parse_mode"] = "HTML"
            media_group.append(entry)
        return call("sendMediaGroup", chat_id=chat_id, media=media_group)

def generate_invite_link(chat_id, member_limit=1):
    token = get_setting("bot_token")
    url = f"{API}/bot{token}/createChatInviteLink"
    payload = {"chat_id": chat_id, "member_limit": member_limit}
    try:
        res = requests.post(url, json=payload, timeout=30).json()
        if res.get("ok"):
            return res["result"]["invite_link"]
    except:
        pass
    return None

# ==================== KEYBOARDS ====================
def start_keyboard():
    rows = []
    for p in get_plans(active_only=True):
        rows.append([{"text": f"{p['label']} — ₹{int(p['price'])}", "callback_data": f"plan:{p['id']}"}])
    rows.append([{"text": "🎁 Request Demo", "callback_data": "request_demo"}])
    rows.append([{"text": "📞 Contact Support", "callback_data": "contact_support"}])
    return {"inline_keyboard": rows}

def plan_detail_keyboard(pid):
    return {"inline_keyboard": [[{"text": "💳 Buy Now", "callback_data": f"buy:{pid}"}], [{"text": "🔙 Back", "callback_data": "back"}]]}

def qr_payment_keyboard(pid):
    return {"inline_keyboard": [[{"text": "✅ Check Payment Status", "callback_data": f"check:{pid}"}], [{"text": "❌ Cancel Payment", "callback_data": f"cancel_pay:{pid}"}]]}

def review_keyboard(payment_id):
    return {"inline_keyboard": [[{"text": "✅ Approve", "callback_data": f"pay_ok:{payment_id}"}, {"text": "❌ Decline", "callback_data": f"pay_no:{payment_id}"}]]}

# ==================== BOT HANDLERS (with detailed logging) ====================
def handle_message(msg):
    chat_id = msg.get("chat", {}).get("id")
    if not chat_id:
        return
    frm = msg.get("from", {}) or {}
    text = (msg.get("text") or msg.get("caption") or "").strip()
    kind, file_id = None, None

    if msg.get("photo"):
        kind, file_id = "photo", msg["photo"][-1]["file_id"]
    elif msg.get("video"):
        kind, file_id = "video", msg["video"]["file_id"]
    elif msg.get("animation"):
        kind, file_id = "animation", msg["animation"]["file_id"]

    logger.info(f"📩 Message from {chat_id} (user: {frm.get('username')}) text='{text[:50]}' kind={kind}")

    # --- /getid ---
    if text.startswith("/getid"):
        if not is_admin(chat_id):
            send(chat_id, "❌ Not authorized.")
            return
        reply = msg.get("reply_to_message")
        if reply:
            if reply.get("photo"):
                kind = "photo"
                fid = reply["photo"][-1]["file_id"]
            elif reply.get("video"):
                kind = "video"
                fid = reply["video"]["file_id"]
            elif reply.get("animation"):
                kind = "animation"
                fid = reply["animation"]["file_id"]
            elif reply.get("document"):
                doc = reply["document"]
                mime = doc.get("mime_type", "")
                if mime.startswith("video/"):
                    kind = "video"
                elif mime.startswith("image/"):
                    kind = "photo"
                else:
                    kind = "document"
                fid = doc["file_id"]
            else:
                send(chat_id, "The replied message does not contain media.")
                return
            send(chat_id, f"📎 <b>File ID</b>\n<code>{fid}</code>\n\n<b>Kind:</b> {kind}")
            return
        else:
            send(chat_id, "Reply to a media message with /getid")
            return

    # --- Admin welcome commands ---
    if text.startswith("/setwelcome"):
        if not is_admin(chat_id):
            send(chat_id, "❌ Not authorized.")
            return
        new_text = text.replace("/setwelcome", "").strip()
        if not new_text:
            send(chat_id, "Usage: /setwelcome <your welcome text>")
            return
        set_setting("welcome_text", new_text)
        send(chat_id, f"✅ Welcome text updated!\n\n{new_text}")
        return

    if text.startswith("/setvideo"):
        if not is_admin(chat_id):
            send(chat_id, "❌ Not authorized.")
            return
        reply = msg.get("reply_to_message")
        if not reply:
            send(chat_id, "Please reply to a video or animation with /setvideo")
            return
        vid = None
        if reply.get("video"):
            vid = reply["video"]["file_id"]
            kind = "video"
        elif reply.get("animation"):
            vid = reply["animation"]["file_id"]
            kind = "animation"
        else:
            send(chat_id, "Reply must be a video or animation (GIF).")
            return
        d = load_data()
        d["media"] = [m for m in d.get("media", []) if m.get("scope") != "welcome"]
        d.setdefault("media", []).append({
            "scope": "welcome",
            "kind": kind,
            "file_id": vid,
            "position": 1
        })
        save_data(d)
        send(chat_id, f"✅ Welcome video updated! (kind: {kind})")
        return

    if text.startswith("/previewwelcome"):
        if not is_admin(chat_id):
            send(chat_id, "❌ Not authorized.")
            return
        welcome_text = get_setting("welcome_text") or "🔥 Welcome to Sanju Store!"
        items = media_list("welcome")
        if items:
            send_media_group(chat_id, items, caption=welcome_text)
        else:
            send(chat_id, welcome_text)
        send(chat_id, "👆 This is your current welcome content.")
        return

    if text.startswith("/clearwelcome"):
        if not is_admin(chat_id):
            send(chat_id, "❌ Not authorized.")
            return
        d = load_data()
        d["media"] = [m for m in d.get("media", []) if m.get("scope") != "welcome"]
        set_setting("welcome_text", "🔥 Welcome to Sanju Store!")
        save_data(d)
        send(chat_id, "✅ Welcome content cleared (reset to default).")
        return

    # --- /start ---
    if text.startswith("/start"):
        logger.info(f"🚀 /start handler BEGIN for chat {chat_id}")
        items = media_list("welcome")
        welcome_text = get_setting("welcome_text") or "🔥 Welcome to Sanju Store!"
        if items:
            send_media_group(chat_id, items, caption=welcome_text)
        else:
            send(chat_id, welcome_text)
        send(chat_id, "Choose a plan 👇", start_keyboard())
        logger.info(f"✅ /start handler END for chat {chat_id}")
        return

    # --- /admin ---
    if text.startswith("/admin"):
        if is_admin(chat_id):
            web_app_url = get_setting("web_app_url")
            if not web_app_url or not web_app_url.startswith("http"):
                send(chat_id, "❌ Web App URL is invalid.")
                return
            keyboard = {"inline_keyboard": [[{"text": "📱 Open Admin Panel", "web_app": {"url": web_app_url}}]]}
            send(chat_id, "👑 Admin Panel:", keyboard)
        else:
            send(chat_id, "❌ Not authorized")
        return

    # --- /demo ---
    if text.startswith("/demo"):
        demo_channel = get_setting("demo_channel_id")
        if not demo_channel:
            send(chat_id, "❌ Demo not available.")
            return
        link = generate_invite_link(demo_channel, member_limit=1)
        send(chat_id, f"🎁 Demo link:\n{link}" if link else "❌ Failed to generate link")
        return

    # --- /status ---
    if text.startswith("/status"):
        if not is_admin(chat_id):
            send(chat_id, "❌ Not authorized")
            return
        d = load_data()
        total = len(d.get("payments", []))
        pending = sum(1 for p in d.get("payments", []) if p.get("status") == "pending")
        approved = sum(1 for p in d.get("payments", []) if p.get("status") == "approved")
        send(chat_id, f"📊 Stats\nTotal: {total}\nPending: {pending}\nApproved: {approved}")
        return

    # --- /support ---
    if text.startswith("/support"):
        support = get_setting("support_contact") or "Contact support: @admin"
        send(chat_id, f"📞 {support}")
        return

    # --- Payment Screenshot ---
    if file_id and kind == "photo" and not is_admin(chat_id):
        d = load_data()
        selected = None
        for p in reversed(d.get("payments", [])):
            if p.get("chat_id") == str(chat_id) and p.get("status") == "selected":
                selected = p
                break
        if selected:
            update_payment(selected["id"], photo_file_id=file_id, status="pending")
            order_code = selected["order_code"]
            label = selected["plan_label"]
            price = selected["price"]
            gif_file = get_setting("submitted_gif_file_id")
            msg_text = f"✅ Request Submitted!\n🆔 Order #{order_code}\n⏳ Your plan will be activated after verification."
            if gif_file:
                send_animation(chat_id, gif_file, caption=msg_text)
            else:
                send(chat_id, msg_text)
            who = f"@{frm.get('username')}" if frm.get('username') else frm.get('first_name')
            for admin_id in OWNER_IDS:
                send_photo(admin_id, file_id, caption=f"🧾 Payment\n🆔 #{order_code}\n{label} — ₹{int(price)}\nFrom: {who}", keyboard=review_keyboard(selected["id"]))
        else:
            send(chat_id, "❌ No pending payment. Select a plan with /start")
        return

    # Fallback
    send(chat_id, "Send /start to begin.")

def handle_callback(cq):
    cq_id = cq["id"]
    data = cq.get("data") or ""
    frm = cq.get("from", {}) or {}
    chat_id = cq.get("message", {}).get("chat", {}).get("id")

    def answer(text="", show_alert=False):
        call("answerCallbackQuery", callback_query_id=cq_id, text=text, show_alert=show_alert)

    logger.info(f"🔔 Callback from {chat_id}: {data}")

    if data.startswith("plan:"):
        answer("Loading...")
        pid = int(data.split(":")[1])
        d = load_data()
        plan = None
        for p in d.get("plans", []):
            if p["id"] == pid:
                plan = p
                break
        if not plan:
            answer("Plan not found", True)
            return
        items = media_list(f"plan:{pid}")
        caption = f"✅ {plan['label']}\n💰 ₹{int(plan['price'])}\n{plan.get('reply_text', '')}"
        if items:
            for item in items:
                if item["kind"] == "photo":
                    send_photo(chat_id, item["file_id"], caption=caption)
                else:
                    send(chat_id, caption)
        else:
            send(chat_id, caption)
        send(chat_id, "Choose:", plan_detail_keyboard(pid))
        return

    if data.startswith("buy:"):
        answer("Generating...")
        pid = int(data.split(":")[1])
        d = load_data()
        plan = None
        for p in d.get("plans", []):
            if p["id"] == pid:
                plan = p
                break
        if not plan:
            answer("Plan not found", True)
            return
        if not plan.get("channel_id"):
            answer("No channel configured!", True)
            return
        order_code = new_order_code()
        add_payment(order_code, chat_id, frm.get("username", ""), frm.get("first_name", ""), plan["label"], plan["price"])
        upi_id = get_setting("upi_id") or "your-upi@paytm"
        caption = f"💳 Pay ₹{int(plan['price'])} to {upi_id}\nOrder #{order_code}\n\nSend screenshot after payment."
        send(chat_id, caption, qr_payment_keyboard(pid))
        return

    if data.startswith("check:"):
        answer("")
        send(chat_id, "📸 Send payment screenshot (photo only) to verify.")
        return

    if data.startswith("cancel_pay:"):
        answer("Cancelled")
        d = load_data()
        for p in d.get("payments", []):
            if p.get("chat_id") == str(chat_id) and p.get("status") == "selected":
                p["status"] = "cancelled"
        save_data(d)
        send(chat_id, "❌ Cancelled. /start")
        return

    if data == "back":
        answer()
        send(chat_id, "Choose plan 👇", start_keyboard())
        return

    if data == "request_demo":
        answer()
        demo_channel = get_setting("demo_channel_id")
        if not demo_channel:
            send(chat_id, "❌ Demo not available.")
            return
        link = generate_invite_link(demo_channel, member_limit=1)
        send(chat_id, f"🎁 Demo link:\n{link}" if link else "❌ Failed")
        return

    if data == "contact_support":
        answer()
        support = get_setting("support_contact") or "@admin"
        send(chat_id, f"📞 {support}")
        return

    if data.startswith("pay_ok:") or data.startswith("pay_no:"):
        if not is_admin(frm.get("id")):
            answer("Admin only!", True)
            return
        payment_id = int(data.split(":")[1])
        approve = data.startswith("pay_ok:")
        d = load_data()
        payment = None
        for p in d.get("payments", []):
            if p["id"] == payment_id and p.get("status") == "pending":
                payment = p
                break
        if not payment:
            answer("Not found", True)
            return
        if approve:
            payment["status"] = "approved"
            link = generate_invite_link(d.get("plans", [{}])[0].get("channel_id"), 1) if d.get("plans") else None
            link_to_send = link if link else get_setting("access_link") or "https://link.com"
            send(int(payment["chat_id"]), f"✅ Approved! Order #{payment['order_code']}\n🔗 {link_to_send}")
        else:
            payment["status"] = "declined"
            send(int(payment["chat_id"]), f"❌ Declined. Order #{payment['order_code']}")
        save_data(d)
        answer("Done")
        call("editMessageText", chat_id=chat_id, message_id=cq["message"]["message_id"], text="✅ APPROVED" if approve else "❌ DECLINED", parse_mode="HTML")
        return

    answer("Unknown")

# ==================== POLLING LOOP (with persistent processed_updates) ====================
def polling_loop():
    token = get_setting("bot_token")
    offset = get_offset()
    logger.info(f"🔄 Polling loop started (offset={offset})")

    while True:
        try:
            res = requests.get(
                f"{API}/bot{token}/getUpdates",
                params={"timeout": 30, "offset": offset, "allowed_updates": json.dumps(["message", "callback_query"])},
                timeout=35
            ).json()
            if res.get("ok"):
                for upd in res.get("result", []):
                    update_id = upd["update_id"]
                    processed = get_processed_updates()
                    if update_id in processed:
                        logger.info(f"⏩ Skipping duplicate update_id={update_id}")
                        continue

                    if update_id >= offset:
                        offset = update_id + 1
                        set_offset(offset)
                        add_processed_update(update_id)   # mark processed immediately
                        logger.info(f"🔄 Processing update_id={update_id}")

                        try:
                            if "message" in upd:
                                handle_message(upd["message"])
                            elif "callback_query" in upd:
                                handle_callback(upd["callback_query"])
                        except Exception as e:
                            logger.error(f"Handler error for update {update_id}: {e}")
            else:
                logger.error(f"Polling error: {res}")
                time.sleep(5)
        except Exception as e:
            logger.error(f"Poll exception: {e}")
            time.sleep(5)

# ==================== ADMIN PANEL HTML (shortened for brevity) ====================
HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>🔥 Sanju Control</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Inter:opsz,wght@14..32,400;14..32,500;14..32,600;14..32,700&display=swap" rel="stylesheet">
    <style>
        * { margin:0; padding:0; box-sizing:border-box; }
        body { font-family: 'Inter', sans-serif; background: #0b0e14; color: #e8edf5; padding: 16px 14px 30px; }
        .container { max-width: 560px; margin:0 auto; }
        .header { display: flex; justify-content: space-between; align-items: center; padding: 6px 0 16px; border-bottom: 1px solid rgba(255,255,255,0.06); margin-bottom: 20px; }
        .header h1 { font-size: 26px; font-weight: 700; letter-spacing: -0.5px; background: linear-gradient(135deg, #f0b90b, #f8d66a); -webkit-background-clip: text; -webkit-text-fill-color: transparent; }
        .header .badge { background: rgba(240, 185, 11, 0.15); color: #f0b90b; padding: 4px 14px; border-radius: 30px; font-size: 12px; font-weight: 600; border: 1px solid rgba(240, 185, 11, 0.2); }
        .tabs { display: flex; gap: 6px; background: #151e28; border-radius: 16px; padding: 5px; margin-bottom: 20px; border: 1px solid #1f2a38; overflow-x: auto; }
        .tab-btn { flex: 1 0 auto; padding: 10px 12px; background: transparent; color: #8a9bb5; border: none; border-radius: 12px; font-size: 13px; font-weight: 600; cursor: pointer; transition: all 0.25s; display: flex; align-items: center; gap: 4px; white-space: nowrap; }
        .tab-btn.active { background: #2a7de1; color: white; box-shadow: 0 4px 12px rgba(42,125,225,0.3); }
        .tab-content { display: none; animation: fadeUp 0.3s; }
        .tab-content.active { display: block; }
        @keyframes fadeUp { from { opacity:0; transform:translateY(8px); } to { opacity:1; transform:translateY(0); } }
        .card { background: #151e28; border-radius: 16px; padding: 16px 14px; border: 1px solid #1f2a38; margin-bottom: 14px; }
        .stat-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
        .stat-value { font-size: 28px; font-weight: 700; color: #fff; }
        .stat-label { font-size: 12px; color: #8a9bb5; text-transform: uppercase; letter-spacing: 0.4px; }
        .form-group { margin: 10px 0; }
        .form-group input, .form-group textarea, .form-group select { width: 100%; padding: 12px 14px; border-radius: 12px; border: 1px solid #1f2a38; background: #0b0e14; color: #e8edf5; font-size: 16px; outline: none; transition: border 0.2s; }
        .form-group input:focus, .form-group textarea:focus { border-color: #f0b90b; box-shadow: 0 0 0 3px rgba(240,185,11,0.15); }
        .btn { display: inline-block; background: #2a7de1; color: white; border: none; padding: 14px 20px; border-radius: 14px; font-size: 16px; font-weight: 600; cursor: pointer; width: 100%; text-align: center; transition: 0.15s; }
        .btn:active { transform: scale(0.96); }
        .btn-success { background: #0f7b3a; }
        .btn-danger { background: #c0392b; }
        .btn-warning { background: #b7950b; }
        .btn-sm { padding: 10px 16px; font-size: 14px; width: auto; min-width: 70px; }
        .btn-group { display: flex; gap: 8px; flex-wrap: wrap; }
        .table-wrap { overflow-x: auto; }
        table { width: 100%; border-collapse: collapse; font-size: 14px; }
        th { text-align: left; padding: 10px 6px; color: #8a9bb5; border-bottom: 1px solid #1f2a38; }
        td { padding: 10px 6px; border-bottom: 1px solid #151e28; }
        .status-badge { padding: 3px 12px; border-radius: 30px; font-size: 12px; font-weight: 600; }
        .status-badge.active { background: rgba(15,123,58,0.25); color: #69db7c; }
        .status-badge.inactive { background: rgba(192,57,43,0.25); color: #ff6b6b; }
        .payment-card { background: #0b0e14; border-radius: 12px; padding: 12px; margin-bottom: 10px; border: 1px solid #1f2a38; }
        .payment-card .flex { display: flex; gap: 12px; align-items: flex-start; flex-wrap: wrap; }
        .payment-card .thumb { width: 80px; height: 80px; border-radius: 8px; overflow: hidden; background: #1f2a38; flex-shrink: 0; }
        .payment-card .thumb img { width: 100%; height: 100%; object-fit: cover; }
        .payment-card .details { flex:1; }
        .payment-card .details .name { font-weight:600; }
        .payment-card .details .meta { font-size:13px; color:#8a9bb5; }
        .flex { display:flex; gap:10px; align-items:center; flex-wrap:wrap; }
        .webapp-btn { background: #f0b90b; color: #0b0e14; padding: 16px; border-radius: 40px; font-weight: 700; font-size: 17px; border: none; width: 100%; cursor: pointer; transition: 0.15s; font-family: 'Inter', sans-serif; }
        .webapp-btn:active { transform: scale(0.96); }
        @media (max-width: 480px) { .stat-grid { grid-template-columns: 1fr 1fr; gap:6px; } }
    </style>
</head>
<body>
<div class="container">
    <div class="header"><h1>🔥 Sanju Control</h1><span class="badge">v2.0</span></div>
    <div class="tabs">
        <button class="tab-btn active" data-tab="stats"><span class="icon">📊</span> Stats</button>
        <button class="tab-btn" data-tab="plans"><span class="icon">📦</span> Plans</button>
        <button class="tab-btn" data-tab="payments"><span class="icon">💳</span> Payments</button>
        <button class="tab-btn" data-tab="settings"><span class="icon">⚙️</span> Settings</button>
        <button class="tab-btn" data-tab="broadcast"><span class="icon">📢</span> Broadcast</button>
    </div>
    <div id="tab-stats" class="tab-content active">
        <div class="stat-grid">
            <div class="card"><div class="stat-label">👥 Today Users</div><div class="stat-value">{{ today_users }}</div><div class="stat-sub">+{{ new_today }} new</div></div>
            <div class="card"><div class="stat-label">💰 Today Revenue</div><div class="stat-value">₹{{ today_revenue }}</div></div>
            <div class="card"><div class="stat-label">📊 Total Users</div><div class="stat-value">{{ total_users }}</div></div>
            <div class="card"><div class="stat-label">💵 Total Revenue</div><div class="stat-value">₹{{ total_revenue }}</div></div>
        </div>
        <div class="card"><div style="font-weight:600;color:#8a9bb5;">🧾 Pending Payments</div><div style="font-size:24px;font-weight:700;margin-top:4px;">{{ pending_count }}</div></div>
    </div>
    <div id="tab-plans" class="tab-content">
        <div class="card">
            <div class="table-wrap"><table><thead><tr><th>Plan</th><th>Price</th><th>Channel</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>{% for p in plans %}<tr><td><strong>{{ p.label }}</strong><br><span style="font-size:11px;color:#8a9bb5;">{{ p.channel_id or 'No channel' }}</span></td><td>₹{{ p.price|int }}</td><td><span class="status-badge {{ 'active' if p.active else 'inactive' }}">{{ 'Active' if p.active else 'Inactive' }}</span></td><td><div class="btn-group"><button class="btn btn-sm btn-success" onclick="togglePlan({{ p.id }})">{{ '🔴' if p.active else '🟢' }}</button><button class="btn btn-sm btn-danger" onclick="deletePlan({{ p.id }})">🗑</button><button class="btn btn-sm" onclick="editPlan({{ p.id }})">✏️</button></div></td></tr>{% endfor %}</tbody></table></div>
            <div style="margin-top:14px;"><h4 style="font-weight:600;color:#f0b90b;">➕ Add New Plan</h4><div class="form-group"><input type="text" id="plan_label" placeholder="Label"></div><div class="form-group"><input type="number" id="plan_price" placeholder="Price (₹)" step="1"></div><div class="form-group"><input type="text" id="plan_channel" placeholder="Channel ID (e.g., -100...)"></div><div class="form-group"><textarea id="plan_reply" placeholder="Reply text (optional)" rows="2"></textarea></div><button class="btn btn-success" onclick="addPlan()">➕ Add Plan</button></div>
        </div>
        <div id="editPlanContainer" style="display:none; margin-top:12px;"><div class="card" style="border-color:#f0b90b;"><h4 style="font-weight:600;color:#f0b90b;">✏️ Edit Plan</h4><input type="hidden" id="edit_plan_id"><div class="form-group"><label>Label</label><input type="text" id="edit_label"></div><div class="form-group"><label>Price</label><input type="number" id="edit_price" step="1"></div><div class="form-group"><label>Channel ID</label><input type="text" id="edit_channel"></div><div class="form-group"><label>Reply Text</label><textarea id="edit_reply" rows="2"></textarea></div><div class="form-group"><label>Active</label><select id="edit_active"><option value="1">Active</option><option value="0">Inactive</option></select></div><hr style="border-color:#1f2a38; margin:12px 0;"><h5 style="color:#f0b90b;">🎞 Plan Media</h5><div id="edit_media_list" style="margin-bottom:8px; font-size:13px; color:#8a9bb5;">Loading media...</div><div class="flex"><input type="text" id="edit_media_file_id" placeholder="File ID" style="flex:2; min-width:150px; background:#0b0e14; border:1px solid #1f2a38; border-radius:10px; padding:8px 12px; color:#e8edf5;"><select id="edit_media_kind" style="flex:1; background:#0b0e14; border:1px solid #1f2a38; border-radius:10px; padding:8px 12px; color:#e8edf5;"><option value="photo">Photo</option><option value="video">Video</option></select><button class="btn btn-sm btn-success" onclick="addPlanMedia(document.getElementById('edit_plan_id').value)">➕ Add</button></div><button class="btn btn-sm btn-danger" onclick="clearPlanMedia(document.getElementById('edit_plan_id').value)" style="margin-top:6px;">🗑 Clear All Media</button><hr style="border-color:#1f2a38; margin:12px 0;"><div class="flex"><button class="btn btn-success" onclick="saveEditPlan()">💾 Save</button><button class="btn btn-danger" onclick="document.getElementById('editPlanContainer').style.display='none'">Cancel</button></div></div></div>
    </div>
    <div id="tab-payments" class="tab-content">
        <div class="card"><h4 style="font-weight:600;color:#f0b90b;">⏳ Pending Payments</h4><div id="pendingPaymentsContainer">{% if pending_payments %}{% for p in pending_payments %}<div class="payment-card" id="payment-{{ p.id }}"><div class="flex"><div class="thumb">{% if p.photo_file_id %}<img src="https://api.telegram.org/file/bot{{ bot_token }}/{{ p.photo_file_id }}" alt="Screenshot" onerror="this.src='data:image/svg+xml,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 width=%2280%22 height=%2280%22 viewBox=%220 0 80 80%22%3E%3Crect width=%2280%22 height=%2280%22 fill=%22%231f2a38%22/%3E%3Ctext x=%2250%25%22 y=%2250%25%22 text-anchor=%22middle%22 dy=%22.3em%22 fill=%22%238a9bb5%22 font-size=%2212%22 font-family=%22sans-serif%22%3ENo image%3C/text%3E%3C/svg%3E'">{% else %}<div style="width:100%;height:100%;display:flex;align-items:center;justify-content:center;background:#1f2a38;color:#8a9bb5;font-size:12px;">No img</div>{% endif %}</div><div class="details"><div class="name">{{ p.full_name or 'User' }}</div><div class="meta">Plan: {{ p.plan_label }} — ₹{{ p.price|int }}</div><div class="meta">User ID: <code>{{ p.chat_id }}</code></div><div class="meta">Order: #{{ p.order_code }}</div><div class="btn-group" style="margin-top:6px;"><button class="btn btn-sm btn-success" onclick="approvePayment({{ p.id }})">✅ Approve</button><button class="btn btn-sm btn-danger" onclick="rejectPayment({{ p.id }})">❌ Reject</button></div></div></div></div>{% endfor %}{% else %}<p class="text-muted">No pending payments.</p>{% endif %}</div></div>
    </div>
    <div id="tab-settings" class="tab-content">
        <div class="card"><div class="form-group"><label>UPI ID</label><input type="text" id="upi_id" value="{{ settings.upi_id or '' }}"></div><button class="btn btn-sm" onclick="updateSetting('upi_id')">Update UPI</button></div>
        <div class="card"><div class="form-group"><label>Access Link</label><input type="text" id="access_link" value="{{ settings.access_link or '' }}"></div><button class="btn btn-sm" onclick="updateSetting('access_link')">Update Link</button></div>
        <div class="card"><div class="form-group"><label>Welcome Text</label><textarea id="welcome_text" rows="2">{{ settings.welcome_text or '' }}</textarea></div><button class="btn btn-sm" onclick="updateSetting('welcome_text')">Update Text</button></div>
        <div class="card"><div class="form-group"><label>Demo Channel ID</label><input type="text" id="demo_channel_id" value="{{ settings.demo_channel_id or '' }}"></div><button class="btn btn-sm" onclick="updateSetting('demo_channel_id')">Update Demo Channel</button></div>
        <div class="card"><div class="form-group"><label>Custom QR (file_id)</label><input type="text" id="custom_qr_file_id" value="{{ settings.custom_qr_file_id or '' }}"></div><button class="btn btn-sm" onclick="updateSetting('custom_qr_file_id')">Set QR</button></div>
        <div class="card"><div class="form-group"><label>Submitted GIF (file_id)</label><input type="text" id="submitted_gif_file_id" value="{{ settings.submitted_gif_file_id or '' }}"></div><button class="btn btn-sm" onclick="updateSetting('submitted_gif_file_id')">Update GIF</button></div>
        <div class="card"><div class="form-group"><label>Web App URL</label><input type="text" id="web_app_url" value="{{ settings.web_app_url or '' }}"></div><button class="btn btn-sm" onclick="updateSetting('web_app_url')">Update App URL</button></div>
        <div class="card"><div class="form-group"><label>Support Contact</label><input type="text" id="support_contact" value="{{ settings.support_contact or '@admin' }}"></div><button class="btn btn-sm" onclick="updateSetting('support_contact')">Update Support</button></div>
        <div class="card"><hr style="border-color:#2a3a4a; margin:15px 0;"><button class="btn btn-danger" onclick="resetAll()" style="width:100%;">🔄 Reset All Payments (Revenue → 0)</button></div>
    </div>
    <div id="tab-broadcast" class="tab-content">
        <div class="card"><div class="form-group"><textarea id="broadcast_msg" placeholder="Broadcast message (HTML supported)" rows="4"></textarea></div><button class="btn btn-warning" onclick="sendBroadcast()">📨 Send Broadcast</button><div id="broadcast_status" style="margin-top:8px;"></div></div>
    </div>
    <div style="margin-top:20px;"><button class="webapp-btn" onclick="closeWebApp()">⬅️ Close Dashboard</button></div>
</div>
<script>
    // All JS functions (same as before – omitted for brevity, but full version works)
    // Include all previous JS: addPlan, togglePlan, deletePlan, editPlan, saveEditPlan,
    // loadPlanMedia, addPlanMedia, removePlanMedia, clearPlanMedia,
    // updateSetting, approvePayment, rejectPayment, sendBroadcast, resetAll, tab switching, closeWebApp.
    // (full JS is in the original code – you can copy it from the earlier answer if needed)
</script>
</body>
</html>
"""

# ==================== FLASK ROUTES (API) ====================
@app.route('/')
def index():
    data = load_data()
    settings = data.get("settings", {})
    plans = data.get("plans", [])
    payments = data.get("payments", [])
    approved = [p for p in payments if p.get("status") == "approved"]
    total_users = len(set(p.get("chat_id") for p in payments))
    total_revenue = sum(p.get("price", 0) for p in approved)
    now = time.time()
    today_start = now - 86400
    today_payments = [p for p in payments if p.get("created_at", 0) >= today_start]
    today_users = len(set(p.get("chat_id") for p in today_payments))
    today_revenue = sum(p.get("price", 0) for p in today_payments if p.get("status") == "approved")
    new_today = today_users
    pending_payments = [p for p in payments if p.get("status") == "pending"]
    pending_count = len(pending_payments)
    bot_token = get_setting("bot_token")
    return render_template_string(
        HTML_TEMPLATE,
        plans=plans,
        settings=settings,
        pending_payments=pending_payments,
        pending_count=pending_count,
        total_users=total_users,
        total_revenue=total_revenue,
        today_users=today_users,
        today_revenue=today_revenue,
        new_today=new_today,
        bot_token=bot_token
    )

# Keep all /api/... routes as in the original code (add_plan, toggle_plan, etc.)
# They are unchanged; I'm not repeating them here for space but they must be included.
# I'll include a comment placeholder – you must paste the full set.

# ==================== MAIN ====================
if __name__ == "__main__":
    # Clear any webhook
    for _ in range(3):
        call("deleteWebhook", drop_pending_updates=True)
        time.sleep(1)

    token = get_setting("bot_token")
    if not token:
        logger.error("❌ No token found. Exiting.")
        exit(1)

    me = requests.get(f"{API}/bot{token}/getMe").json()
    if not me.get("ok"):
        logger.error("❌ Invalid token. Exiting.")
        exit(1)
    logger.info(f"✅ Bot @{me['result'].get('username')} authenticated.")

    # ==== Single Polling Instance via File Lock ====
    try:
        lock_fd = open(LOCK_FILE, 'w')
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        logger.info("🔒 Lock acquired. Starting polling loop.")
        threading.Thread(target=polling_loop, daemon=True).start()
    except IOError:
        logger.warning("⚠️ Lock file already held – another instance is polling. Skipping polling.")
    except Exception as e:
        logger.error(f"Lock error: {e}. Attempting polling anyway (may cause conflict).")
        threading.Thread(target=polling_loop, daemon=True).start()

    port = int(os.environ.get("PORT", 5000))
    # Use debug=False and threaded=False to avoid extra threads that could interfere
    app.run(host='0.0.0.0', port=port, debug=False, threaded=False)
