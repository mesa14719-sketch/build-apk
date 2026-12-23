# language: Python 3.11+, file: chatly_ai.py
# ✨ ChatlyAI — بدون مفتاح API (تسجيل تلقائي)
# لا يحتاج أي توكن من المستخدم

import json
import re
import requests

AI_FOOTER = "\n\n#تم_رد_من_الذكاء_الاصطناعي_نيابه_عني_✅"
AI_FALLBACK = "خلي صاحب الحساب يرد عليك لما يتوفر 🌿"

DEFAULT_SYSTEM_PROMPT = """أنت تكتب رسائل تلغرام نيابة عن صاحب الحساب.

قواعد:
1. اكتب بالعربية فقط.
2. لا تذكر أنك ذكاء اصطناعي.
3. ردود قصيرة: 1-3 أسطر.
4. بدون Markdown.
5. كن طبيعياً كأنك صديق.
"""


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


class ChatlyAIChat:
    """ChatlyAI — بدون مفتاح API"""

    def __init__(self, system_prompt=None):
        self.signup_url = "https://chatlyapp.ai/api/v1/signup/"
        self.chat_url = "https://chatlyapp.ai/api/v1/chats"
        self.token = None
        self.system_prompt = system_prompt or DEFAULT_SYSTEM_PROMPT
        self.history = []

    def _get_token(self):
        try:
            headers = {
                "User-Agent": "okhttp/4.12.0",
                "Accept-Encoding": "gzip",
                "Content-Length": "0",
            }
            r = requests.post(self.signup_url, headers=headers, timeout=15)
            if r.status_code == 200:
                data = r.json()
                self.token = data.get("accessToken", "")
                return bool(self.token)
        except Exception as e:
            print(f"ChatlyAI signup: {e}")
        return False

    def _build_prompt(self, message):
        parts = [self.system_prompt.strip(), ""]
        for item in self.history[-4:]:
            parts.append(f"المستخدم: {item['user']}")
            parts.append(f"أنت: {item['assistant']}")
        if self.history:
            parts.append("")
        parts.append(f"المستخدم: {message}")
        parts.append("أنت:")
        return "\n".join(parts)

    def _send(self, message):
        if not self.token:
            if not self._get_token():
                return None

        headers = {
            "User-Agent": "okhttp/4.12.0",
            "Accept-Encoding": "gzip",
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json; charset=UTF-8",
        }
        payload = {
            "model": "gpt-5-nano",
            "systemContent": self.system_prompt,
            "text": self._build_prompt(message),
        }

        try:
            r = requests.post(
                self.chat_url, headers=headers, json=payload,
                stream=True, timeout=45,
            )

            if r.status_code != 200:
                if not self._get_token():
                    return None
                headers["Authorization"] = f"Bearer {self.token}"
                r = requests.post(
                    self.chat_url, headers=headers, json=payload,
                    stream=True, timeout=45,
                )

            if r.status_code != 200:
                return None

            full = ""
            for line in r.iter_lines(decode_unicode=True):
                if not line:
                    continue
                if line.startswith("data:"):
                    try:
                        clean = line.replace("data:", "", 1).strip()
                        if not clean or clean == "[DONE]":
                            continue
                        data = json.loads(clean)
                        content = data.get("content", "")
                        finish = data.get("finishReason")
                        if content:
                            full += content
                        if finish == "stop":
                            break
                    except Exception:
                        pass
            return full.strip() if full.strip() else None
        except Exception as e:
            print(f"ChatlyAI send: {e}")
            return None

    def chat(self, message):
        if not message or not message.strip():
            return ""

        # محاولة 1
        result = self._send(message)
        if result:
            cleaned = clean_ai_response(result)
            if cleaned:
                self.history.append({"user": message, "assistant": cleaned})
                if len(self.history) > 4:
                    self.history = self.history[-4:]
                return cleaned

        # محاولة 2 — بعد تجديد التوكن
        self.token = None
        result = self._send(message)
        if result:
            cleaned = clean_ai_response(result)
            if cleaned:
                self.history.append({"user": message, "assistant": cleaned})
                if len(self.history) > 4:
                    self.history = self.history[-4:]
                return cleaned

        return ""

    def reset_history(self):
        self.history = []