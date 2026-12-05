"""Exercise MAP O5 find-items function calling using a private synthetic fixture."""

import argparse
import asyncio
import base64
import io
import json
import secrets
import subprocess
import sys
import tempfile
import threading
import wave
from collections import Counter
from contextlib import closing, suppress
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "photo_voice_demo"))
import map_client
import memory_store
import voice_memory

ITEM = "测试工牌"
LOCATION = "青色抽屉第二格"
QUESTION = "我同意把这次找物交给 PicoClaw。请查一下测试工牌最后放在哪里。"
PROMPT = ("通过 pineacam_find_items 查询测试工牌最后出现的位置。用户已同意委托，"
          "传入 delegate_confirmed=true。工具返回之前请不要说位置。若没有结果，就说未能核实。")
NAME = "pineacam_find_items"
TTS_REFERENCE = Path("/maixapp/modelbest/current/apps/map_omni_cam2/assets/zh-female-calm.wav")
SAMPLE_RATE = 16_000
FRAME = SAMPLE_RATE * 4


def input_frame(pcm, input_id=None):
    if input_id is not None:
        stream = io.BytesIO()
        with wave.open(stream, "wb") as wav:
            wav.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            wav.writeframes(pcm)
        pcm = stream.getvalue()
    message = {"type": "input.append", "input": {"audio": base64.b64encode(pcm).decode("ascii")}}
    if input_id is not None:
        message["input"]["input_id"] = input_id
    return message

SCHEMA = {
    "type": "object",
    "properties": {
        "items": {"type": "array", "items": {"type": "string"}},
        "question": {"type": "string"},
        "delegate_confirmed": {"type": "boolean"},
    },
    "required": ["items", "question", "delegate_confirmed"],
}
TOOL = {
    "type": "function",
    "function": {"name": NAME, "description": "查询本机物品记录并返回位置", "parameters": SCHEMA},
}


def find(url, token, args, backend):
    request = Request(url, json.dumps(args, ensure_ascii=False).encode(), {
        "Content-Type": "application/json", "Authorization": f"Bearer {token}",
    })
    with urlopen(request, timeout=15) as response:
        result = json.load(response)
    print(f"Isolated /find_items backend={result['backend']}", flush=True)
    if result["backend"] != backend or LOCATION not in json.dumps(result, ensure_ascii=False):
        raise RuntimeError("isolated tool did not return the expected backend and evidence")
    return result


def read_call(event):
    """Consume complete calls from both published FC protocol revisions."""
    if event["type"] == "response.tool_call.args.raw":
        call = event["raw"]
    elif event["type"] == "response.tool_call.done":
        call = event.get("call") or {"error": event.get("error")}
    else:
        return None
    if call.get("error"):
        raise RuntimeError("O5 produced an invalid tool call")
    call_id = event.get("tool_call_id")
    if not isinstance(call_id, str) or not call_id or call.get("name") != NAME:
        raise RuntimeError("O5 supplied an invalid call ID or unexpected tool name")
    args = call.get("arguments")
    if isinstance(args, str):
        args = json.loads(args)
    if (not isinstance(args, dict) or args.get("items") != [ITEM]
            or args.get("delegate_confirmed") is not True
            or not isinstance(args.get("question"), str)):
        raise RuntimeError("O5 did not supply the synthetic target and consent")
    return call_id, args


def tool_result(event, result):
    call_id = event["tool_call_id"]
    serialized = json.dumps(result, ensure_ascii=False)
    if event["type"] == "response.tool_call.done":
        return [{"type": "input.tool_result", "tool_call_id": call_id, "content": result}]
    return [
        {"type": "input.tool_result.delta", "tool_call_id": call_id,
         "delta": {"kind": "text", "text": serialized}},
        {"type": "input.tool_result.done", "tool_call_id": call_id},
    ]


