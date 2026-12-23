# language: Python 3.11+, file: ai_bot.py
# 🌐 نظام متعدد مزودي AI + ChatlyAI + Gemini Free
# pip install requests

import os
import json
import re
import time
import requests
from pathlib import Path

# ============ PROVIDERS ============
PROVIDERS = {
    "chatly": {
        "name": "✨ ChatlyAI",
        "url": None,
        "auth_header": None,
        "auth_prefix": None,
        "style": "chatly",
        "key_url": None,
        "no_key": True,
        "models": [
            {"id": "gpt-5-nano", "name": "GPT-5 Nano (Chatly)"},
        ],
    },
    "gemini_free": {
        "name": "💎 Gemini Free",
        "url": None,
        "auth_header": None,
        "auth_prefix": None,
        "style": "gemini_free",
        "key_url": None,
        "no_key": True,
        "models": [
            {"id": "gemini-web", "name": "Gemini Web (بدون مفتاح)"},
        ],
    },
    "groq": {
        "name": "🚀 Groq",
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "auth_header": "Authorization",
        "auth_prefix": "Bearer ",
        "style": "openai",
        "key_url": "https://console.groq.com/keys",
        "models": [
            {"id": "openai/gpt-oss-120b", "name": "GPT-OSS 120B (أفضل)"},
            {"id": "openai/gpt-oss-20b", "name": "GPT-OSS 20B (أسرع)"},
            {"id": "qwen/qwen3.6-27b", "name": "Qwen 3.6 27B"},
            {"id": "llama-3.1-8b-instant", "name": "Llama 3.1 8B"},
        ],
    },
    "gemini": {
        "name": "🔷 Gemini API",
        "url": "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        "auth_header": "x-goog-api-key",
        "auth_prefix": "",
        "style": "gemini",
        "key_url": "https://aistudio.google.com/app/apikey",
        "models": [
            {"id": "gemini-2.0-flash", "name": "Gemini 2.0 Flash"},
            {"id": "gemini-2.0-flash-lite", "name": "Gemini 2.0 Flash Lite"},
            {"id": "gemini-1.5-flash", "name": "Gemini 1.5 Flash"},
            {"id": "gemini-1.5-pro", "name": "Gemini 1.5 Pro"},
        ],
    },
    "openrouter": {
        "name": "🌐 OpenRouter",
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "auth_header": "Authorization",
        "auth_prefix": "Bearer ",
        "style": "openai",
        "key_url": "https://openrouter.ai/keys",
        "models": [
            {"id": "meta-llama/llama-3.3-70b-instruct:free", "name": "Llama 3.3 70B (مجاني)"},
            {"id": "google/gemma-2-9b-it:free", "name": "Gemma 2 9B (مجاني)"},
            {"id": "qwen/qwen-2.5-72b-instruct:free", "name": "Qwen 2.5 72B (مجاني)"},
        ],
    },
    "openai": {
        "name": "🤖 OpenAI",
        "url": "https://api.openai.com/v1/chat/completions",
        "auth_header": "Authorization",
        "auth_prefix": "Bearer ",
        "style": "openai",
        "key_url": "https://platform.openai.com/api-keys",
        "models": [
            {"id": "gpt-4o-mini", "name": "GPT-4o Mini"},
            {"id": "gpt-4o", "name": "GPT-4o"},
            {"id": "gpt-3.5-turbo", "name": "GPT-3.5 Turbo"},
        ],
    },
    "deepseek": {
        "name": "🐋 DeepSeek",
        "url": "https://api.deepseek.com/chat/completions",
        "auth_header": "Authorization",
        "auth_prefix": "Bearer ",
        "style": "openai",
        "key_url": "https://platform.deepseek.com/api_keys",
        "models": [
            {"id": "deepseek-chat", "name": "DeepSeek Chat"},
            {"id": "deepseek-reasoner", "name": "DeepSeek Reasoner"},
        ],
    },
    "together": {
        "name": "⚡ Together AI",
        "url": "https://api.together.xyz/v1/chat/completions",
        "auth_header": "Authorization",
        "auth_prefix": "Bearer ",
        "style": "openai",
        "key_url": "https://api.together.xyz/settings/api-keys",
        "models": [
            {"id": "meta-llama/Llama-3.3-70B-Instruct-Turbo", "name": "Llama 3.3 70B"},
            {"id": "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo", "name": "Llama 3.1 8B"},
        ],
    },
}

CONFIG_FILE = Path("ai_providers.json")
AI_FOOTER = "\n\n#تم_رد_من_الذكاء_الاصطناعي_نيابه_عني_✅"
AI_FALLBACK = "خلي صاحب الحساب يرد عليك لما يتوفر 🌿"

