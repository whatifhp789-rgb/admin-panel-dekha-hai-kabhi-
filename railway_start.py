# railway_start.py – FINAL DIAGNOSTIC VERSION

import os
import json
import time
import random
import threading
import requests
import logging
import sys
import fcntl
import uuid
import socket
from flask import Flask, request, render_template_string, jsonify

# ==================== CONFIG ====================
BOT_TOKEN = "8802826213:AAHyxY9oj3uDmUivX9vr9qR62c2_XAXAiz8"  # REPLACE
OWNER_IDS = [8754004223]  # REPLACE
DATA_FILE = "data.json"
LOCK_FILE = "polling.lock"
PROCESSED_LOCK_FILE = "processed.lock"
API = "https://api.telegram.org"

# Generate a unique instance ID for this process
INSTANCE_ID = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - INST:%(instance)s - PID:%(process)d - THREAD:%(thread)d - %(levelname)s - %(message)s',
    defaults={'instance': INSTANCE_ID}
)
logger = logging.getLogger(__name__)
# Add instance to all logs
logger.info(f"🚀 STARTUP INSTANCE_ID={INSTANCE_ID} PID={os.getpid()} PPID={os.getppid()} HOSTNAME={socket.gethostname()}")

app = Flask(__name__)

# In‑memory processed cache (per process) with lock
_processed_cache = set()
_cache_lock = threading.Lock()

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

# Atomic update of processed_updates
def add_processed_update_atomic(update_id):
    with open(PROCESSED_LOCK_FILE, 'a') as lock_f:
        fcntl.flock(lock_f, fcntl.LOCK_EX)
        d = load_data()
        processed = d.get("processed_updates", [])
        if update_id not in processed:
            processed.append(update_id)
            if len(processed) > 1000:
                processed = processed[-500:]
            d["processed_updates"] = processed
            save_data(d)
        fcntl.flock(lock_f, fcntl.LOCK_UN)

def is_update_processed(update_id):
    # Check memory cache first
    with _cache_lock:
        if update_id in _processed_cache:
            return True
    # Check persistent storage with shared lock
    with open(PROCESSED_LOCK_FILE, 'a') as lock_f:
        fcntl.flock(lock_f, fcntl.LOCK_SH)
        d = load_data()
        processed = d.get("processed_updates", [])
        fcntl.flock(lock_f, fcntl.LOCK_UN)
        if update_id in processed:
            with _cache_lock:
                _processed_cache.add(update_id)
            return True
    return False

def mark_update_processed(update_id):
    with _cache_lock:
        _processed_cache.add(update_id)
    add_processed_update_atomic(update_id)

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

# ==================== OFFSET HELPERS ====================
def get_offset():
    d = load_data()
    return d.get("offset", 0)

def set_offset(val):
    d = load_data()
    d["offset"] = val
    save_data(d)

# ==================== TELEGRAM HELPERS (with logging) ====================
def call(method, **payload):
    token = get_setting("bot_token")
    try:
        res = requests.post(f"{API}/bot{token}/{method}", json=payload, timeout=30)
        logger.info(f"📤 TELEGRAM API CALL {method} -> ok={res.json().get('ok')}")
        return res.json()
    except Exception as e:
        logger.error(f"call error: {e}")
        return {"ok": False}

def send(chat_id, text, keyboard=None):
    args = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if keyboard:
        args["reply_markup"] = keyboard
    logger.info(f"📤 SEND MESSAGE chat={chat_id} text='{text[:30]}...'")
    return call("sendMessage", **args)

def send_photo(chat_id, file_id, caption="", keyboard=None):
    args = {"chat_id": chat_id, "photo": file_id, "caption": caption[:1024], "parse_mode": "HTML"}
    if keyboard:
        args["reply_markup"] = keyboard
    logger.info(f"📤 SEND PHOTO chat={chat_id}")
    return call("sendPhoto", **args)

def send_video(chat_id, file_id, caption="", keyboard=None):
    args = {"chat_id": chat_id, "video": file_id, "caption": caption[:1024], "parse_mode": "HTML"}
    if keyboard:
        args["reply_markup"] = keyboard
    logger.info(f"📤 SEND VIDEO chat={chat_id}")
    return call("sendVideo", **args)

def send_animation(chat_id, file_id, caption="", keyboard=None):
    args = {"chat_id": chat_id, "animation": file_id, "caption": caption[:1024], "parse_mode": "HTML"}
    if keyboard:
        args["reply_markup"] = keyboard
    logger.info(f"📤 SEND ANIMATION chat={chat_id}")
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
        logger.info(f"📤 SEND MEDIA GROUP chat={chat_id} count={len(items)}")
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

