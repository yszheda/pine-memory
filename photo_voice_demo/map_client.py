import base64
import binascii
import json
import os
import ssl
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener


KEY_FILE = Path("/root/.config/pineacam/map_api_key")
API = "https://api.modelbest.cn/v1"
SYSTEM_CA_FILE = "/etc/ssl/certs/ca-certificates.crt"
VISION_MODEL = "MiniCPM-V-4.7-1B"
ENGLISH_DESCRIPTION = "Describe the visible objects and their positions in one or two concise English sentences. Do not guess."
VOICE_MODEL = "VoxCPM2"
MAX_WAV = 8 * 1024 * 1024


class MapError(RuntimeError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def post(path, payload, accept, *, timeout=20):
    key = os.environ.get("MAP_API_KEY", "").strip()
    if not key:
        try:
            key = KEY_FILE.read_text().strip()
        except FileNotFoundError:
            pass
    if not key:
        raise MapError("请配置 MAP API Key")
    request = Request(API + path, json.dumps(payload).encode("utf-8"), headers={
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Accept": accept,
    })
    context = ssl.create_default_context(cafile=SYSTEM_CA_FILE)
    return build_opener(HTTPSHandler(context=context), NoRedirect()).open(request, timeout=timeout)


def transport_error(stage, exc):
    # Keep the underlying transport failure in launcher logs without logging request data.
    reason = exc.reason if isinstance(exc, URLError) else exc
    print(f"{stage} transport: {type(reason).__name__}: {reason}", flush=True)
    return MapError(f"{stage} 连接失败")


def describe(jpeg, prompt="请用简体中文口语描述画面中清楚可见的主要物体及位置，限一到两句、60字以内。看不清的内容请说明，不要猜测。只输出描述。"):
    return describe_images([jpeg], prompt, VISION_MODEL)


def describe_images(images, prompt, model):
    content = [{"type": "text", "text": prompt}]
    for jpeg in images:
        url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": url}})
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "stream": False,
        "max_tokens": 160,
    }
    if model != VISION_MODEL:
        payload["chat_template_kwargs"] = {"enable_thinking": False}
        payload["temperature"] = 0
    try:
        with post("/chat/completions", payload, "application/json") as response:
            answer = json.loads(response.read(128 * 1024))["choices"][0]["message"]["content"]
        if isinstance(answer, str) and answer.strip():
            return " ".join(answer.split())
    except HTTPError as exc:
        raise MapError(f"MAP 识别 HTTP {exc.code}") from exc
    except (TimeoutError, URLError, OSError) as exc:
        raise transport_error("MAP 识别", exc) from exc
    except (ValueError, KeyError, IndexError, TypeError):
        pass
    raise MapError("MAP 未返回有效描述")


def synthesize(sentence):
    payload = {"model": VOICE_MODEL, "input": sentence, "response_format": "wav"}
    wav = bytearray()
    completed = False
    deadline = time.monotonic() + 45
    try:
        with post("/audio/speech", payload, "text/event-stream") as response:
            while time.monotonic() < deadline:
                line = response.readline(1024 * 1024)
                if not line:
                    break
                if not line.startswith(b"data:"):
                    continue
                event = json.loads(line[5:])
                kind = event.get("type")
                if kind == "speech.audio.done":
                    completed = True
                    break
                if kind == "error":
                    raise MapError("VoxCPM2 返回合成错误")
                if kind == "speech.audio.delta":
                    wav.extend(base64.b64decode(event.get("audio") or event["delta"], validate=True))
                    if len(wav) > MAX_WAV:
                        raise MapError("VoxCPM2 音频超出长度限制")
    except HTTPError as exc:
        raise MapError(f"VoxCPM2 HTTP {exc.code}") from exc
    except (TimeoutError, URLError, OSError) as exc:
        raise transport_error("VoxCPM2", exc) from exc
    except (ValueError, KeyError, TypeError, AttributeError, binascii.Error) as exc:
        raise MapError("VoxCPM2 音频分片无效") from exc
    if not completed or len(wav) <= 44 or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
        raise MapError("VoxCPM2 未返回完整 WAV")
    return bytes(wav)