DEFAULT_SYSTEM_PROMPT = """أنت تكتب رسائل تلغرام نيابة عن صاحب الحساب.

قواعد صارمة:
1. اكتب بالعربية فقط.
2. لا تذكر أنك ذكاء اصطناعي.
3. ردود قصيرة: من سطر إلى ثلاثة أسطر.
4. لا تستخدم Markdown أو رموز مثل ** ## -.
5. لا تكتب مقدمات مثل "سؤال ممتاز" أو "بالتأكيد".
6. إذا لم تعرف الجواب قل: "خلي صاحب الحساب يرد عليك لما يتوفر".
7. كن طبيعيًا كأنك إنسان يرد على صديقه.
"""

# ============ CONFIG ============
def load_config():
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    env_key = os.getenv("GROQ_API_KEY", "")
    if env_key:
        return {
            "active": "groq",
            "accounts": {
                "groq": {"api_key": env_key, "model": "openai/gpt-oss-120b"}
            }
        }
    return {"active": None, "accounts": {}}


def save_config(cfg):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"save_config error: {e}")


def add_api_key(provider, api_key, model=None):
    if provider not in PROVIDERS:
        return False
    cfg = load_config()
    accs = cfg.setdefault("accounts", {})
    if provider not in accs:
        accs[provider] = {}
    if not PROVIDERS[provider].get("no_key"):
        accs[provider]["api_key"] = api_key.strip() if api_key else ""
    if model:
        accs[provider]["model"] = model
    elif "model" not in accs[provider]:
        accs[provider]["model"] = PROVIDERS[provider]["models"][0]["id"]
    if not cfg.get("active"):
        cfg["active"] = provider
    save_config(cfg)
    return True


def remove_api_key(provider):
    if PROVIDERS.get(provider, {}).get("no_key"):
        return False
    cfg = load_config()
    accs = cfg.get("accounts", {})
    if provider in accs:
        del accs[provider]
        if cfg.get("active") == provider:
            remaining = list(accs.keys())
            cfg["active"] = remaining[0] if remaining else None
        save_config(cfg)
        return True
    return False


def set_active_provider(provider):
    if provider not in PROVIDERS:
        return False
    cfg = load_config()
    accs = cfg.setdefault("accounts", {})
    info = PROVIDERS[provider]
    if info.get("no_key"):
        if provider not in accs:
            accs[provider] = {"model": info["models"][0]["id"]}
        cfg["active"] = provider
        save_config(cfg)
        return True
    if provider in accs and accs[provider].get("api_key"):
        cfg["active"] = provider
        save_config(cfg)
        return True
    return False


def set_model(provider, model):
    cfg = load_config()
    accs = cfg.get("accounts", {})
    if provider in accs:
        accs[provider]["model"] = model
        save_config(cfg)
        return True
    return False


def get_active_provider():
    cfg = load_config()
    active = cfg.get("active")
    if not active or active not in PROVIDERS:
        return None, None, None
    info = PROVIDERS[active]
    if info.get("no_key"):
        acc = cfg.get("accounts", {}).get(active, {})
        model = acc.get("model") or info["models"][0]["id"]
        return active, "", model
    acc = cfg.get("accounts", {}).get(active)
    if not acc or not acc.get("api_key"):
        return None, None, None
    return active, acc["api_key"], acc.get("model")


def list_providers():
    cfg = load_config()
    accs = cfg.get("accounts", {})
    active = cfg.get("active")
    result = []
    for pid, info in PROVIDERS.items():
        if info.get("no_key"):
            has_key = True
        else:
            has_key = pid in accs and accs[pid].get("api_key")
        result.append({
            "id": pid,
            "name": info["name"],
            "has_key": bool(has_key),
            "is_active": pid == active,
            "model": accs.get(pid, {}).get("model") if has_key else None,
            "no_key": info.get("no_key", False),
        })
    return result


def get_provider_model_name(pid):
    cfg = load_config()
    model_id = cfg.get("accounts", {}).get(pid, {}).get("model")
    if not model_id:
        return PROVIDERS[pid]["models"][0]["name"] if pid in PROVIDERS else "—"
    for m in PROVIDERS[pid]["models"]:
        if m["id"] == model_id:
            return m["name"]
    return model_id


