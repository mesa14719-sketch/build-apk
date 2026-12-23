# language: Python 3.11+, file: bot.py
# مدير Userbot — النسخة النهائية المُصلحة
# pip install "python-telegram-bot[job-queue]==21.0" telethon==1.36.0 requests

import os, json, asyncio, html, logging, shutil, sqlite3
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes)
from telethon import TelegramClient, events, functions, types
from telethon.tl.custom import Button
from telethon.errors import (SessionPasswordNeededError, PhoneCodeInvalidError,
    PhoneCodeExpiredError, ApiIdInvalidError, UserNotParticipantError, FloodWaitError)
from telethon.tl.functions.contacts import BlockRequest, UnblockRequest
from telethon.tl.functions.channels import GetParticipantRequest

from ai_bot import (AIManager, AI_FOOTER, PROVIDERS,
    add_api_key, remove_api_key, set_active_provider, set_model,
    list_providers, test_api_key, load_config, get_provider_model_name)

logging.basicConfig(level=logging.INFO,
    format='%(asctime)s | %(levelname)-7s | %(name)-20s | %(message)s',
    handlers=[logging.FileHandler('bot.log', encoding='utf-8'), logging.StreamHandler()])
for lg in ('telethon','telegram','httpx'): logging.getLogger(lg).setLevel(logging.WARNING)
log = logging.getLogger("MANAGER")

# ============ CONFIG ============
TOKEN    = os.getenv("BOT_TOKEN", "8940054086:AAFt32zVXJBOx6apccWDPIUqup1q4kMDkwM")
OWNER_ID = int(os.getenv("OWNER_ID", "7757241009"))
LOCAL_TZ = ZoneInfo("Africa/Algiers")
SESSIONS_DIR = Path("userbots"); SESSIONS_DIR.mkdir(exist_ok=True)
REPLIES_DIR  = Path("replies_media"); REPLIES_DIR.mkdir(exist_ok=True)
MSG_DB = Path("messages.db"); DATA_FILE = "userbots.json"
HEALTH_INTERVAL=300; MAX_RESTART=3; CLOCK_FAIL_MAX=5; HANDLER_TIMEOUT=60

FONT = {"0":"𝟶","1":"𝟷","2":"𝟸","3":"𝟹","4":"𝟺","5":"𝟻","6":"𝟼","7":"𝟽","8":"𝟾","9":"𝟿",":":":"," ":" "}
def decorate_time(t): return "".join(FONT.get(c, c) for c in t)
def get_local_time_str():
    n = datetime.now(LOCAL_TZ); h = n.hour % 12 or 12
    return f"{h}:{n.minute:02d}"

def _is_just_time(text):
    if not text: return True
    c = text
    for ch in "𝟶𝟷𝟸𝟹𝟺𝟻𝟼𝟽𝟾𝟿0123456789: :": c = c.replace(ch, "")
    return c.strip() == ""

