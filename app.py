import os, hmac, logging, requests
from flask import Flask, request, jsonify, render_template, abort
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bmt")
BOT_TOKEN = os.environ["BOT_TOKEN"]
WEB_URL = os.environ["WEB_URL"].rstrip("/")
SECRET_KEY = os.environ["SECRET_KEY"]
WEBHOOK_SECRET = os.environ["WEBHOOK_SECRET"]
ADMIN_IDS = {x.strip() for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()}
MAX_MB = int(os.getenv("MAX_UPLOAD_MB", "45"))
MAX_BYTES = MAX_MB * 1024 * 1024
API = f"https://api.telegram.org/bot{BOT_TOKEN}"
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_BYTES
signer = URLSafeTimedSerializer(SECRET_KEY, salt="bmt-cloud-cam-v1")

def tg(method, data=None, files=None, timeout=180):
    r = requests.post(f"{API}/{method}", data=data or {}, files=files, timeout=timeout)
    r.raise_for_status()
    result = r.json()
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram API error"))
    return result["result"]

def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def keyboard():
    return {"inline_keyboard": [
        [{"text":"🎥 Create Video Link","callback_data":"create"}],
        [{"text":"☁️ My Cloud","callback_data":"cloud"},{"text":"👤 My Profile","callback_data":"profile"}],
        [{"text":"🔐 Privacy & Security","callback_data":"privacy"}],
        [{"text":"❓ Help & Support","callback_data":"help"}]
    ]}

def link_for(user):
    token = signer.dumps({"uid": int(user["id"]), "nonce": os.urandom(16).hex()})
    return f"{WEB_URL}/record/{token}"

def handle_update(update):
    msg = update.get("message")
    if msg:
        chat = msg["chat"]["id"]
        user = msg.get("from", {})
        text = msg.get("text", "").strip()
        if text.startswith("/start"):
            tg("sendMessage", {"chat_id":chat,"text":
                "☁️ <b>BMT CLOUD CAM — ELITE</b>\\n━━━━━━━━━━━━━━━━━━\\n"
                f"Welcome, {esc(user.get('first_name','there'))}!\\n\\n"
                "Create a private camera link and receive your finished recording in this Telegram chat.\\n\\n"
                "🔐 Links expire after 1 hour.\\n📦 Your files are delivered here.",
                "parse_mode":"HTML","reply_markup":__import__("json").dumps(keyboard())})
        elif text.startswith("/help"):
            tg("sendMessage", {"chat_id":chat,"text":
                "Create Video Link → open link → allow camera → Start → Finish & Upload. "
                "Keep the page open until upload completes. Never share your private link."})
        elif text.startswith("/id"):
            tg("sendMessage", {"chat_id":chat,"text":f"Your Telegram ID: {user.get('id')}"})
        elif text.startswith("/stats"):
            if str(user.get("id")) not in ADMIN_IDS:
                tg("sendMessage", {"chat_id":chat,"text":"Not authorized."})
            else:
                tg("sendMessage", {"chat_id":chat,"text":
                    "BMT CLOUD CAM is online. This stateless edition does not retain usage counters."})

    cb = update.get("callback_query")
    if cb:
        user = cb.get("from", {})
        chat = cb["message"]["chat"]["id"]
        action = cb.get("data", "")
        tg("answerCallbackQuery", {"callback_query_id":cb["id"]})
        if action == "create":
            link = link_for(user)
            tg("sendMessage", {"chat_id":chat,"text":
                "🎥 <b>Your private recording link</b>\\n\\n" + link +
                "\\n\\n⏳ Expires in 1 hour.\\n🔐 Do not share it.\\n"
                "Camera starts only after permission and your Start action.",
                "parse_mode":"HTML",
                "reply_markup":__import__("json").dumps({"inline_keyboard":[[{"text":"🌐 Open Camera","url":link}]]})})
        elif action == "cloud":
            tg("sendMessage", {"chat_id":chat,"text":
                "☁️ <b>My Cloud</b>\\nYour completed files are delivered to this private Telegram chat. "
                "Use Telegram chat search or the Media/Files tab to find them. This Free edition has no separate video catalogue.",
                "parse_mode":"HTML"})
        elif action == "profile":
            tg("sendMessage", {"chat_id":chat,"text":
                "👤 <b>Your Profile</b>\\n"
                f"Name: {esc(user.get('first_name','Unknown'))}\\n"
                f"Username: @{esc(user.get('username','not set'))}\\n"
                f"Telegram ID: <code>{user.get('id')}</code>",
                "parse_mode":"HTML"})
        elif action == "privacy":
            tg("sendMessage", {"chat_id":chat,"text":
                "🔐 <b>Privacy & Security</b>\\n• Signed links belong to the requesting Telegram account.\\n"
                "• Links expire after 1 hour.\\n• Camera requires browser permission.\\n"
                "• Recording is visible and requires Start.\\n• Finished files go to the link owner's chat.\\n"
                "• Never forward private links.","parse_mode":"HTML"})
        elif action == "help":
            tg("sendMessage", {"chat_id":chat,"text":
                "Tap Create Video Link, open it, allow camera, press Start, then Finish & Upload. "
                "Keep the page open until the upload completes."})