# ==================== BOT HANDLERS ====================
def process_start(update_id, chat_id):
    exec_id = str(uuid.uuid4())[:8]
    logger.info(f"🚀 [START HANDLER ENTER] exec={exec_id} update_id={update_id} chat={chat_id} PID={os.getpid()} THREAD={threading.get_ident()}")
    try:
        items = media_list("welcome")
        welcome_text = get_setting("welcome_text") or "🔥 Welcome to Sanju Store!"
        logger.info(f"📝 [WELCOME ENTER] exec={exec_id}")
        if items:
            logger.info(f"📤 [SEND MEDIA GROUP] exec={exec_id}")
            send_media_group(chat_id, items, caption=welcome_text)
        else:
            logger.info(f"📤 [SEND TEXT] exec={exec_id}")
            send(chat_id, welcome_text)
        logger.info(f"📤 [SEND KEYBOARD] exec={exec_id}")
        send(chat_id, "Choose a plan 👇", start_keyboard())
        logger.info(f"✅ [WELCOME EXIT] exec={exec_id}")
    except Exception as e:
        logger.error(f"❌ [START EXCEPTION] exec={exec_id} error={e}", exc_info=True)
        # Do NOT re-raise to avoid Telegram retry.
    logger.info(f"✅ [START HANDLER EXIT] exec={exec_id} update_id={update_id}")

def handle_other_message(msg):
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

    logger.info(f"📩 MSG: chat={chat_id}, user={frm.get('username')}, text='{text[:50]}', kind={kind}")

    # ---- /getid ----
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

    # ---- Admin welcome commands ----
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

    # ---- /admin ----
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

    # ---- /demo ----
    if text.startswith("/demo"):
        demo_channel = get_setting("demo_channel_id")
        if not demo_channel:
            send(chat_id, "❌ Demo not available.")
            return
        link = generate_invite_link(demo_channel, member_limit=1)
        send(chat_id, f"🎁 Demo link:\n{link}" if link else "❌ Failed to generate link")
        return

    # ---- /status ----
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

    # ---- /support ----
    if text.startswith("/support"):
        support = get_setting("support_contact") or "Contact support: @admin"
        send(chat_id, f"📞 {support}")
        return

    # ---- Payment Screenshot ----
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

# ==================== POLLING LOOP ====================
def polling_loop():
    token = get_setting("bot_token")
    offset = get_offset()
    logger.info(f"🔄 Polling loop started (PID={os.getpid()}, offset={offset}, THREAD={threading.get_ident()})")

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
                    chat_id = upd.get("message", {}).get("chat", {}).get("id") if "message" in upd else None
                    text = upd.get("message", {}).get("text") if "message" in upd else "callback"
                    logger.info(f"📥 [UPDATE RECEIVED] update_id={update_id} chat={chat_id} text='{text}' PID={os.getpid()} THREAD={threading.get_ident()}")

                    # ---- Idempotency check ----
                    if is_update_processed(update_id):
                        logger.info(f"⏩ [SKIP] update_id={update_id} already processed")
                        continue

                    # ---- Mark as processed atomically ----
                    mark_update_processed(update_id)
                    logger.info(f"✅ [MARKED] update_id={update_id} as processed")

                    # ---- Process ----
                    try:
                        if "message" in upd:
                            msg = upd["message"]
                            msg_text = msg.get("text") or ""
                            if msg_text.startswith("/start"):
                                process_start(update_id, chat_id)
                            else:
                                handle_other_message(msg)
                        elif "callback_query" in upd:
                            handle_callback(upd["callback_query"])
                    except Exception as e:
                        logger.error(f"❌ [ERROR] update_id={update_id} - {e}", exc_info=True)
                        # Do NOT re-raise to avoid retry.

                # Update offset after batch
                if res.get("result"):
                    latest = res["result"][-1]["update_id"]
                    if latest >= offset:
                        offset = latest + 1
                        set_offset(offset)
                        logger.info(f"🔄 Offset updated to {offset}")
            else:
                logger.error(f"Polling error: {res}")
                time.sleep(5)
        except Exception as e:
            logger.error(f"Poll exception: {e}")
            time.sleep(5)

# ==================== FLASK ROUTES (Admin Panel + API) ====================
# [Placeholder – you must paste your existing Flask routes here]
# They remain unchanged; the logging above will also apply to them.

# ==================== MAIN ====================
if __name__ == "__main__":
    logger.info(f"🚀 MAIN START - INSTANCE_ID={INSTANCE_ID} PID={os.getpid()} PPID={os.getppid()} HOSTNAME={socket.gethostname()}")

    # Clear webhook
    for _ in range(3):
        call("deleteWebhook", drop_pending_updates=True)
        time.sleep(1)

    token = get_setting("bot_token")
    if not token:
        logger.error("❌ No token found. Exiting.")
        sys.exit(1)

    me = requests.get(f"{API}/bot{token}/getMe").json()
    if not me.get("ok"):
        logger.error("❌ Invalid token. Exiting.")
        sys.exit(1)
    logger.info(f"✅ Bot @{me['result'].get('username')} authenticated.")

    # Single polling instance per container (file lock)
    try:
        lock_fd = open(LOCK_FILE, 'w')
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        logger.info("🔒 Lock acquired. Starting polling loop.")
        threading.Thread(target=polling_loop, daemon=True).start()
    except IOError:
        logger.warning("⚠️ Lock file already held – another polling instance in this container. Skipping.")
    except Exception as e:
        logger.error(f"Lock error: {e}. Attempting polling anyway.")
        threading.Thread(target=polling_loop, daemon=True).start()

    port = int(os.environ.get("PORT", 5000))
    # Use debug=False, threaded=False to avoid extra threads
    app.run(host='0.0.0.0', port=port, debug=False, threaded=False)
