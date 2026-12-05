"""Probe the configured O5 endpoint with silence and a fixed synthetic question."""

import asyncio
import base64
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

sys.path.insert(0, "/maixapp/apps/photo_voice_demo")
import map_client


QUESTION = "你好。请问一加一等于几？请直接回答这个数字。"
PROMPT = "你是松果记忆的语音助手。会话一建立请主动问候一句。用户提问时简短回答。"
FRAME = 16_000 * 4


async def probe(config, question):
    import websockets

    foreground = config["foreground"]
    endpoint = urlsplit(foreground["endpoint"])
    if (endpoint.scheme, endpoint.hostname) not in (
        ("wss", "api.modelbest.cn"), ("wss", "api.modelbest.ai"),
    ):
        raise RuntimeError("Unexpected ModelBest endpoint")
    query = dict(parse_qsl(endpoint.query))
    query["mode"] = "audio"
    query.setdefault("model", "minicpm-o5-realtime")
    url = urlunsplit(endpoint._replace(query=urlencode(query)))
    key = foreground["apiKey"]
    if not key:
        raise RuntimeError("O5 credential is missing")
    header = "additional_headers" if int(websockets.__version__.split(".")[0]) >= 14 else "extra_headers"
    async with websockets.connect(url, open_timeout=10, close_timeout=2, max_size=2 << 20,
                                  **{header: {"Authorization": "Bearer " + key}}) as socket:
        while True:
            message = json.loads(await socket.recv())
            event = message.get("type")
            if event == "session.queue_done":
                await socket.send(json.dumps({"type": "session.init", "payload": {
                    "system_prompt": PROMPT,
                    "config": {"generate_audio": True},
                }}, ensure_ascii=False))
            elif event == "session.created":
                break
            elif event == "error":
                raise RuntimeError("O5 rejected session initialization")
        print("O5 session created", flush=True)
        silent = bytes(FRAME)
        counts = {"before_question": 0, "after_question": 0}
        captions = {"before_question": [], "after_question": []}
        event_counts = {}
        asked = asyncio.Event()

        async def send():
            for pcm in [silent] * 5:
                await send_frame(socket, pcm)
            asked.set()
            question_frames = [question[i:i + FRAME].ljust(FRAME, b"\0")
                               for i in range(0, len(question), FRAME)]
            for pcm in [*question_frames, *([silent] * 12)]:
                await send_frame(socket, pcm)

        async def receive():
            async for packet in socket:
                message = json.loads(packet)
                event = message.get("type")
                event_counts[event] = event_counts.get(event, 0) + 1
                if event == "error":
                    # Never print raw payloads or service credentials.
                    error = message.get("error") or {}
                    raise RuntimeError(f"O5 protocol error ({error.get('code', 'unknown')})")
                if event == "response.output.delta":
                    phase = "after_question" if asked.is_set() else "before_question"
                    if message.get("kind") == "audio":
                        counts[phase] += 1
                    elif message.get("kind") == "text":
                        captions[phase].append(str(message.get("text", "")))

        transmit = asyncio.create_task(send())
        receive_task = asyncio.create_task(receive())
        try:
            done, _ = await asyncio.wait([transmit, receive_task], return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in (transmit, receive_task):
                task.cancel()
            await asyncio.gather(transmit, receive_task, return_exceptions=True)
            await socket.send(json.dumps({"type": "session.close", "reason": "user_stop"}))
        print("Events:", event_counts)
        print("Output audio chunks:", counts)
        for phase, deltas in captions.items():
            print(phase, "".join(deltas).strip() or "(no text)")
        if not counts["after_question"]:
            raise RuntimeError("No audio response to the synthetic question")


async def send_frame(socket, pcm):
    await socket.send(json.dumps({"type": "input.append", "input": {
        "audio": base64.b64encode(pcm).decode("ascii"),
    }}))
    await asyncio.sleep(0.9)


if __name__ == "__main__":
    source = json.loads(Path("/root/o5_config.json").read_text())
    question = subprocess.run(
        ["/usr/local/bin/ffmpeg", "-v", "error", "-f", "wav", "-i", "pipe:0",
         "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"],
        input=map_client.synthesize(QUESTION), capture_output=True, check=True,
    ).stdout
    asyncio.run(asyncio.wait_for(probe(source, question), timeout=45))