@app.get("/")
def home():
    return render_template("index.html")

@app.get("/health")
def health():
    return jsonify(status="ok", service="BMT CLOUD CAM ELITE")

@app.get("/record/<token>")
def record(token):
    try:
        signer.loads(token, max_age=3600)
    except SignatureExpired:
        abort(403, "Link expired. Create a new one from the bot.")
    except BadSignature:
        abort(403, "Invalid private link.")
    return render_template("camera.html", token=token, max_mb=MAX_MB)

@app.post("/api/upload/<token>")
def upload(token):
    try:
        payload = signer.loads(token, max_age=3600)
    except (SignatureExpired, BadSignature):
        return jsonify(error="Invalid or expired link. Create a new one."), 403
    if "video" not in request.files:
        return jsonify(error="No video file received."), 400
    f = request.files["video"]
    mime = f.mimetype or "application/octet-stream"
    if not (mime.startswith("video/") or mime == "application/octet-stream"):
        return jsonify(error="Only video files are accepted."), 415
    f.stream.seek(0, 2)
    size = f.stream.tell()
    f.stream.seek(0)
    if size <= 0 or size > MAX_BYTES:
        return jsonify(error=f"Maximum upload size is {MAX_MB} MB."), 413
    is_mp4 = "mp4" in mime
    method, field = ("sendVideo","video") if is_mp4 else ("sendDocument","document")
    filename = "bmt-recording.mp4" if is_mp4 else "bmt-recording.webm"
    try:
        tg(method, {"chat_id":payload["uid"],"caption":"☁️ BMT CLOUD CAM — Your private recording is ready."},
           files={field:(filename,f.stream,mime)})
    except Exception:
        log.exception("Telegram upload failed")
        return jsonify(error="Telegram upload failed. Try a shorter recording."), 502
    return jsonify(ok=True, message="Video delivered to your Telegram chat.")

@app.post("/telegram-webhook")
def webhook():
    supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not hmac.compare_digest(supplied, WEBHOOK_SECRET):
        abort(403)
    try:
        handle_update(request.get_json(silent=True) or {})
    except Exception:
        log.exception("Webhook handler error")
    return jsonify(ok=True)

@app.get("/setup-webhook/<secret>")
def setup_webhook(secret):
    if not hmac.compare_digest(secret, WEBHOOK_SECRET):
        abort(403)
    url = f"{WEB_URL}/telegram-webhook"
    result = tg("setWebhook", {"url":url,"secret_token":WEBHOOK_SECRET,
                              "allowed_updates":'["message","callback_query"]'})
    return jsonify(ok=True, webhook=url, result=result)

@app.errorhandler(413)
def too_large(_):
    return jsonify(error=f"Upload exceeds {MAX_MB} MB."), 413