# ============ SQLITE ============
def init_db():
    conn = sqlite3.connect(str(MSG_DB)); c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT, msg_id INTEGER,
        user_id INTEGER, chat_id INTEGER, text TEXT, sender_name TEXT, username TEXT,
        received_at TEXT, deleted_at TEXT, edited_at TEXT, new_text TEXT)""")
    c.execute("CREATE INDEX IF NOT EXISTS idx_m ON messages(account_id,msg_id,chat_id)")
    conn.commit(); conn.close()
init_db()

def db_save(aid,mid,uid,cid,text,name,un):
    try:
        conn=sqlite3.connect(str(MSG_DB)); c=conn.cursor()
        c.execute("INSERT INTO messages (account_id,msg_id,user_id,chat_id,text,sender_name,username,received_at) VALUES (?,?,?,?,?,?,?,?)",
            (aid,mid,uid,cid,text,name,un,datetime.now().isoformat()))
        conn.commit(); conn.close()
    except Exception as e: log.error(f"db_save:{e}")

def db_get(aid,mid,cid=None):
    try:
        conn=sqlite3.connect(str(MSG_DB)); c=conn.cursor()
        if cid: c.execute("SELECT * FROM messages WHERE account_id=? AND msg_id=? AND chat_id=? AND deleted_at IS NULL ORDER BY id DESC LIMIT 1",(aid,mid,cid))
        else: c.execute("SELECT * FROM messages WHERE account_id=? AND msg_id=? AND deleted_at IS NULL ORDER BY id DESC LIMIT 1",(aid,mid))
        r=c.fetchone(); conn.close()
        if r: return {"msg_id":r[2],"user_id":r[3],"chat_id":r[4],"text":r[5],"sender_name":r[6],"username":r[7],"received_at":r[8]}
    except Exception as e: log.error(f"db_get:{e}")
    return None

def db_mark_del(aid,mid):
    try:
        conn=sqlite3.connect(str(MSG_DB)); c=conn.cursor()
        c.execute("UPDATE messages SET deleted_at=? WHERE account_id=? AND msg_id=? AND deleted_at IS NULL",
            (datetime.now().isoformat(),aid,mid))
        conn.commit(); conn.close()
    except: pass

def db_mark_edit(aid,mid,cid,new):
    try:
        conn=sqlite3.connect(str(MSG_DB)); c=conn.cursor()
        c.execute("UPDATE messages SET edited_at=?, new_text=? WHERE account_id=? AND msg_id=? AND chat_id=? AND edited_at IS NULL",
            (datetime.now().isoformat(),new,aid,mid,cid))
        conn.commit(); conn.close()
    except: pass

# ============ STORAGE ============
def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE,"r",encoding="utf-8") as f: return json.load(f)
        except: pass
    return {"accounts": {}}

def save_data():
    try:
        with open(DATA_FILE,"w",encoding="utf-8") as f: json.dump(data,f,ensure_ascii=False,indent=2)
    except: pass

def _f_replied(a):  return f"replied_{a}.json"
def _f_blocked(a):  return f"blocked_{a}.json"
def _f_muted(a):    return f"muted_{a}.json"
def _f_reply(a):    return f"reply_{a}.json"
def _f_keywords(a): return f"keywords_{a}.json"
def _f_banned(a):   return f"banned_words_{a}.json"
def _f_settings(a): return f"settings_{a}.json"
def _f_bcmedia(a):  return f"bc_media_{a}.json"

def _lset(p):
    if os.path.exists(p):
        try:
            with open(p,"r",encoding="utf-8") as f: return set(json.load(f).get("users",[]))
        except: pass
    return set()

def _sset(p,s):
    try:
        with open(p,"w",encoding="utf-8") as f: json.dump({"users":list(s)},f)
    except: pass

def _ljson(p, default=None):
    if default is None: default = {}
    if os.path.exists(p):
        try:
            with open(p,"r",encoding="utf-8") as f: return json.load(f)
        except: pass
    return default

def _sjson(p, o):
    try:
        with open(p,"w",encoding="utf-8") as f: json.dump(o,f,ensure_ascii=False,indent=2)
    except: pass

# ============ STATE ============
data             = load_data()
active_clients   = {}; active_tasks = {}
clock_tasks      = {}; destroy_tasks = {}
add_state        = {}; phone_codes = {}
reply_state      = {}; keyword_replies = {}
banned_words     = {}; account_settings = {}
replied_users    = {}; blocked_users = {}
muted_users      = {}; ai_managers = {}
app_instance     = None

# ============ HELPERS ============
def is_owner(u): return u == OWNER_ID
def esc(s): return html.escape(str(s or ""))
def account_key(a,p): return f"{a}_{p.replace('+','').replace(' ','')}"

def get_settings(aid):
    if aid not in account_settings: account_settings[aid] = _ljson(_f_settings(aid), {})
    s = account_settings[aid]
    defaults = {"lock":False,"auto_reply":True,"clock":False,"ai":False,
        "clock_time_first":True,"clock_original_name":"",
        "anti_delete":False,"anti_edit":False,
        "afk":False,"afk_reason":"","afk_since":"",
        "force_sub_enabled":False,"force_sub_channel":"",
        "auto_destroy":False,"destroy_interval_hours":24}
    for k,v in defaults.items(): s.setdefault(k,v)
    return s

def save_settings(aid): _sjson(_f_settings(aid), get_settings(aid))
def get_ai_manager(aid):
    if aid not in ai_managers: ai_managers[aid] = AIManager()
    return ai_managers[aid]

def load_account_data(aid):
    replied_users[aid] = _lset(_f_replied(aid))
    blocked_users[aid] = _lset(_f_blocked(aid))
    muted_users[aid]   = _lset(_f_muted(aid))
    reply_state[aid]   = _ljson(_f_reply(aid), {"default":{"type":"text","text":"أهلاً {name} 👋"}})
    if isinstance(reply_state[aid].get("default"), str):
        reply_state[aid]["default"] = {"type":"text","text":reply_state[aid]["default"]}
    keyword_replies[aid] = _ljson(_f_keywords(aid), {})
    for k,v in list(keyword_replies[aid].items()):
        if isinstance(v, str): keyword_replies[aid][k] = {"type":"text","text":v}
    banned_words[aid] = _ljson(_f_banned(aid), [])
    get_settings(aid)

def media_dir(aid):
    d = REPLIES_DIR / aid; d.mkdir(parents=True, exist_ok=True); return d

async def safe_edit(q, text, parse_mode="HTML", reply_markup=None):
    try: await q.edit_message_text(text, parse_mode=parse_mode, reply_markup=reply_markup)
    except Exception as e:
        if "message is not modified" not in str(e).lower(): log.debug(f"edit:{e}")

async def safe_answer(q, text=None, alert=False):
    """إجابة آمنة — لا تُسقط البوت"""
    try:
        if text: await q.answer(text, show_alert=alert)
        else: await q.answer()
    except Exception: pass

async def notify_admin(text):
    try:
        if app_instance: await app_instance.bot.send_message(chat_id=OWNER_ID, text=text, parse_mode="HTML")
    except Exception as e: log.warning(f"notify:{e}")

# ============ CLOCK ============
async def clock_loop(aid):
    failures = 0
    while aid in active_clients:
        s = get_settings(aid)
        if not s.get("clock"): break
        client = active_clients.get(aid)
        if not client or not client.is_connected(): break
        try:
            current_time = decorate_time(get_local_time_str())
            original = s.get("clock_original_name", "")
            if not original or _is_just_time(original):
                try:
                    me = await client.get_me()
                    real = me.first_name or ""
                    if not _is_just_time(real):
                        original = real
                        s["clock_original_name"] = original
                        save_settings(aid)
                        log.info(f"[{aid}] saved real name: '{original}'")
                    else: original = ""
                except Exception: original = ""
            if s.get("clock_time_first", True):
                first, last = current_time, (original or "")
            else:
                first, last = (original or current_time), (current_time if original else "")
            await asyncio.wait_for(
                client(functions.account.UpdateProfileRequest(
                    first_name=first[:64], last_name=(last or "")[:64])), timeout=15)
            failures = 0
            log.info(f"[{aid}] clock: '{first}' | '{last}'")
        except asyncio.CancelledError: raise
        except Exception as e:
            failures += 1
            log.warning(f"[{aid}] clock err ({failures}): {e}")
            if failures >= CLOCK_FAIL_MAX:
                s["clock"] = False; save_settings(aid); break
        try: await asyncio.sleep(60)
        except asyncio.CancelledError: raise

def start_clock(aid):
    stop_clock(aid)
    if aid in active_clients and get_settings(aid).get("clock"):
        clock_tasks[aid] = asyncio.create_task(clock_loop(aid))

def stop_clock(aid):
    t = clock_tasks.pop(aid, None)
    if t and not t.done(): t.cancel()

# ============ DESTROY ============
async def destroy_loop(aid):
    while aid in active_clients:
        s = get_settings(aid)
        if not s.get("auto_destroy"): break
        try: await asyncio.sleep(s.get("destroy_interval_hours",24) * 3600)
        except asyncio.CancelledError: return
        n = await do_destroy_all(aid)
        log.info(f"[{aid}] auto-destroy: {n}")
        await notify_admin(f"🗑 تدمير تلقائي\nحساب: <code>{aid}</code>\nمحذوف: {n}")

def start_destroy(aid):
    stop_destroy(aid)
    if aid in active_clients and get_settings(aid).get("auto_destroy"):
        destroy_tasks[aid] = asyncio.create_task(destroy_loop(aid))

def stop_destroy(aid):
    t = destroy_tasks.pop(aid, None)
    if t and not t.done(): t.cancel()

async def do_destroy_all(aid):
    client = active_clients.get(aid)
    if not client: return 0
    count = 0
    try:
        async for d in client.iter_dialogs():
            if d.is_user and not d.entity.bot and not d.entity.is_self:
                try: await client.delete_dialog(d.id); count += 1; await asyncio.sleep(0.3)
                except FloodWaitError as e: await asyncio.sleep(e.seconds)
                except: pass
    except Exception as e: log.error(f"destroy:{e}")
    return count

# ============ STOP ============
async def stop_userbot(aid):
    stop_clock(aid); stop_destroy(aid)
    task = active_tasks.pop(aid, None)
    if task and not task.done():
        task.cancel()
        try: await asyncio.wait_for(task, timeout=5)
        except: pass
    client = active_clients.pop(aid, None)
    if client:
        try:
            if client.is_connected(): await client.disconnect()
        except: pass
    await asyncio.sleep(0.4)

# ============ SEND REPLY ============
async def send_reply_content(event, content, name="صديقي"):
    if not content: return
    t = content.get("type","text")
    text = (content.get("text") or content.get("caption") or "").replace("{name}", name)
    path = content.get("path")
    try:
        if t in ("photo","video") and path and os.path.exists(path):
            await event.respond(file=path, message=text or None, link_preview=False)
        else: await event.respond(text or "👋", link_preview=False)
    except Exception as e: log.error(f"send_reply:{e}")

# ============ FORCE SUB CHECK ============
async def check_force_sub(client, uid, aid):
    s = get_settings(aid)
    if not s.get("force_sub_enabled") or not s.get("force_sub_channel"): return True
    try:
        await client(GetParticipantRequest(channel=s["force_sub_channel"], participant=uid))
        return True
    except UserNotParticipantError: return False
    except Exception as e:
        log.warning(f"fsub check error: {e}")
        return True

# ============ HANDLER ============
async def _handle_message(client, event, aid):
    if not event.is_private: return
    if event.out: return
    sender_id = event.sender_id
    if not sender_id: return
    try:
        sender = await event.get_sender()
        if sender:
            if getattr(sender, "bot", False): return
            if getattr(sender, "is_self", False): return
    except: pass

    settings = get_settings(aid)
    text = (event.raw_text or "").strip()

    if sender_id in muted_users.get(aid, set()):
        try: await event.delete()
        except: pass
        return
    if settings.get("lock"):
        try: await event.delete()
        except: pass
        return
    for w in banned_words.get(aid, []):
        if text and w.lower() in text.lower():
            try: await event.delete()
            except: pass
            return
    if sender_id in blocked_users.get(aid, set()): return

    if settings.get("anti_delete") or settings.get("anti_edit"):
        try:
            s_name="—"; un="—"
            try:
                sen = await event.get_sender()
                s_name = f"{sen.first_name or ''} {sen.last_name or ''}".strip() or "—"
                un = getattr(sen,"username",None) or "—"
            except: pass
            db_save(aid, event.id, sender_id, event.chat_id, text or "[وسائط]", s_name, un)
        except Exception as e: log.error(f"save:{e}")

    # ============ ✅ اشتراك إجباري — أزرار مضمونة ============
    if settings.get("force_sub_enabled") and settings.get("force_sub_channel"):
        ok = await check_force_sub(client, sender_id, aid)
        if not ok:
            ch = settings.get("force_sub_channel","").strip().lstrip("@").strip()
            url = f"https://t.me/{ch}"
            try:
                buttons = [
                    [Button.url("📢 اشترك في القناة", url)],
                    [Button.inline("✅ تحقق من الاشتراك", data=f"checksub_{sender_id}".encode())]
                ]
                await client.send_message(
                    event.chat_id,
                    f"⚠️ <b>عليك الاشتراك في القناة أولاً</b>\n\n"
                    f"📢 القناة: @{ch}\n\n"
                    f"<b>الخطوات:</b>\n"
                    f"1️⃣ اضغط «📢 اشترك في القناة»\n"
                    f"2️⃣ اشترك في القناة\n"
                    f"3️⃣ ارجع واضغط «✅ تحقق من الاشتراك»",
                    buttons=buttons, parse_mode="HTML", link_preview=False)
                log.info(f"[{aid}] ✅ force sub sent to {sender_id} (@{ch})")
            except Exception as e:
                log.error(f"[{aid}] fsub error: {e}", exc_info=True)
            return

    if settings.get("afk"):
        reason = settings.get("afk_reason","")
        since = settings.get("afk_since","")
        try:
            await event.reply(f"💤 <b>صاحب الحساب غائب</b>\n📝 {esc(reason) or 'غير محدد'}\n⏰ {esc(since)}", parse_mode="HTML")
        except: pass
        return

    if not settings.get("auto_reply", True): return

    name = "صديقي"
    try:
        sen = await event.get_sender()
        if sen and getattr(sen,"first_name",None): name = sen.first_name
    except: pass

    kw_map = keyword_replies.get(aid, {})
    if kw_map and text:
        for kw, content in kw_map.items():
            if kw.lower() in text.lower():
                await send_reply_content(event, content, name)
                return

    if sender_id not in replied_users.get(aid, set()):
        default = reply_state.get(aid,{}).get("default") or {"type":"text","text":"أهلاً {name} 👋"}
        await send_reply_content(event, default, name)
        replied_users.setdefault(aid,set()).add(sender_id)
        _sset(_f_replied(aid), replied_users[aid])

    if settings.get("ai") and text:
        try:
            mgr = get_ai_manager(aid)
            try:
                async with client.action(event.chat_id, 'typing'):
                    ans = await asyncio.to_thread(mgr.reply, sender_id, text)
            except: ans = await asyncio.to_thread(mgr.reply, sender_id, text)
            if not ans or ans.startswith("__FB__"):
                ans = "خلي صاحب الحساب يرد عليك لما يتوفر 🌿"
            if ans.startswith("__FB__"): ans = ans.replace("__FB__","")
            final = ans + AI_FOOTER
            if len(final) > 4000: final = final[:3990] + "…" + AI_FOOTER
            await event.respond(final, link_preview=False)
            log.info(f"[{aid}] AI replied to {sender_id}")
        except Exception as e: log.error(f"[{aid}] AI:{e}")

# ============ OWNER COMMANDS ============
async def handle_owner_cmd(client, event, text, aid):
    parts = text.split(maxsplit=1)
    cmd = parts[0].lower(); arg = parts[1].strip() if len(parts) > 1 else ""
    s = get_settings(aid)
    if cmd == ".help": await event.reply("🆘 .help .ping .info .mute .unmute .afk .unafk .type")
    elif cmd == ".ping":
        import time; start = time.time()
        msg = await event.reply("🏓"); await msg.edit(f"🏓 Pong! {(time.time()-start)*1000:.0f}ms")
    elif cmd == ".afk":
        s["afk"]=True; s["afk_reason"]=arg or "غير محدد"
        s["afk_since"]=datetime.now(LOCAL_TZ).strftime("%Y-%m-%d %H:%M")
        save_settings(aid); await event.reply(f"💤 {s['afk_reason']}")
    elif cmd == ".unafk":
        s["afk"]=False; save_settings(aid); await event.reply("✅")
    elif cmd == ".info":
        if not event.is_reply: return
        r = await event.get_reply_message(); sen = await r.get_sender()
        un = f"@{sen.username}" if sen.username else "—"
        await event.reply(f"👤 {sen.first_name or ''}\n🆔 <code>{sen.id}</code>\n🔗 {un}", parse_mode="HTML")
    elif cmd == ".mute":
        if not event.is_reply: return
        r = await event.get_reply_message(); uid = r.sender_id
        muted_users.setdefault(aid,set()).add(uid); _sset(_f_muted(aid), muted_users[aid])
        await event.reply(f"🔇 {uid}")
    elif cmd == ".unmute":
        if not event.is_reply: return
        r = await event.get_reply_message(); uid = r.sender_id
        muted_users.setdefault(aid,set()).discard(uid); _sset(_f_muted(aid), muted_users[aid])
        await event.reply(f"🔊 {uid}")
    elif cmd == ".type":
        if not arg: return
        msg = await event.reply("‎"); cur = ""
        for ch in arg:
            cur += ch
            try: await msg.edit(cur)
            except: pass
            await asyncio.sleep(0.05)

# ============ RUN USERBOT ============
async def run_userbot(account_id):
    info = data["accounts"].get(account_id)
    if not info: return
    load_account_data(account_id)
    attempt = 0
    while attempt < MAX_RESTART:
        attempt += 1
        client = None
        try:
            client = TelegramClient(str(SESSIONS_DIR / f"{account_id}"),
                info["api_id"], info["api_hash"],
                sequential_updates=True, auto_reconnect=True,
                connection_retries=10, retry_delay=3, request_retries=5,
                timeout=30, flood_sleep_threshold=60, catch_up=False)
            await client.connect()
            if not await client.is_user_authorized(): return
            active_clients[account_id] = client
            if get_settings(account_id).get("clock"): start_clock(account_id)
            if get_settings(account_id).get("auto_destroy"): start_destroy(account_id)

            @client.on(events.NewMessage)
            async def handler(event):
                try: await asyncio.wait_for(_handle_message(client, event, account_id), timeout=HANDLER_TIMEOUT)
                except asyncio.TimeoutError: log.error(f"[{account_id}] timeout")
                except Exception as e: log.error(f"[{account_id}] handler:{e}")

            @client.on(events.MessageDeleted)
            async def on_deleted(event):
                s = get_settings(account_id)
                if not s.get("anti_delete"): return
                for mid in event.deleted_ids:
                    saved = db_get(account_id, mid)
                    if not saved: continue
                    cid = saved.get("chat_id")
                    if cid:
                        try:
                            chat = await client.get_entity(cid)
                            if hasattr(chat, "title"):
                                db_mark_del(account_id, mid); continue
                        except: pass
                    db_mark_del(account_id, mid)
                    await notify_admin(f"<b>🗑 محذوفة (خاص)</b>\n\n👤 {esc(saved['sender_name'])}\n🔗 @{esc(saved['username'])}\n🆔 <code>{saved['user_id']}</code>\n\n<i>{esc(saved['text'][:500])}</i>")

            @client.on(events.MessageEdited)
            async def on_edited(event):
                s = get_settings(account_id)
                if not s.get("anti_edit"): return
                if not event.is_private or event.out: return
                try:
                    sen = await event.get_sender()
                    if not sen or getattr(sen,"bot",False) or getattr(sen,"is_self",False): return
                except: return
                saved = db_get(account_id, event.id, event.chat_id)
                if not saved: return
                new = event.raw_text or ""
                if saved["text"] == new: return
                db_mark_edit(account_id, event.id, event.chat_id, new)
                await notify_admin(f"<b>✏ معدّلة (خاص)</b>\n\n👤 {esc(saved['sender_name'])}\n🆔 <code>{saved['user_id']}</code>\n\n<b>قديماً:</b> <i>{esc(saved['text'][:300])}</i>\n\n<b>جديداً:</b> <i>{esc(new[:300])}</i>")

            @client.on(events.CallbackQuery(pattern=b"checksub_"))
            async def on_check_sub(event):
                try:
                    data_str = event.data.decode() if isinstance(event.data, bytes) else event.data
                    target_id = int(data_str.split("_")[1])
                    log.info(f"[{account_id}] checksub by {event.sender_id} (target={target_id})")
                    if event.sender_id != target_id:
                        await event.answer("❌ هذا الزر ليس لك", alert=True); return
                    s = get_settings(account_id)
                    if not s.get("force_sub_enabled"):
                        await event.answer("✅ الاشتراك غير مطلوب", alert=False); return
                    ok = await check_force_sub(client, event.sender_id, account_id)
                    if ok:
                        await event.answer("✅ تم التحقق! أرسل رسالتك الآن.", alert=True)
                        try: await event.delete()
                        except: pass
                        log.info(f"[{account_id}] user {event.sender_id} verified ✅")
                    else:
                        ch = s.get("force_sub_channel","").strip().lstrip("@").strip()
                        await event.answer(f"❌ لم تشترك بعد! اشترك في @{ch} ثم اضغط تحقق.", alert=True)
                except Exception as e:
                    log.error(f"check_sub:{e}")
                    try: await event.answer("❌ خطأ", alert=True)
                    except: pass

            @client.on(events.NewMessage(outgoing=True))
            async def on_owner(event):
                t = (event.raw_text or "").strip()
                if not t.startswith("."): return
                try: await asyncio.wait_for(handle_owner_cmd(client, event, t, account_id), timeout=30)
                except Exception as e: log.error(f"owner:{e}")

            log.info(f"[{account_id}] running (attempt {attempt})...")
            await client.run_until_disconnected()
        except asyncio.CancelledError: raise
        except Exception as e: log.error(f"[{account_id}] crash:{e}")
        finally:
            stop_clock(account_id); stop_destroy(account_id)
            active_clients.pop(account_id, None)
            if client:
                try:
                    if client.is_connected(): await client.disconnect()
                except: pass
        if attempt < MAX_RESTART:
            log.info(f"[{account_id}] retry {5*attempt}s...")
            await asyncio.sleep(5 * attempt)

# ============ HEALTH ============
async def health_check_loop(app):
    await asyncio.sleep(60)
    while True:
        try:
            await asyncio.sleep(HEALTH_INTERVAL)
            for aid in list(data["accounts"].keys()):
                c = active_clients.get(aid); t = active_tasks.get(aid)
                if not c or not c.is_connected():
                    await stop_userbot(aid); active_tasks[aid] = asyncio.create_task(run_userbot(aid)); continue
                if t and t.done():
                    active_tasks[aid] = asyncio.create_task(run_userbot(aid)); continue
                try: await asyncio.wait_for(c.get_me(), timeout=10)
                except:
                    await stop_userbot(aid); active_tasks[aid] = asyncio.create_task(run_userbot(aid))
            log.info(f"Health OK — {len(active_clients)}/{len(data['accounts'])}")
        except asyncio.CancelledError: raise
        except Exception as e: log.error(f"health:{e}")

# ============ MENUS ============
def main_menu():
    n = len(data["accounts"]); r = len(active_clients)
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"👤 الحساب ({n})", callback_data="hub_account"),
         InlineKeyboardButton(f"⚙️ يعمل {r}", callback_data="main_menu")],
        [InlineKeyboardButton("🔄 تحديث", callback_data="main_menu")]])

def hub_account_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ إضافة", callback_data="add_account"),
         InlineKeyboardButton("📋 عرض", callback_data="list_accounts"),
         InlineKeyboardButton("🗑 حذف", callback_data="delete_pick")],
        [InlineKeyboardButton("↩️ رجوع", callback_data="main_menu")]])

def account_sections_menu(aid):
    info = data["accounts"].get(aid, {}); phone = info.get("phone","")
    running = "🟢" if aid in active_clients else "🔴"
    s = get_settings(aid); ai_ic = " 🧠" if s.get("ai") else ""
    fs_ic = " 📢" if s.get("force_sub_enabled") else ""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"{running} {phone}", callback_data="noop")],
        [InlineKeyboardButton("🚫 الحظر", callback_data=f"sec_ban_{aid}"),
         InlineKeyboardButton("🔇 الكتم", callback_data=f"sec_mute_{aid}"),
         InlineKeyboardButton("⛔ ممنوع", callback_data=f"sec_words_{aid}")],
        [InlineKeyboardButton("💬 الردود", callback_data=f"sec_reply_{aid}"),
         InlineKeyboardButton("🔐 الخاص", callback_data=f"sec_priv_{aid}")],
        [InlineKeyboardButton(f"🧠 الذكاء{ai_ic}", callback_data=f"sec_ai_{aid}"),
         InlineKeyboardButton("🕐 الساعة", callback_data=f"sec_clock_{aid}")],
        [InlineKeyboardButton("🗑 مكافحة الحذف", callback_data=f"sec_antidel_{aid}"),
         InlineKeyboardButton("✏ كاشف التعديل", callback_data=f"sec_antiedit_{aid}")],
        [InlineKeyboardButton("💤 AFK", callback_data=f"sec_afk_{aid}"),
         InlineKeyboardButton(f"📢 اشتراك إجباري{fs_ic}", callback_data=f"sec_fsub_{aid}")],
        [InlineKeyboardButton("📡 إذاعة", callback_data=f"sec_broadcast_{aid}"),
         InlineKeyboardButton("💥 تدمير", callback_data=f"sec_destroy_{aid}")],
        [InlineKeyboardButton("⚙️ البوت", callback_data=f"sec_bot_{aid}")],
        [InlineKeyboardButton("↩️ رجوع", callback_data="list_accounts")]])

def sec_ban_menu(aid):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🚫 حظر", callback_data=f"block_{aid}"),
         InlineKeyboardButton("✅ فك حظر", callback_data=f"unblock_{aid}"),
         InlineKeyboardButton("📋 القائمة", callback_data=f"listblocked_{aid}")],
        [InlineKeyboardButton("↩️ رجوع", callback_data=f"acc_{aid}")]])

def sec_mute_menu(aid):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔇 كتم", callback_data=f"mute_user_{aid}"),
         InlineKeyboardButton("🔊 فك كتم", callback_data=f"unmute_user_{aid}")],
        [InlineKeyboardButton("↩️ رجوع", callback_data=f"acc_{aid}")]])

def sec_words_menu(aid):
    n = len(banned_words.get(aid, []))
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ إضافة", callback_data=f"add_banned_{aid}"),
         InlineKeyboardButton(f"📋 عرض ({n})", callback_data=f"banned_menu_{aid}")],
        [InlineKeyboardButton("↩️ رجوع", callback_data=f"acc_{aid}")]])

def sec_reply_menu(aid):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📝 رد عام", callback_data=f"edit_reply_{aid}"),
         InlineKeyboardButton("🔑 رد مخصص", callback_data=f"keyword_menu_{aid}"),
         InlineKeyboardButton("🔄 تصفير", callback_data=f"reset_replied_{aid}")],
        [InlineKeyboardButton("↩️ رجوع", callback_data=f"acc_{aid}")]])

def sec_priv_menu(aid):
    lock = get_settings(aid).get("lock", False)
    st = "🔒 مغلق" if lock else "🔓 مفتوح"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(st, callback_data="noop")],
        [InlineKeyboardButton("🔓 فتح", callback_data=f"lock_off_{aid}"),
         InlineKeyboardButton("🔒 غلق", callback_data=f"lock_on_{aid}")],
        [InlineKeyboardButton("↩️ رجوع", callback_data=f"acc_{aid}")]])

def sec_clock_menu(aid):
    s = get_settings(aid); on = s.get("clock", False)
    st = "▶️ تعمل" if on else "⏹ متوقفة"
    order = "⏰ الوقت أولاً" if s.get("clock_time_first", True) else "📛 الاسم أولاً"
    original = s.get("clock_original_name", "") or "—"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(st, callback_data="noop")],
        [InlineKeyboardButton(f"🕐 {get_local_time_str()}", callback_data="noop")],
        [InlineKeyboardButton(f"📛 الاسم: {original[:25]}", callback_data="noop")],
        [InlineKeyboardButton(order, callback_data=f"clock_toggle_order_{aid}")],
        [InlineKeyboardButton("📛 تعديل الاسم", callback_data=f"clock_setname_{aid}")],
        [InlineKeyboardButton("🔄 استعادة", callback_data=f"clock_restore_{aid}")],
        [InlineKeyboardButton("▶️ تشغيل", callback_data=f"clock_on_{aid}"),
         InlineKeyboardButton("⏹ إيقاف", callback_data=f"clock_off_{aid}")],
        [InlineKeyboardButton("↩️ رجوع", callback_data=f"acc_{aid}")]])

def sec_bot_menu(aid):
    running = aid in active_clients
    st = "▶️ يعمل" if running else "⏹ متوقف"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(st, callback_data="noop")],
        [InlineKeyboardButton("▶️ تشغيل", callback_data=f"bot_on_{aid}"),
         InlineKeyboardButton("⏹ إيقاف", callback_data=f"bot_off_{aid}")],
        [InlineKeyboardButton("↩️ رجوع", callback_data=f"acc_{aid}")]])

def sec_ai_menu(aid):
    s = get_settings(aid); on = s.get("ai", False)
    st = "🟢 مفعّل" if on else "🔴 معطّل"
    mgr = ai_managers.get(aid); model = mgr.model_name if mgr else "—"
    cnt = mgr.count() if mgr else 0
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"الحالة: {st}", callback_data="noop")],
        [InlineKeyboardButton(f"🤖 {model}", callback_data="noop")],
        [InlineKeyboardButton(f"💬 محادثات: {cnt}", callback_data="noop")],
        [InlineKeyboardButton("🟢 تفعيل", callback_data=f"ai_on_{aid}"),
         InlineKeyboardButton("🔴 إيقاف", callback_data=f"ai_off_{aid}")],
        [InlineKeyboardButton("🔑 مفاتيح API", callback_data=f"ai_keys_{aid}")],
        [InlineKeyboardButton("🔀 تبديل المزود", callback_data=f"ai_model_{aid}")],
        [InlineKeyboardButton("🔄 تصفير", callback_data=f"ai_reset_{aid}")],
        [InlineKeyboardButton("↩️ رجوع", callback_data=f"acc_{aid}")]])

def ai_keys_menu(aid):
    rows = []
    for p in list_providers():
        if p.get("no_key"):
            ic = "⭐" if p["is_active"] else "💎"
            rows.append([InlineKeyboardButton(f"{ic} {p['name']}", callback_data=f"ai_kprov_{aid}_{p['id']}")])
        elif p["has_key"]:
            ic = "⭐" if p["is_active"] else "✅"
            rows.append([InlineKeyboardButton(f"{ic} {p['name']}", callback_data=f"ai_kprov_{aid}_{p['id']}")])
        else:
            rows.append([InlineKeyboardButton(f"➕ {p['name']}", callback_data=f"ai_kadd_{aid}_{p['id']}")])
    rows.append([InlineKeyboardButton("↩️ رجوع", callback_data=f"sec_ai_{aid}")])
    return InlineKeyboardMarkup(rows)

def ai_kprov_menu(aid, pid):
    p = next((x for x in list_providers() if x["id"] == pid), None)
    if not p: return InlineKeyboardMarkup([[InlineKeyboardButton("↩️", callback_data=f"ai_keys_{aid}")]])
    rows = []
    if p["is_active"]: rows.append([InlineKeyboardButton("⭐ نشط", callback_data="noop")])
    else: rows.append([InlineKeyboardButton("🔄 تفعيل", callback_data=f"ai_kset_{aid}_{pid}")])
    rows.append([InlineKeyboardButton("🧪 اختبار", callback_data=f"ai_ktest_{aid}_{pid}")])
    if len(PROVIDERS[pid]["models"]) > 1:
        rows.append([InlineKeyboardButton("🎯 النموذج", callback_data=f"ai_kmodels_{aid}_{pid}")])
    if not p.get("no_key"):
        rows.append([InlineKeyboardButton("🗑 حذف", callback_data=f"ai_kdel_{aid}_{pid}")])
    rows.append([InlineKeyboardButton("↩️ رجوع", callback_data=f"ai_keys_{aid}")])
    return InlineKeyboardMarkup(rows)

def ai_kmodels_menu(aid, pid):
    cur = load_config().get("accounts", {}).get(pid, {}).get("model")
    rows = [[InlineKeyboardButton(f"{'✅' if m['id']==cur else '⚪'} {m['name']}",
             callback_data=f"ai_kmodel_set_{aid}_{pid}_{m['id']}")] for m in PROVIDERS[pid]["models"]]
    rows.append([InlineKeyboardButton("↩️ رجوع", callback_data=f"ai_kprov_{aid}_{pid}")])
    return InlineKeyboardMarkup(rows)

def keyword_menu(aid):
    kw = keyword_replies.get(aid, {})
    rows = [[InlineKeyboardButton("➕ إضافة", callback_data=f"add_keyword_{aid}")]]
    for k in list(kw.keys())[:15]:
        rows.append([InlineKeyboardButton(f"❌ {k}", callback_data=f"del_keyword_{aid}_{k}")])
    rows.append([InlineKeyboardButton("↩️ رجوع", callback_data=f"sec_reply_{aid}")])
    return InlineKeyboardMarkup(rows)

def banned_list_menu(aid):
    bw = banned_words.get(aid, [])
    rows = [[InlineKeyboardButton(f"❌ {w}", callback_data=f"del_banned_{aid}_{w}")] for w in bw[:20]]
    rows.append([InlineKeyboardButton("↩️ رجوع", callback_data=f"sec_words_{aid}")])
    return InlineKeyboardMarkup(rows)

def sec_antidel_menu(aid):
    on = get_settings(aid).get("anti_delete", False)
    st = "🟢 مفعّل" if on else "🔴 معطّل"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"الحالة: {st}", callback_data="noop")],
        [InlineKeyboardButton("🟢 تفعيل", callback_data=f"antidel_on_{aid}"),
         InlineKeyboardButton("🔴 إيقاف", callback_data=f"antidel_off_{aid}")],
        [InlineKeyboardButton("↩️ رجوع", callback_data=f"acc_{aid}")]])

def sec_antiedit_menu(aid):
    on = get_settings(aid).get("anti_edit", False)
    st = "🟢 مفعّل" if on else "🔴 معطّل"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"الحالة: {st}", callback_data="noop")],
        [InlineKeyboardButton("🟢 تفعيل", callback_data=f"antiedit_on_{aid}"),
         InlineKeyboardButton("🔴 إيقاف", callback_data=f"antiedit_off_{aid}")],
        [InlineKeyboardButton("↩️ رجوع", callback_data=f"acc_{aid}")]])

def sec_afk_menu(aid):
    s = get_settings(aid); on = s.get("afk", False)
    st = "🟢 مفعّل" if on else "🔴 معطّل"
    reason = s.get("afk_reason","") or "—"
    since = s.get("afk_since","") or "—"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"الحالة: {st}", callback_data="noop")],
        [InlineKeyboardButton(f"📝 {reason[:30]}", callback_data="noop")],
        [InlineKeyboardButton(f"⏰ {since}", callback_data="noop")],
        [InlineKeyboardButton("📝 تعديل السبب", callback_data=f"afk_setreason_{aid}")],
        [InlineKeyboardButton("🟢 بدء", callback_data=f"afk_on_{aid}"),
         InlineKeyboardButton("🔴 إيقاف", callback_data=f"afk_off_{aid}")],
        [InlineKeyboardButton("↩️ رجوع", callback_data=f"acc_{aid}")]])

def sec_fsub_menu(aid):
    s = get_settings(aid); on = s.get("force_sub_enabled", False)
    ch = s.get("force_sub_channel","") or "—"
    st = "🟢 مفعّل" if on else "🔴 معطّل"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"الحالة: {st}", callback_data="noop")],
        [InlineKeyboardButton(f"📢 {ch[:30]}", callback_data="noop")],
        [InlineKeyboardButton("➕ إضافة/تغيير", callback_data=f"fsub_set_{aid}")],
        [InlineKeyboardButton("🟢 تفعيل", callback_data=f"fsub_on_{aid}"),
         InlineKeyboardButton("🔴 إيقاف", callback_data=f"fsub_off_{aid}")],
        [InlineKeyboardButton("🗑 حذف", callback_data=f"fsub_del_{aid}")],
        [InlineKeyboardButton("↩️ رجوع", callback_data=f"acc_{aid}")]])

def sec_broadcast_menu(aid):
    bc = _ljson(_f_bcmedia(aid), {})
    has = "🟢" if bc.get("type") else "🔴"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"📡 الإذاعة: {has}", callback_data="noop")],
        [InlineKeyboardButton("➕ إضافة", callback_data=f"bc_set_{aid}")],
        [InlineKeyboardButton("📤 إرسال للجميع", callback_data=f"bc_send_{aid}")],
        [InlineKeyboardButton("🗑 إلغاء", callback_data=f"bc_del_{aid}")],
        [InlineKeyboardButton("↩️ رجوع", callback_data=f"acc_{aid}")]])

def sec_destroy_menu(aid):
    s = get_settings(aid); on = s.get("auto_destroy", False)
    st = "🟢" if on else "🔴"
    hrs = s.get("destroy_interval_hours", 24)
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"التلقائي: {st}", callback_data="noop")],
        [InlineKeyboardButton(f"⏰ كل {hrs} ساعة", callback_data="noop")],
        [InlineKeyboardButton("🟢 تفعيل", callback_data=f"destroy_on_{aid}"),
         InlineKeyboardButton("🔴 إيقاف", callback_data=f"destroy_off_{aid}")],
        [InlineKeyboardButton("💥 فوري", callback_data=f"destroy_now_{aid}")],
        [InlineKeyboardButton("↩️ رجوع", callback_data=f"acc_{aid}")]])

# ============ COMMANDS ============
async def cmd_start(update, context):
    if not is_owner(update.effective_user.id):
        await update.message.reply_text("🚫 خاص."); return
    await update.message.reply_text(
        f"<b>🤖 المدير</b>\n📋 {len(data['accounts'])} | 🟢 {len(active_clients)}",
        parse_mode="HTML", reply_markup=main_menu())

async def cmd_list(update, context):
    if not is_owner(update.effective_user.id): return
    if not data["accounts"]: await update.message.reply_text("📭"); return
    txt = "<b>📋:</b>\n\n"
    for aid, info in data["accounts"].items():
        st = "🟢" if aid in active_clients else "🔴"
        ai = " 🧠" if get_settings(aid).get("ai") else ""
        txt += f"{st}{ai} <code>{esc(info['phone'])}</code>\n"
    await update.message.reply_text(txt, parse_mode="HTML")

async def cmd_status(update, context):
    if not is_owner(update.effective_user.id): return
    txt = [f"<b>📊</b>\n📋 {len(data['accounts'])} | 🟢 {len(active_clients)}\n⏰ {get_local_time_str()}\n"]
    for aid in data["accounts"]:
        c = active_clients.get(aid); conn = "🟢" if c and c.is_connected() else "🔴"
        txt.append(f"• <code>{esc(data['accounts'][aid].get('phone','?'))}</code> {conn}")
    await update.message.reply_text("\n".join(txt), parse_mode="HTML")

async def cmd_time(update, context):
    if not is_owner(update.effective_user.id): return
    now = datetime.now(LOCAL_TZ); utc = datetime.now(ZoneInfo("UTC"))
    await update.message.reply_text(
        f"<b>⏰</b>\n🇩🇿 {now.strftime('%H:%M:%S')}\n🌍 {utc.strftime('%H:%M:%S')}",
        parse_mode="HTML")

async def cmd_restart(update, context):
    if not is_owner(update.effective_user.id): return
    await update.message.reply_text("🔄...")
    aids = list(data["accounts"].keys())
    for aid in aids: await stop_userbot(aid)
    await asyncio.sleep(2)
    for aid in aids: active_tasks[aid] = asyncio.create_task(run_userbot(aid))
    await asyncio.sleep(3)
    await update.message.reply_text(f"✅ {len(active_clients)}/{len(aids)}", reply_markup=main_menu())

# ============ EXTRACT ============
async def extract_content(msg, aid, prefix="default"):
    cap = (msg.caption or msg.text or "").strip()
    if msg.text and not msg.photo and not msg.video and not msg.document:
        return {"type":"text","text":msg.text_html or msg.text}
    folder = media_dir(aid)
    if msg.photo:
        p = str(folder / f"{prefix}_photo.jpg")
        await (await msg.photo[-1].get_file()).download_to_drive(p)
        return {"type":"photo","path":p,"caption":cap or msg.caption_html or ""}
    if msg.video:
        p = str(folder / f"{prefix}_video.mp4")
        await (await msg.video.get_file()).download_to_drive(p)
        return {"type":"video","path":p,"caption":cap or msg.caption_html or ""}
    if msg.document and msg.document.mime_type:
        m = msg.document.mime_type
        if m.startswith("image/"):
            p = str(folder / f"{prefix}_photo.jpg")
            await (await msg.document.get_file()).download_to_drive(p)
            return {"type":"photo","path":p,"caption":cap}
        if m.startswith("video/"):
            p = str(folder / f"{prefix}_video.mp4")
            await (await msg.document.get_file()).download_to_drive(p)
            return {"type":"video","path":p,"caption":cap}
    if cap: return {"type":"text","text":cap}
    return None

# ============ CALLBACKS ============
async def on_callback(update, context):
    q = update.callback_query; uid = q.from_user.id
    await safe_answer(q)  # ✅ آمن
    if not is_owner(uid): return
    d = q.data
    if d == "noop": return

    if d == "main_menu":
        await safe_edit(q, f"<b>🤖</b>\n📋 {len(data['accounts'])} | 🟢 {len(active_clients)}", reply_markup=main_menu())
    elif d == "hub_account": await safe_edit(q, "<b>👤</b>", reply_markup=hub_account_menu())
    elif d == "add_account":
        add_state[uid] = {"step":"api_id"}
        await safe_edit(q, "<b>➕</b>\n1️⃣ api_id:",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌", callback_data="hub_account")]]))
    elif d == "list_accounts":
        if not data["accounts"]: await safe_edit(q, "📭", reply_markup=hub_account_menu()); return
        rows, row = [], []
        for aid, info in data["accounts"].items():
            st = "🟢" if aid in active_clients else "🔴"
            ai = "🧠" if get_settings(aid).get("ai") else ""
            fs = "📢" if get_settings(aid).get("force_sub_enabled") else ""
            row.append(InlineKeyboardButton(f"{st}{ai}{fs} {info['phone']}", callback_data=f"acc_{aid}"))
            if len(row) == 2: rows.append(row); row = []
        if row: rows.append(row)
        rows.append([InlineKeyboardButton("↩️", callback_data="hub_account")])
        await safe_edit(q, "<b>اختر:</b>", reply_markup=InlineKeyboardMarkup(rows))
    elif d == "delete_pick":
        if not data["accounts"]: await safe_edit(q, "📭", reply_markup=hub_account_menu()); return
        rows = [[InlineKeyboardButton(f"🗑 {info['phone']}", callback_data=f"delacc_{aid}")]
                for aid, info in data["accounts"].items()]
        rows.append([InlineKeyboardButton("↩️", callback_data="hub_account")])
        await safe_edit(q, "<b>🗑:</b>", reply_markup=InlineKeyboardMarkup(rows))

    elif d.startswith("acc_"):
        aid = d[4:]
        if aid not in data["accounts"]: return
        load_account_data(aid); info = data["accounts"][aid]; s = get_settings(aid)
        run = "🟢" if aid in active_clients else "🔴"
        await safe_edit(q,
            f"<b>⚙️ {esc(info['phone'])}</b>\n\n"
            f"البوت: {run}\n"
            f"الخاص: {'🔒' if s.get('lock') else '🔓'} | الساعة: {'🟢' if s.get('clock') else '🔴'}\n"
            f"الذكاء: {'🧠' if s.get('ai') else '🔴'} | AFK: {'💤' if s.get('afk') else '🔴'}\n"
            f"الحذف: {'🟢' if s.get('anti_delete') else '🔴'} | التعديل: {'🟢' if s.get('anti_edit') else '🔴'}\n"
            f"اشتراك: {'📢 @'+s.get('force_sub_channel','') if s.get('force_sub_enabled') else '🔴'}",
            reply_markup=account_sections_menu(aid))

    elif d.startswith("sec_ban_"): aid=d[8:]; await safe_edit(q,"<b>🚫</b>",reply_markup=sec_ban_menu(aid))
    elif d.startswith("sec_mute_"): aid=d[9:]; await safe_edit(q,"<b>🔇</b>",reply_markup=sec_mute_menu(aid))
    elif d.startswith("sec_words_"): aid=d[10:]; await safe_edit(q,"<b>⛔</b>",reply_markup=sec_words_menu(aid))
    elif d.startswith("sec_reply_"): aid=d[10:]; await safe_edit(q,"<b>💬</b>",reply_markup=sec_reply_menu(aid))
    elif d.startswith("sec_priv_"): aid=d[9:]; await safe_edit(q,"<b>🔐</b>",reply_markup=sec_priv_menu(aid))
    elif d.startswith("sec_clock_"): aid=d[10:]; await safe_edit(q,f"<b>🕐 {get_local_time_str()}</b>",reply_markup=sec_clock_menu(aid))
    elif d.startswith("sec_bot_"): aid=d[8:]; await safe_edit(q,"<b>⚙️</b>",reply_markup=sec_bot_menu(aid))
    elif d.startswith("sec_antidel_"): aid=d[12:]; await safe_edit(q,"<b>🗑</b>",reply_markup=sec_antidel_menu(aid))
    elif d.startswith("sec_antiedit_"): aid=d[13:]; await safe_edit(q,"<b>✏</b>",reply_markup=sec_antiedit_menu(aid))
    elif d.startswith("sec_afk_"): aid=d[8:]; await safe_edit(q,"<b>💤</b>",reply_markup=sec_afk_menu(aid))
    elif d.startswith("sec_fsub_"): aid=d[9:]; await safe_edit(q,"<b>📢</b>",reply_markup=sec_fsub_menu(aid))
    elif d.startswith("sec_broadcast_"): aid=d[14:]; await safe_edit(q,"<b>📡</b>",reply_markup=sec_broadcast_menu(aid))
    elif d.startswith("sec_destroy_"): aid=d[12:]; await safe_edit(q,"<b>💥</b>",reply_markup=sec_destroy_menu(aid))

    elif d.startswith("sec_ai_"): aid=d[7:]; await safe_edit(q,"<b>🧠</b>",reply_markup=sec_ai_menu(aid))
    elif d.startswith("ai_on_"): aid=d[6:]; get_settings(aid)["ai"]=True; save_settings(aid); get_ai_manager(aid); await safe_edit(q,"🟢",reply_markup=sec_ai_menu(aid))
    elif d.startswith("ai_off_"): aid=d[7:]; get_settings(aid)["ai"]=False; save_settings(aid); await safe_edit(q,"🔴",reply_markup=sec_ai_menu(aid))
    elif d.startswith("ai_model_"):
        aid=d[9:]; mgr=get_ai_manager(aid); nm=mgr.switch_model()
        await safe_edit(q,f"🔀 {nm}",reply_markup=sec_ai_menu(aid))
    elif d.startswith("ai_reset_"):
        aid=d[9:]
        if aid in ai_managers: ai_managers[aid].reset_all()
        await safe_edit(q,"🔄",reply_markup=sec_ai_menu(aid))
    elif d.startswith("ai_keys_"): aid=d[8:]; await safe_edit(q,"<b>🔑</b>",reply_markup=ai_keys_menu(aid))
    elif d.startswith("ai_kadd_"):
        rest=d[8:]; aid=pid=None
        for p in PROVIDERS:
            if rest.endswith("_"+p): pid=p; aid=rest[:-len(p)-1]; break
        if not (aid and pid): return
        add_state[uid]={"step":"ai_addkey","account_id":aid,"provider":pid}
        await safe_edit(q,f"<b>➕ {PROVIDERS[pid]['name']}</b>\n\n{PROVIDERS[pid]['key_url']}\n\nأرسل المفتاح:",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌",callback_data=f"ai_keys_{aid}")]]))
    elif d.startswith("ai_kprov_"):
        rest=d[9:]; aid=pid=None
        for p in PROVIDERS:
            if rest.endswith("_"+p): pid=p; aid=rest[:-len(p)-1]; break
        if not (aid and pid): return
        p=next((x for x in list_providers() if x["id"]==pid),None)
        if not p: return
        await safe_edit(q,f"<b>{p['name']}</b>\n\n<code>{get_provider_model_name(pid)}</code>",
            reply_markup=ai_kprov_menu(aid,pid))
    elif d.startswith("ai_kset_"):
        rest=d[8:]; aid=pid=None
        for p in PROVIDERS:
            if rest.endswith("_"+p): pid=p; aid=rest[:-len(p)-1]; break
        if aid and pid and set_active_provider(pid):
            if aid in ai_managers: ai_managers[aid].bots.clear(); ai_managers[aid]._last_key=None
            await safe_edit(q,"✅",reply_markup=ai_kprov_menu(aid,pid))
    elif d.startswith("ai_ktest_"):
        rest=d[9:]; aid=pid=None
        for p in PROVIDERS:
            if rest.endswith("_"+p): pid=p; aid=rest[:-len(p)-1]; break
        if not (aid and pid): return
        cfg=load_config(); acc=cfg.get("accounts",{}).get(pid,{})
        await safe_answer(q, "🧪", False)
        ok,msg=await asyncio.to_thread(test_api_key,pid,acc.get("api_key",""),acc.get("model"))
        await safe_edit(q,f"<b>🧪</b>\n\n{msg}",reply_markup=ai_kprov_menu(aid,pid))
    elif d.startswith("ai_kmodels_"):
        rest=d[11:]; aid=pid=None
        for p in PROVIDERS:
            if rest.endswith("_"+p): pid=p; aid=rest[:-len(p)-1]; break
        if aid and pid: await safe_edit(q,"<b>🎯</b>",reply_markup=ai_kmodels_menu(aid,pid))
    elif d.startswith("ai_kmodel_set_"):
        rest=d[14:]; aid=pid=model_id=None
        for p in PROVIDERS:
            m=f"_{p}_"
            if m in rest: aid,model_id=rest.split(m,1); pid=p; break
        if aid and pid and model_id and set_model(pid,model_id):
            if aid in ai_managers: ai_managers[aid].bots.clear(); ai_managers[aid]._last_key=None
            await safe_edit(q,f"✅ {get_provider_model_name(pid)}",reply_markup=ai_kprov_menu(aid,pid))
    elif d.startswith("ai_kdel_"):
        rest=d[8:]; aid=pid=None
        for p in PROVIDERS:
            if rest.endswith("_"+p): pid=p; aid=rest[:-len(p)-1]; break
        if aid and pid and remove_api_key(pid):
            if aid in ai_managers: ai_managers[aid].bots.clear(); ai_managers[aid]._last_key=None
            await safe_edit(q,"🗑",reply_markup=ai_keys_menu(aid))

    elif d.startswith("afk_on_"):
        aid=d[7:]; s=get_settings(aid)
        s["afk"]=True; s["afk_since"]=datetime.now(LOCAL_TZ).strftime("%Y-%m-%d %H:%M")
        if not s.get("afk_reason"): s["afk_reason"]="غير محدد"
        save_settings(aid); await safe_edit(q,"🟢",reply_markup=sec_afk_menu(aid))
    elif d.startswith("afk_off_"):
        aid=d[8:]; get_settings(aid)["afk"]=False; save_settings(aid)
        await safe_edit(q,"🔴",reply_markup=sec_afk_menu(aid))
    elif d.startswith("afk_setreason_"):
        aid=d[14:]; add_state[uid]={"step":"afk_reason","account_id":aid}
        await safe_edit(q,"<b>📝:</b>",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌",callback_data=f"sec_afk_{aid}")]]))

    elif d.startswith("fsub_on_"):
        aid=d[8:]; s=get_settings(aid)
        if not s.get("force_sub_channel"): await safe_answer(q, "❌ أضف قناة أولاً", True); return
        s["force_sub_enabled"]=True; save_settings(aid)
        await safe_edit(q,"🟢",reply_markup=sec_fsub_menu(aid))
    elif d.startswith("fsub_off_"):
        aid=d[9:]; get_settings(aid)["force_sub_enabled"]=False; save_settings(aid)
        await safe_edit(q,"🔴",reply_markup=sec_fsub_menu(aid))
    elif d.startswith("fsub_set_"):
        aid=d[9:]; add_state[uid]={"step":"fsub_channel","account_id":aid}
        await safe_edit(q,"<b>📢 أرسل اسم القناة بدون @:</b>\nمثال: <code>Name_Brahim</code>",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌",callback_data=f"sec_fsub_{aid}")]]))
    elif d.startswith("fsub_del_"):
        aid=d[9:]; s=get_settings(aid)
        s["force_sub_channel"]=""; s["force_sub_enabled"]=False; save_settings(aid)
        await safe_edit(q,"🗑",reply_markup=sec_fsub_menu(aid))

    elif d.startswith("bc_set_"):
        aid=d[7:]; add_state[uid]={"step":"bc_content","account_id":aid}
        await safe_edit(q,"<b>📡 أرسل المحتوى:</b>",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌",callback_data=f"sec_broadcast_{aid}")]]))
    elif d.startswith("bc_send_"): aid=d[8:]; await do_broadcast(q,aid)
    elif d.startswith("bc_del_"): aid=d[7:]; _sjson(_f_bcmedia(aid),{}); await safe_edit(q,"🗑",reply_markup=sec_broadcast_menu(aid))

    elif d.startswith("antidel_on_"): aid=d[11:]; get_settings(aid)["anti_delete"]=True; save_settings(aid); await safe_edit(q,"🟢",reply_markup=sec_antidel_menu(aid))
    elif d.startswith("antidel_off_"): aid=d[12:]; get_settings(aid)["anti_delete"]=False; save_settings(aid); await safe_edit(q,"🔴",reply_markup=sec_antidel_menu(aid))
    elif d.startswith("antiedit_on_"): aid=d[12:]; get_settings(aid)["anti_edit"]=True; save_settings(aid); await safe_edit(q,"🟢",reply_markup=sec_antiedit_menu(aid))
    elif d.startswith("antiedit_off_"): aid=d[13:]; get_settings(aid)["anti_edit"]=False; save_settings(aid); await safe_edit(q,"🔴",reply_markup=sec_antiedit_menu(aid))

    elif d.startswith("destroy_on_"):
        aid=d[11:]; get_settings(aid)["auto_destroy"]=True; save_settings(aid)
        if aid in active_clients: start_destroy(aid)
        await safe_edit(q,"🟢",reply_markup=sec_destroy_menu(aid))
    elif d.startswith("destroy_off_"):
        aid=d[12:]; get_settings(aid)["auto_destroy"]=False; save_settings(aid); stop_destroy(aid)
        await safe_edit(q,"🔴",reply_markup=sec_destroy_menu(aid))
    elif d.startswith("destroy_now_"):
        aid=d[12:]; await safe_answer(q, "💥...", False)
        n=await do_destroy_all(aid); await safe_edit(q,f"💥 {n}",reply_markup=sec_destroy_menu(aid))

    elif d.startswith("clock_on_"):
        aid=d[9:]; get_settings(aid)["clock"]=True; save_settings(aid)
        if aid in active_clients: start_clock(aid)
        await safe_edit(q,"▶️",reply_markup=sec_clock_menu(aid))
    elif d.startswith("clock_off_"):
        aid=d[10:]; get_settings(aid)["clock"]=False; save_settings(aid); stop_clock(aid)
        await safe_edit(q,"⏹",reply_markup=sec_clock_menu(aid))
    elif d.startswith("clock_toggle_order_"):
        aid=d[20:]; s=get_settings(aid)
        s["clock_time_first"]=not s.get("clock_time_first",True); save_settings(aid)
        if aid in active_clients: start_clock(aid)
        await safe_edit(q,"✅",reply_markup=sec_clock_menu(aid))
    elif d.startswith("clock_setname_"):
        aid=d[15:]; add_state[uid]={"step":"clock_name","account_id":aid}
        await safe_edit(q,"<b>📛 أرسل الاسم:</b>",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌",callback_data=f"sec_clock_{aid}")]]))
    elif d.startswith("clock_restore_"):
        aid=d[14:]; client=active_clients.get(aid); s=get_settings(aid)
        original=s.get("clock_original_name","")
        if client and original:
            try:
                await client(functions.account.UpdateProfileRequest(first_name=original[:64], last_name=""))
                s["clock"]=False; save_settings(aid); stop_clock(aid)
                await safe_edit(q,f"✅ {esc(original)}",parse_mode="HTML",reply_markup=sec_clock_menu(aid))
                return
            except: pass
        await safe_edit(q,"❌",reply_markup=sec_clock_menu(aid))

    elif d.startswith("lock_on_"): aid=d[8:]; get_settings(aid)["lock"]=True; save_settings(aid); await safe_edit(q,"🔒",reply_markup=sec_priv_menu(aid))
    elif d.startswith("lock_off_"): aid=d[9:]; get_settings(aid)["lock"]=False; save_settings(aid); await safe_edit(q,"🔓",reply_markup=sec_priv_menu(aid))
    elif d.startswith("bot_on_"):
        aid=d[7:]
        if aid in active_clients: await safe_edit(q,"🟢",reply_markup=sec_bot_menu(aid)); return
        active_tasks[aid]=asyncio.create_task(run_userbot(aid))
        await asyncio.sleep(2.5)
        await safe_edit(q,"🟢" if aid in active_clients else "▶️...",reply_markup=sec_bot_menu(aid))
    elif d.startswith("bot_off_"): aid=d[8:]; await stop_userbot(aid); await safe_edit(q,"⏹",reply_markup=sec_bot_menu(aid))

    elif d.startswith("block_"):
        aid=d[6:]; add_state[uid]={"step":"block_user","account_id":aid}
        await safe_edit(q,"<b>🚫:</b>",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌",callback_data=f"sec_ban_{aid}")]]))
    elif d.startswith("unblock_"):
        aid=d[8:]; add_state[uid]={"step":"unblock_user","account_id":aid}
        await safe_edit(q,"<b>✅:</b>",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌",callback_data=f"sec_ban_{aid}")]]))
    elif d.startswith("listblocked_"):
        aid=d[12:]; bl=sorted(blocked_users.get(aid,set()))
        if not bl: await safe_edit(q,"📭",reply_markup=sec_ban_menu(aid)); return
        rows=[[InlineKeyboardButton(f"✅ {x}",callback_data=f"quickunblock_{aid}_{x}")] for x in bl[:30]]
        rows.append([InlineKeyboardButton("↩️",callback_data=f"sec_ban_{aid}")])
        await safe_edit(q,f"<b>{len(bl)}</b>",reply_markup=InlineKeyboardMarkup(rows))
    elif d.startswith("quickunblock_"):
        rest=d[13:]; aid=tgt=None
        for p in data["accounts"]:
            pref=p+"_"
            if rest.startswith(pref):
                aid=p
                try: tgt=int(rest[len(pref):])
                except: pass
                break
        if aid and tgt: await do_unblock(q,aid,tgt)
    elif d.startswith("mute_user_"):
        aid=d[10:]; add_state[uid]={"step":"mute_user","account_id":aid}
        await safe_edit(q,"<b>🔇:</b>",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌",callback_data=f"sec_mute_{aid}")]]))
    elif d.startswith("unmute_user_"):
        aid=d[12:]; add_state[uid]={"step":"unmute_user","account_id":aid}
        await safe_edit(q,"<b>🔊:</b>",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌",callback_data=f"sec_mute_{aid}")]]))
    elif d.startswith("add_banned_"):
        aid=d[11:]; add_state[uid]={"step":"add_banned","account_id":aid}
        await safe_edit(q,"<b>➕:</b>",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌",callback_data=f"sec_words_{aid}")]]))
    elif d.startswith("banned_menu_"):
        aid=d[12:]; bw=banned_words.get(aid,[])
        txt="<b>الممنوعة</b>\n\n"+("\n".join(f"• <code>{esc(w)}</code>" for w in bw) if bw else "لا توجد.")
        await safe_edit(q,txt,reply_markup=banned_list_menu(aid))
    elif d.startswith("del_banned_"):
        rest=d[11:]; aid=word=None
        for p in data["accounts"]:
            pref=p+"_"
            if rest.startswith(pref): aid=p; word=rest[len(pref):]; break
        if aid and word and word in banned_words.get(aid,[]):
            banned_words[aid].remove(word); _sjson(_f_banned(aid),banned_words[aid])
            await safe_edit(q,"✅",reply_markup=banned_list_menu(aid))
    elif d.startswith("edit_reply_"):
        aid=d[11:]; add_state[uid]={"step":"edit_reply","account_id":aid}
        await safe_edit(q,"<b>📝:</b>",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌",callback_data=f"sec_reply_{aid}")]]))
    elif d.startswith("keyword_menu_"):
        aid=d[13:]; kw=keyword_replies.get(aid,{})
        txt="<b>🔑</b>\n\n"
        for k,v in list(kw.items())[:12]:
            t=v.get("type","text") if isinstance(v,dict) else "text"
            ic={"text":"📝","photo":"📷","video":"🎬"}.get(t,"📝")
            txt+=f"• {ic} <code>{esc(k)}</code>\n"
        if not kw: txt+="لا توجد.\n"
        await safe_edit(q,txt,reply_markup=keyword_menu(aid))
    elif d.startswith("add_keyword_"):
        aid=d[12:]; add_state[uid]={"step":"add_keyword_word","account_id":aid}
        await safe_edit(q,"<b>➕:</b>",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌",callback_data=f"keyword_menu_{aid}")]]))
    elif d.startswith("del_keyword_"):
        rest=d[12:]; aid=kw=None
        for p in data["accounts"]:
            pref=p+"_"
            if rest.startswith(pref): aid=p; kw=rest[len(pref):]; break
        if aid and kw and aid in keyword_replies:
            keyword_replies[aid].pop(kw,None); _sjson(_f_keywords(aid),keyword_replies[aid])
            await safe_edit(q,"✅",reply_markup=keyword_menu(aid))
    elif d.startswith("reset_replied_"):
        aid=d[14:]; replied_users[aid]=set(); _sset(_f_replied(aid),set())
        await safe_edit(q,"🔄",reply_markup=sec_reply_menu(aid))
    elif d.startswith("delacc_"):
        aid=d[7:]; await stop_userbot(aid); ai_managers.pop(aid,None)
        data["accounts"].pop(aid,None); save_data()
        for fn in [SESSIONS_DIR/f"{aid}.session",SESSIONS_DIR/f"{aid}.session-journal",
                   SESSIONS_DIR/f"{aid}.session-shm",SESSIONS_DIR/f"{aid}.session-wal",
                   Path(_f_replied(aid)),Path(_f_blocked(aid)),Path(_f_muted(aid)),
                   Path(_f_reply(aid)),Path(_f_keywords(aid)),Path(_f_banned(aid)),
                   Path(_f_settings(aid)),Path(_f_bcmedia(aid))]:
            try: fn.unlink(missing_ok=True)
            except: pass
        try: shutil.rmtree(REPLIES_DIR/aid,ignore_errors=True)
        except: pass
        await safe_edit(q,"🗑",reply_markup=hub_account_menu())

async def do_block(q, aid, tgt):
    c = active_clients.get(aid); blocked_users.setdefault(aid, set())
    if tgt in blocked_users[aid]: await safe_edit(q,"⚠️",reply_markup=sec_ban_menu(aid)); return
    if c:
        try: await c(BlockRequest(id=tgt))
        except Exception as e: await safe_edit(q,f"❌ {esc(str(e))[:80]}",reply_markup=sec_ban_menu(aid)); return
    blocked_users[aid].add(tgt); _sset(_f_blocked(aid),blocked_users[aid])
    await safe_edit(q,f"🚫 {tgt}",reply_markup=sec_ban_menu(aid))

async def do_unblock(q, aid, tgt):
    c = active_clients.get(aid); blocked_users.setdefault(aid, set())
    if tgt not in blocked_users[aid]: await safe_edit(q,"⚠️",reply_markup=sec_ban_menu(aid)); return
    if c:
        try: await c(UnblockRequest(id=tgt))
        except Exception as e: await safe_edit(q,f"❌ {esc(str(e))[:80]}",reply_markup=sec_ban_menu(aid)); return
    blocked_users[aid].discard(tgt); _sset(_f_blocked(aid),blocked_users[aid])
    await safe_edit(q,f"✅ {tgt}",reply_markup=sec_ban_menu(aid))

async def do_broadcast(q, aid):
    client = active_clients.get(aid)
    if not client: await safe_edit(q,"❌",reply_markup=sec_broadcast_menu(aid)); return
    bc = _ljson(_f_bcmedia(aid), {})
    if not bc.get("type"): await safe_answer(q, "❌", True); return
    await safe_answer(q, "📡...", False)
    sent, failed = 0, 0
    text = bc.get("text") or bc.get("caption") or ""
    path = bc.get("path")
    try:
        async for dialog in client.iter_dialogs():
            if not dialog.is_user or dialog.entity.bot or dialog.entity.is_self: continue
            try:
                if bc.get("type") in ("photo","video") and path and os.path.exists(path):
                    await client.send_file(dialog.id, path, caption=text or None)
                else: await client.send_message(dialog.id, text or ".")
                sent += 1; await asyncio.sleep(1.5)
            except FloodWaitError as e: await asyncio.sleep(e.seconds)
            except: failed += 1
    except Exception as e: log.error(f"broadcast:{e}")
    await safe_edit(q,f"📡\n\n✅ {sent}\n❌ {failed}",reply_markup=sec_broadcast_menu(aid))

# ============ MESSAGES ============
async def on_message(update, context):
    if not update.message: return
    msg = update.message
    uid = msg.from_user.id if msg.from_user else 0
    if not is_owner(uid): return
    if msg.text and msg.text.startswith("/"): return
    state = add_state.get(uid)
    if not state: return
    step = state.get("step")

    if step == "api_id":
        t=(msg.text or "").strip()
        if not t.isdigit(): await msg.reply_text("❌"); return
        state["api_id"]=int(t); state["step"]="api_hash"
        await msg.reply_text("2️⃣ api_hash:"); return

    if step == "api_hash":
        t=(msg.text or "").strip()
        if len(t)<20: await msg.reply_text("❌"); return
        state["api_hash"]=t; state["step"]="phone"
        await msg.reply_text("3️⃣ <code>+213...</code>",parse_mode="HTML"); return

    if step == "phone":
        phone=(msg.text or "").strip().replace(" ","")
        if not phone.startswith("+") or not phone[1:].isdigit():
            await msg.reply_text("❌"); return
        api_id,api_hash=state["api_id"],state["api_hash"]
        aid=account_key(api_id,phone)
        try:
            client=TelegramClient(str(SESSIONS_DIR/f"{aid}"),api_id,api_hash)
            await client.connect()
            if await client.is_user_authorized():
                data["accounts"][aid]={"api_id":api_id,"api_hash":api_hash,"phone":phone,
                    "added_at":datetime.now(LOCAL_TZ).isoformat()}
                save_data(); del add_state[uid]
                await msg.reply_text(f"✅ <code>{esc(phone)}</code>",parse_mode="HTML",reply_markup=hub_account_menu()); return
            await client.send_code_request(phone)
            phone_codes[aid]={"client":client,"api_id":api_id,"api_hash":api_hash,"phone":phone}
            state["account_id"]=aid; state["step"]="code"
            await msg.reply_text("4️⃣ الكود:")
        except ApiIdInvalidError: del add_state[uid]; await msg.reply_text("❌ api")
        except Exception as e: del add_state[uid]; await msg.reply_text(f"❌ {esc(str(e))[:150]}")
        return

    if step == "code":
        code=(msg.text or "").strip().replace(" ","")
        aid=state["account_id"]; rec=phone_codes.get(aid)
        if not rec: del add_state[uid]; await msg.reply_text("❌"); return
        try: await rec["client"].sign_in(rec["phone"],code)
        except SessionPasswordNeededError:
            state["step"]="password"; await msg.reply_text("🔒:"); return
        except PhoneCodeInvalidError: await msg.reply_text("❌"); return
        except PhoneCodeExpiredError:
            del add_state[uid]; phone_codes.pop(aid,None); await msg.reply_text("❌"); return
        except Exception as e: await msg.reply_text(f"❌ {esc(str(e))[:100]}"); return
        await finalize(uid,aid,rec,msg); return

    if step == "password":
        pw=(msg.text or "").strip(); aid=state["account_id"]
        rec=phone_codes.get(aid)
        if not rec: del add_state[uid]; await msg.reply_text("❌"); return
        try: await rec["client"].sign_in(password=pw)
        except Exception as e: await msg.reply_text(f"❌ {esc(str(e))[:100]}"); return
        await finalize(uid,aid,rec,msg); return

    if step == "ai_addkey":
        aid=state.get("account_id"); pid=state.get("provider")
        key=(msg.text or "").strip()
        if not key or len(key)<10: await msg.reply_text("❌"); return
        await msg.reply_text("🧪...")
        dm=PROVIDERS[pid]["models"][0]["id"]
        ok,res=await asyncio.to_thread(test_api_key,pid,key,dm)
        if not ok: await msg.reply_text(f"{res}\n\nأعد:"); return
        add_api_key(pid,key,dm); del add_state[uid]
        await msg.reply_text(f"✅ {PROVIDERS[pid]['name']}",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️",callback_data=f"ai_keys_{aid}")]])); return

    if step == "afk_reason":
        aid=state.get("account_id"); r=(msg.text or "").strip()[:100]
        get_settings(aid)["afk_reason"]=r; save_settings(aid); del add_state[uid]
        await msg.reply_text(f"✅ {esc(r)}",parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️",callback_data=f"sec_afk_{aid}")]])); return

    if step == "fsub_channel":
        aid=state.get("account_id"); ch=(msg.text or "").strip().lstrip("@").strip()
        if not ch: await msg.reply_text("❌"); return
        get_settings(aid)["force_sub_channel"]=ch; save_settings(aid); del add_state[uid]
        await msg.reply_text(f"✅ @{esc(ch)}",parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️",callback_data=f"sec_fsub_{aid}")]])); return

    if step == "clock_name":
        aid=state.get("account_id"); nm=(msg.text or "").strip()[:64]
        s=get_settings(aid); s["clock_original_name"]=nm; save_settings(aid); del add_state[uid]
        if aid in active_clients and s.get("clock"): start_clock(aid)
        await msg.reply_text(f"✅ {esc(nm)}",parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️",callback_data=f"sec_clock_{aid}")]])); return

    if step == "bc_content":
        aid=state.get("account_id"); content=await extract_content(msg,aid,"broadcast")
        if not content: await msg.reply_text("❌"); return
        _sjson(_f_bcmedia(aid),content); del add_state[uid]
        await msg.reply_text("✅",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️",callback_data=f"sec_broadcast_{aid}")]])); return

    if step == "edit_reply":
        aid=state.get("account_id"); content=await extract_content(msg,aid,"default")
        if not content: await msg.reply_text("❌"); return
        reply_state.setdefault(aid,{})["default"]=content
        _sjson(_f_reply(aid),reply_state[aid]); del add_state[uid]
        await msg.reply_text("✅",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️",callback_data=f"sec_reply_{aid}")]])); return

    if step == "add_keyword_word":
        aid=state.get("account_id"); w=(msg.text or "").strip()
        if not w: await msg.reply_text("❌"); return
        state["keyword"]=w; state["step"]="add_keyword_reply"
        await msg.reply_text(f"<code>{esc(w)}</code>\nأرسل الرد:",parse_mode="HTML"); return

    if step == "add_keyword_reply":
        aid=state.get("account_id"); w=state.get("keyword","")
        content=await extract_content(msg,aid,f"kw_{w[:20]}")
        if not content: await msg.reply_text("❌"); return
        keyword_replies.setdefault(aid,{})[w]=content
        _sjson(_f_keywords(aid),keyword_replies[aid]); del add_state[uid]
        await msg.reply_text(f"✅ {esc(w)}",parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️",callback_data=f"keyword_menu_{aid}")]])); return

    if step == "add_banned":
        aid=state.get("account_id"); w=(msg.text or "").strip()
        if not w: await msg.reply_text("❌"); return
        banned_words.setdefault(aid,[])
        if w not in banned_words[aid]:
            banned_words[aid].append(w); _sjson(_f_banned(aid),banned_words[aid])
        del add_state[uid]
        await msg.reply_text(f"✅ {esc(w)}",parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️",callback_data=f"sec_words_{aid}")]])); return

    if step == "mute_user":
        aid=state.get("account_id"); t=(msg.text or "").strip()
        if not t.isdigit(): await msg.reply_text("❌"); return
        muted_users.setdefault(aid,set()).add(int(t)); _sset(_f_muted(aid),muted_users[aid])
        del add_state[uid]; await msg.reply_text(f"🔇 {t}",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️",callback_data=f"sec_mute_{aid}")]])); return

    if step == "unmute_user":
        aid=state.get("account_id"); t=(msg.text or "").strip()
        if not t.isdigit(): await msg.reply_text("❌"); return
        muted_users.setdefault(aid,set()).discard(int(t)); _sset(_f_muted(aid),muted_users[aid])
        del add_state[uid]; await msg.reply_text(f"🔊 {t}",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️",callback_data=f"sec_mute_{aid}")]])); return

    if step == "block_user":
        aid=state.get("account_id"); t=(msg.text or "").strip()
        if not t.isdigit(): await msg.reply_text("❌"); return
        del add_state[uid]
        class FQ:
            async def edit_message_text(self, text, parse_mode=None, reply_markup=None):
                await msg.reply_text(text,parse_mode=parse_mode,reply_markup=reply_markup)
        await do_block(FQ(),aid,int(t)); return

    if step == "unblock_user":
        aid=state.get("account_id"); t=(msg.text or "").strip()
        if not t.isdigit(): await msg.reply_text("❌"); return
        del add_state[uid]
        class FQ:
            async def edit_message_text(self, text, parse_mode=None, reply_markup=None):
                await msg.reply_text(text,parse_mode=parse_mode,reply_markup=reply_markup)
        await do_unblock(FQ(),aid,int(t)); return

async def finalize(uid, aid, rec, msg):
    data["accounts"][aid]={"api_id":rec["api_id"],"api_hash":rec["api_hash"],
        "phone":rec["phone"],"added_at":datetime.now(LOCAL_TZ).isoformat()}
    save_data(); load_account_data(aid)
    active_tasks[aid]=asyncio.create_task(run_userbot(aid))
    del add_state[uid]; phone_codes.pop(aid,None)
    try:
        me=await rec["client"].get_me(); nm=esc(me.first_name or "")
    except: nm="?"
    await msg.reply_text(f"✅ <b>تم الدخول</b>\n👤 {nm}\n📱 <code>{esc(rec['phone'])}</code>",
        parse_mode="HTML",reply_markup=hub_account_menu())

# ============ STARTUP ============
async def on_startup(app):
    global app_instance
    app_instance = app
    log.info("🚀 Starting...")
    for aid in data["accounts"]:
        if aid not in active_tasks:
            active_tasks[aid]=asyncio.create_task(run_userbot(aid))
    app.bot_data["health_task"]=asyncio.create_task(health_check_loop(app))
    log.info(f"✅ {len(data['accounts'])} accounts")

async def on_shutdown(app):
    ht=app.bot_data.pop("health_task",None)
    if ht and not ht.done():
        ht.cancel()
        try: await asyncio.wait_for(ht,timeout=3)
        except: pass
    aids=list(set(list(active_clients.keys())+list(active_tasks.keys())))
    for aid in aids:
        try: await stop_userbot(aid)
        except: pass
    ai_managers.clear(); log.info("✅ Stopped")

# ============ MAIN ============
def main():
    log.info("="*60); log.info("🤖 Manager bot"); log.info(f"👤 {OWNER_ID}"); log.info("="*60)
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("list", cmd_list))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("time", cmd_time))
    app.add_handler(CommandHandler("restart", cmd_restart))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, on_message))
    app.post_init = on_startup
    app.post_shutdown = on_shutdown
    log.info("✅ Polling")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)

if __name__ == "__main__":
    main()