async def exchange(config, audio, url, token, runtime, *, prompt=PROMPT, tools=None,
                   custom_call=None, expected=LOCATION, followups=(), interrupt_after_tool=False):
    tools = tools or [TOOL]
    import websockets

    foreground = config["foreground"]
    upstream = urlsplit(foreground["endpoint"])
    if upstream.scheme != "wss" or upstream.hostname not in {"api.modelbest.cn", "api.modelbest.ai"}:
        raise RuntimeError("unexpected ModelBest endpoint")
    endpoint = foreground["endpoint"]
    if runtime != "configured":
        endpoint = urlunsplit(upstream._replace(query=urlencode({"mode": "audio", "model": "minicpm-o5-realtime"})))
    auth = "additional_headers" if int(websockets.__version__.split(".")[0]) >= 14 else "extra_headers"
    events = Counter()
    sent_calls = set()
    consumed_calls = set()
    grounded_turn = False
    interrupting = False
    interrupted = False
    chunks = 0
    captions = []
    turns = [(audio, expected), *followups]
    turn = 0
    turn_calls = set()

    def record(event):
        events[(event["type"], event.get("kind"))] += 1
        if event["type"] in {"error", "session.closed"}:
            reason = event.get("reason") or "error"
            diagnostic = event.get("diagnostic") or {}
            message = str(diagnostic.get("message", "")).replace(foreground["apiKey"], "<redacted>")
            raise RuntimeError(f"O5 ended the synthetic session ({reason}) {message[:320]}")

    try:
        async with websockets.connect(endpoint, open_timeout=7, close_timeout=2,
                                      **{auth: {"Authorization": "Bearer " + foreground["apiKey"]}}) as ws:
            async def send(message):
                await ws.send(json.dumps(message, ensure_ascii=False))

            while True:
                event = json.loads(await ws.recv())
                record(event)
                if event["type"] == "session.queue_done":
                    payload = {"system_prompt": prompt, "tools": tools, "config": {"generate_audio": True}}
                    if runtime == "fc":
                        payload = {
                            "runtime": "fc_duplex", "protocol_version": "5", "generate_audio": True,
                            "system": {"segments": [{"kind": "text", "text": prompt}], "tools": tools},
                            "tts_prompt_audio": {
                                "source": "base64", "format": "wav",
                                "data": base64.b64encode(TTS_REFERENCE.read_bytes()).decode("ascii"),
                            },
                        }
                    await send({"type": "session.init", "payload": payload})
                if event["type"] == "session.created":
                    details = event.get("session_config") or {}
                    print("O5 session mode:", event.get("mode"), "config fields:", sorted(details), flush=True)
                    break

            async def feed():
                frame_bytes = FRAME // 2 if runtime == "fc" else FRAME
                index = 0
                fed_turn = -1
                while turn < len(turns):
                    if fed_turn != turn:
                        fed_turn = turn
                        question = turns[turn][0]
                        silence = bytes(frame_bytes)
                        pause = [silence] if turn and turns[turn - 1][1] is None else []
                        frames = iter(pause + [question[i:i + frame_bytes].ljust(frame_bytes, b"\0")
                                               for i in range(0, len(question), frame_bytes)] + [silence] * 22)
                    pcm = next(frames, None)
                    if pcm is None:
                        break
                    await send(input_frame(pcm, f"probe-{index}" if runtime == "fc" else None))
                    index += 1
                    await asyncio.sleep(.9)

            async def receive():
                nonlocal chunks, grounded_turn, turn, interrupting, interrupted
                async for packet in ws:
                    event = json.loads(packet)
                    record(event)
                    call = custom_call(event) if custom_call else read_call(event)
                    if call:
                        call_id, args = call
                        if call_id in sent_calls:
                            continue
                        # Queries are always limited to this fixture and the fixed synthetic prompt.
                        if custom_call:
                            result = args
                        else:
                            safe_args = {"items": args["items"], "question": QUESTION, "delegate_confirmed": True}
                            result = await asyncio.to_thread(find, url, token, safe_args, "picoclaw")
                        for message in tool_result(event, result):
                            await send(message)
                        captions.clear()
                        chunks = 0
                        sent_calls.add(call_id)
                        turn_calls.add(call_id)
                        if interrupt_after_tool:
                            interrupting = True
                            await ws.close(code=1011)
                            interrupted = True
                            return
                    elif event["type"] == "response.output.delta":
                        if event.get("kind") == "audio" and event.get("audio"):
                            chunks += 1
                        elif event.get("kind") == "text":
                            captions.append(event.get("text", ""))
                    elif event["type"] == "response.spoken.delta":
                        chunks += bool(event.get("audio"))
                        captions.extend(step["text"] for step in event.get("steps", []) if step.get("kind") == "text")
                    elif event["type"] == "response.unit.started":
                        consumed_calls.update(entry["tool_call_id"] for entry in (event.get("tool_events") or ())
                                              if entry.get("type") == "tool_result")
                    ended = event["type"] == "response.spoken.end" and event.get("reason") == "turn_eos"
                    grounded = bool(turn_calls & consumed_calls) if runtime == "fc" else bool(turn_calls)
                    text = "".join(captions)
                    required_text = turns[turn][1]
                    spoken = (ended or runtime != "fc") and chunks and required_text is not None and required_text in text
                    if grounded and (required_text is None or spoken):
                        message = "tool result consumed" if required_text is None else text
                        print(f"Grounded O5 turn {turn + 1}: {message}", flush=True)
                        turn += 1
                        if turn == len(turns):
                            grounded_turn = True
                            return
                        turn_calls.clear()
                        captions.clear()
                        chunks = 0

            sender = asyncio.create_task(feed())
            receiver = asyncio.create_task(receive())
            try:
                done, _ = await asyncio.wait([sender, receiver], return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    try:
                        task.result()
                    except websockets.exceptions.ConnectionClosed:
                        if task is not sender or not interrupting:
                            raise
                if interrupting and receiver not in done:
                    await receiver
            finally:
                for task in (sender, receiver):
                    task.cancel()
                await asyncio.gather(sender, receiver, return_exceptions=True)
                if ws.close_code is None:
                    with suppress(websockets.exceptions.ConnectionClosed):
                        await send({"type": "session.close"})
    finally:
        print("O5 events:", dict(events), flush=True)
        print(f"O5 completed calls={len(sent_calls)}, consumed={len(sent_calls & consumed_calls)}, "
              f"audio chunks={chunks}, synthetic reply={''.join(captions)}", flush=True)
    if not sent_calls:
        raise RuntimeError("O5 answered without calling the expected isolated tool")
    if interrupt_after_tool and interrupted:
        return
    if not grounded_turn:
        raise RuntimeError("O5 didn't return speech grounded in the synthetic result")


def probe(config=None, runtime="fc", synthetic_audio=None):
    with tempfile.TemporaryDirectory(prefix="pine-find-o5-") as d:
        folder = Path(d)
        memory_store.DATABASE = folder / "fixture.sqlite"
        voice_memory.TOKEN_FILE = folder / "token"
        token = secrets.token_urlsafe(30)
        voice_memory.TOKEN_FILE.touch(mode=0o600)
        voice_memory.TOKEN_FILE.write_text(token)
        with closing(memory_store.connect()) as db:
            voice_memory.placement(db, {
                "item": ITEM, "location": LOCATION, "evidence": "spoken",
            }, save=True)
        with ThreadingHTTPServer(("127.0.0.1", 0), voice_memory.MemoryHandler) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/find_items"
                args = {"items": [ITEM], "question": QUESTION, "delegate_confirmed": False}
                find(url, token, args, "local")
                if runtime == "pico":
                    find(url, token, dict(args, delegate_confirmed=True), "picoclaw")
                if config is not None:
                    audio_input = ["-i", str(synthetic_audio)] if synthetic_audio else ["-f", "wav", "-i", "pipe:0"]
                    wav = None if synthetic_audio else map_client.synthesize(QUESTION)
                    audio = subprocess.run(
                        ["/usr/local/bin/ffmpeg", "-nostdin", "-v", "error", *audio_input,
                         "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le" if runtime == "fc" else "f32le", "pipe:1"],
                        input=wav, check=True, stdout=subprocess.PIPE, timeout=12,
                    ).stdout
                    if not audio:
                        raise RuntimeError("synthetic question is empty")
                    asyncio.run(asyncio.wait_for(exchange(config, audio, url, token, runtime), timeout=42))
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", nargs="?", type=Path, help="board O5 config")
    parser.add_argument("--runtime", choices=("public", "fc", "configured", "pico"), default="fc")
    parser.add_argument("--local-only", action="store_true")
    parser.add_argument("--synthetic-audio", type=Path, help="offline synthesized probe question")
    options = parser.parse_args()
    if options.config and (options.local_only or options.runtime == "pico"):
        parser.error("local and PicoClaw-only probes do not use an O5 config")
    if options.config is None and not options.local_only and options.runtime != "pico":
        parser.error("supply the board O5 config, --local-only, or --runtime pico")
    probe(json.loads(options.config.read_text()) if options.config else None, options.runtime, options.synthetic_audio)
