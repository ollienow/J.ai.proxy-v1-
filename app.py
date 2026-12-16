import os, json, urllib.request, urllib.error
from http.server import HTTPServer, BaseHTTPRequestHandler

SUBDOMAIN = "generativelanguage"
DOMAIN = "googleapis.com"
PATH = "/v1beta/models/"

class ProxyHandler(BaseHTTPRequestHandler):
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")

    def do_OPTIONS(self):
        self.send_response(200)
        self._cors()
        self.end_headers()

    def do_GET(self):
        self.send_response(200)
        self._cors()
        self.end_headers()
        self.wfile.write(b"Proxy is running!")

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            self.send_response(400)
            self._cors()
            self.end_headers()
            return

        auth = self.headers.get("Authorization", "")
        api_key = auth.replace("Bearer ", "").strip()
        model = body.get("model", "gemini-3.5-flash").strip()
        is_stream = body.get("stream", False)

        sys_parts, contents = [], []
        for m in body.get("messages", []):
            role, text = m.get("role"), m.get("content", "")
            if isinstance(text, list):
                text = " ".join(p.get("text", "") for p in text if isinstance(p, dict))
            if not text:
                continue
            if role == "system":
                sys_parts.append({"text": text})
            else:
                g_role = "model" if role == "assistant" else "user"
                if contents and contents[-1]["role"] == g_role:
                    contents[-1]["parts"].append({"text": text})
                else:
                    contents.append({"role": g_role, "parts": [{"text": text}]})

        if not contents:
            contents.append({"role": "user", "parts": [{"text": "Hi"}]})

        gen_config = {
            "temperature": body.get("temperature", 0.9)
        }
        if body.get("top_p") is not None:
            gen_config["topP"] = body.get("top_p")
        
        max_tok = body.get("max_tokens")
        if max_tok and max_tok > 0:
            gen_config["maxOutputTokens"] = max(max_tok, 64)

        payload = {
            "contents": contents,
            "safetySettings": [
                {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_NONE"}
            ],
            "generationConfig": gen_config
        }
        if sys_parts:
            payload["systemInstruction"] = {"parts": sys_parts}

        full_url = f"https://{SUBDOMAIN}.{DOMAIN}{PATH}{model}:generateContent?key={api_key}"
        req = urllib.request.Request(
            full_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"}
        )

        try:
            with urllib.request.urlopen(req) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                candidates = data.get("candidates", [])
                if not candidates or "content" not in candidates[0] or "parts" not in candidates[0]["content"]:
                    reply = f"[Google API response: {json.dumps(data)}]"
                else:
                    # Игнорируем внутренние thought-блоки, чтобы они не засоряли или не ломали ответ, берем только финальный текст
                    text_parts = [p.get("text", "") for p in candidates[0]["content"]["parts"] if not p.get("thought")]
                    if not text_parts:
                        text_parts = [p.get("text", "") for p in candidates[0]["content"]["parts"]]
                    reply = "".join(text_parts)

                self.send_response(200)
                self._cors()
                if is_stream:
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    chunk = {"choices": [{"delta": {"role": "assistant", "content": reply}, "index": 0}]}
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode("utf-8"))
                    self.wfile.write(b"data: [DONE]\n\n")
                else:
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    out = {"choices": [{"message": {"role": "assistant", "content": reply}}]}
                    self.wfile.write(json.dumps(out).encode("utf-8"))
        except urllib.error.HTTPError as e:
            err = e.read().decode("utf-8")
            self.send_response(e.code)
            self._cors()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(err.encode("utf-8"))
        except Exception as e:
            self.send_response(500)
            self._cors()
            self.end_headers()
            self.wfile.write(str(e).encode("utf-8"))

port = int(os.environ.get("PORT", 10000))
HTTPServer(("0.0.0.0", port), ProxyHandler).serve_forever()