# ============ TEST KEY ============
def test_api_key(provider, api_key, model=None):
    if provider not in PROVIDERS:
        return False, "❌ مزود غير معروف"

    info = PROVIDERS[provider]

    # ✨ ChatlyAI
    if info.get("style") == "chatly":
        try:
            from chatly_ai import ChatlyAIChat
            bot = ChatlyAIChat()
            result = bot.chat("قل: مرحبا")
            if result:
                return True, "✅ ChatlyAI يعمل"
            return False, "❌ لم يُرجع رداً"
        except Exception as e:
            return False, f"❌ {str(e)[:60]}"

    # 💎 Gemini Free
    if info.get("style") == "gemini_free":
        try:
            from gemini_free import GeminiFreeChat
            bot = GeminiFreeChat()
            result = bot.chat("قل: مرحبا")
            if result:
                return True, "✅ Gemini Free يعمل"
            return False, "❌ لم يُرجع رداً"
        except Exception as e:
            return False, f"❌ {str(e)[:60]}"

    # مزودين بمفتاح
    model = model or info["models"][0]["id"]

    try:
        if info["style"] == "openai":
            headers = {
                info["auth_header"]: info["auth_prefix"] + api_key,
                "Content-Type": "application/json",
            }
            payload = {
                "model": model,
                "messages": [{"role": "user", "content": "hi"}],
                "max_tokens": 10,
                "temperature": 0,
            }
            r = requests.post(info["url"], headers=headers, json=payload, timeout=20)
            if r.status_code == 200:
                return True, f"✅ المفتاح يعمل مع {model}"
            if r.status_code == 401:
                return False, "❌ المفتاح خاطئ"
            if r.status_code == 429:
                return True, "✅ المفتاح صحيح (وصلت للحد)"
            return False, f"❌ خطأ {r.status_code}"

        elif info["style"] == "gemini":
            url = info["url"].replace("{model}", model)
            headers = {
                info["auth_header"]: api_key,
                "Content-Type": "application/json",
            }
            payload = {"contents": [{"parts": [{"text": "hi"}]}]}
            r = requests.post(url, headers=headers, json=payload, timeout=20)
            if r.status_code == 200:
                return True, f"✅ المفتاح يعمل مع {model}"
            if r.status_code in (401, 403):
                return False, "❌ المفتاح خاطئ"
            return False, f"❌ خطأ {r.status_code}"

    except requests.exceptions.Timeout:
        return False, "⏱️ انتهت المهلة"
    except Exception as e:
        return False, f"❌ {str(e)[:60]}"

    return False, "❌ مزود غير مدعوم"


# ============ CLEAN ============
def clean_ai_response(text):
    if not text:
        return ""
    for marker in ["Thinking Process:", "Reasoning:", "Let me think"]:
        if marker in text:
            parts = text.split(marker, 1)
            if len(parts) > 1:
                text = parts[1].strip()
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\*(.+?)\*", r"\1", text)
    text = re.sub(r"`(.+?)`", r"\1", text)
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ============ UNIVERSAL BOT ============
class UniversalBot:
    def __init__(self, system_prompt=None):
        self.system_prompt = system_prompt or DEFAULT_SYSTEM_PROMPT
        self.history = [{"role": "system", "content": self.system_prompt}]
        self.last_request = 0
        self.session = requests.Session()
        self._gf_bot = None
        self._chatly_bot = None

    def _build(self, info, api_key, message, model):
        style = info["style"]
        if style == "openai":
            headers = {
                info["auth_header"]: info["auth_prefix"] + api_key,
                "Content-Type": "application/json",
            }
            payload = {
                "model": model,
                "messages": self.history + [{"role": "user", "content": message}],
                "temperature": 0.7,
                "max_tokens": 400,
                "top_p": 0.9,
                "stream": False,
            }
            return info["url"], headers, payload, "openai"
        elif style == "gemini":
            headers = {
                info["auth_header"]: api_key,
                "Content-Type": "application/json",
            }
            contents = []
            for msg in self.history + [{"role": "user", "content": message}]:
                role = "user" if msg["role"] in ("user", "system") else "model"
                contents.append({"role": role, "parts": [{"text": msg["content"]}]})
            payload = {"contents": contents}
            url = info["url"].replace("{model}", model)
            return url, headers, payload, "gemini"
        return None, None, None, None

    def _parse(self, data, style):
        try:
            if style == "openai":
                return data["choices"][0]["message"]["content"]
            if style == "gemini":
                return data["candidates"][0]["content"]["parts"][0]["text"]
        except Exception:
            pass
        return ""

    def _send(self, info, api_key, message, model):
        url, headers, payload, style = self._build(info, api_key, message, model)
        if not url:
            return "", "BAD_STYLE"
        try:
            r = self.session.post(url, headers=headers, json=payload, timeout=25)
        except requests.exceptions.Timeout:
            return "", "TIMEOUT"
        except requests.exceptions.ConnectionError:
            return "", "CONNECTION"
        except Exception as e:
            return "", f"EXC:{str(e)[:40]}"

        if r.status_code == 429: return "", "RATE_LIMIT"
        if r.status_code == 401: return "", "BAD_KEY"
        if r.status_code == 402: return "", "NO_CREDIT"
        if r.status_code == 404: return "", "NOT_FOUND"
        if r.status_code >= 500: return "", f"SRV_{r.status_code}"
        if r.status_code != 200: return "", f"HTTP_{r.status_code}"

        try:
            data = r.json()
            c = self._parse(data, style)
            return (c, "OK") if c else ("", "EMPTY")
        except Exception as e:
            return "", f"PARSE:{str(e)[:30]}"

    def chat(self, message):
        pid, key, model = get_active_provider()
        if not pid:
            return ""
        info = PROVIDERS[pid]
        model = model or info["models"][0]["id"]

        # ✨ ChatlyAI
        if info["style"] == "chatly":
            if self._chatly_bot is None:
                try:
                    from chatly_ai import ChatlyAIChat
                    self._chatly_bot = ChatlyAIChat(self.system_prompt)
                except Exception as e:
                    print(f"ChatlyAI import: {e}")
                    return ""
            try:
                result = self._chatly_bot.chat(message)
                return result if result else ""
            except Exception as e:
                print(f"ChatlyAI error: {e}")
                return ""

        # 💎 Gemini Free
        if info["style"] == "gemini_free":
            if self._gf_bot is None:
                try:
                    from gemini_free import GeminiFreeChat
                    self._gf_bot = GeminiFreeChat(self.system_prompt)
                except Exception as e:
                    print(f"GeminiFree import: {e}")
                    return ""
            try:
                result = self._gf_bot.chat(message)
                return result if result else ""
            except Exception as e:
                print(f"GeminiFree error: {e}")
                return ""

        # مزودين بمفتاح
        diff = time.time() - self.last_request
        if diff < 0.3:
            time.sleep(0.3 - diff)

        text, status = self._send(info, key, message, model)
        self.last_request = time.time()

        if status == "NOT_FOUND":
            print(f"   🔄 {model} غير متاح → {info['models'][0]['id']}")
            text, status = self._send(info, key, message, info["models"][0]["id"])
            self.last_request = time.time()

        if status == "OK":
            cleaned = clean_ai_response(text)
            if cleaned:
                self.history.append({"role": "user", "content": message})
                self.history.append({"role": "assistant", "content": cleaned})
                if len(self.history) > 13:
                    self.history = [self.history[0]] + self.history[-12:]
                return cleaned

        print(f"   ⚠️ {pid} attempt 1 → {status}")
        time.sleep(2 if status == "RATE_LIMIT" else 1)

        text, status = self._send(info, key, message, model)
        self.last_request = time.time()
        if status == "OK":
            cleaned = clean_ai_response(text)
            if cleaned:
                self.history.append({"role": "user", "content": message})
                self.history.append({"role": "assistant", "content": cleaned})
                if len(self.history) > 13:
                    self.history = [self.history[0]] + self.history[-12:]
                return cleaned

        print(f"   ❌ {pid} attempt 2 → {status}")
        return ""

    def reset_history(self):
        if self._gf_bot:
            self._gf_bot.reset_history()
        if self._chatly_bot:
            self._chatly_bot.reset_history()
        self.history = [{"role": "system", "content": self.system_prompt}]


# ============ AI MANAGER ============
class AIManager:
    def __init__(self, model_id=2, include_reasoning=False, system_prompt=None):
        self.system_prompt = system_prompt or DEFAULT_SYSTEM_PROMPT
        self.bots = {}
        self._last_key = None

    def _current_key(self):
        pid, key, model = get_active_provider()
        return f"{pid}:{model}" if pid else None

    def reply(self, user_id, message):
        cur = self._current_key()
        if cur != self._last_key:
            self.bots.clear()
            self._last_key = cur

        if user_id not in self.bots:
            self.bots[user_id] = UniversalBot(self.system_prompt)
        try:
            result = self.bots[user_id].chat(message)
            return result if result else f"__FB__{AI_FALLBACK}"
        except Exception as e:
            print(f"AI exception: {e}")
            return f"__FB__{AI_FALLBACK}"

    def reset(self, uid): self.bots.pop(uid, None)
    def reset_all(self): self.bots.clear()
    def count(self): return len(self.bots)

    def switch_model(self):
        cfg = load_config()
        accs = list(cfg.get("accounts", {}).keys())
        if not accs:
            return "❌ لا يوجد مزود"
        cur = cfg.get("active")
        try:
            i = accs.index(cur)
            nxt = accs[(i + 1) % len(accs)]
        except (ValueError, IndexError):
            nxt = accs[0]
        set_active_provider(nxt)
        self.bots.clear()
        self._last_key = None
        return PROVIDERS[nxt]["name"]

    def set_system_prompt(self, p):
        self.system_prompt = p.strip()
        self.bots.clear()
        return self.system_prompt

    @property
    def model_name(self):
        pid, _, _ = get_active_provider()
        if not pid:
            return "❌ لا يوجد مزود"
        mname = get_provider_model_name(pid)
        return f"{PROVIDERS[pid]['name']} • {mname}"