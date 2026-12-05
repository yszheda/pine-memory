"""Check board English vision and O5 with supplied WAVs and an isolated database."""
import argparse
import asyncio
from contextlib import closing
import json
from pathlib import Path
import tempfile
import time
from unittest.mock import Mock, patch
import wave

from probe_voice_find_item import exchange, memory_store
import desk_voice
import finger_memory
import item_dialog
import voice_session


def audio(path):
    with wave.open(str(path)) as source:
        if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (1, 2, 16000):
            raise ValueError("Need a synthetic 16 kHz mono PCM16 WAV")
        return source.readframes(source.getnframes())


def run(photo, prepare_audio, find_audio, finish_audio):
    with tempfile.TemporaryDirectory(prefix="pine-en-camera-") as tmp:
        folder = Path(tmp)
        session = finger_memory.Session(language="en")
        fixture = finger_memory.Shot("2026-12-05T09:00:00+08:00", photo.read_bytes(), (177, 246, 143, 224))
        with patch.object(memory_store, "DATABASE", folder / "fixture.sqlite"):
            started = time.monotonic()
            target, values = session.identify(fixture, False)
            assert "earbud" in values["item"].casefold() and "yellow" in values["place"].casefold(), values
            status, payload = session.finish_quick((target, values))
            print(f"English pointing {payload['status']} in {time.monotonic()-started:.3f}s: {values}", flush=True)
            if payload["status"] == "review":
                # Run the same explicit local confirmation that O5 would relay.
                session.ready(True)
                status, payload = session.submit({"action": "confirm", "utterance": "Confirm save"})
            assert status == 200 and payload["status"] == "saved", payload
            with closing(memory_store.connect()) as db:
                row, = db.execute("SELECT item, location, evidence FROM placements").fetchall()
                assert row["item"] == values["item"] and row["location"] == values["place"]
                print("Verified English SQLite read-back:", dict(row), flush=True)

            with desk_voice.session_tool(folder, remember_view=True, observation=False,
                                         finger=session, language="en") as local:
                tool = json.loads((folder / desk_voice.VIEW_TOOL_FILE).read_text())
                target_config = folder / "o5.json"
                voice_session.session_config(voice_session.O5_CONFIG, target_config, view_tool=tool, language="en")
                config = json.loads(target_config.read_text())
                required = {desk_voice.VIEW_TOOL_NAME, "pineacam_find_items"}
                specs = [dict(type="function", function={k: entry[k] for k in ("name", "description", "parameters")})
                         for entry in config["tools"]["custom"]["http"] if entry["name"] in required]
                result_by_call = {}
                measured_actions = []

                def tool_call(event):
                    if event["type"] != "response.tool_call.done":
                        return None
                    call_id = event["tool_call_id"]
                    if call_id in result_by_call:
                        return call_id, result_by_call[call_id]
                    call = event["call"]
                    name, args = call["name"], call["arguments"]
                    if isinstance(args, str):
                        args = json.loads(args)
                    if name == desk_voice.VIEW_TOOL_NAME and not measured_actions:
                        assert args["action"] == "prepare"
                        local.ready(True)
                        code, result = local.submit_view(args)
                        assert code == 200 and result["status"] == "pending", result
                        assert local.submit_spoken({})[1]["status"] == "view_pending"
                        code, cancelled = local.submit_view({"action": "cancel", "utterance": "Cancel memory."})
                        assert code == 200 and cancelled["status"] == "cancelled"
                    elif name == "pineacam_find_items" and measured_actions == [desk_voice.VIEW_TOOL_NAME]:
                        assert args.get("delegate_confirmed") is False
                        result = item_dialog.find(args)
                        found = [row for item in result.get("results", []) for row in item.get("records", [])]
                        assert result["backend"] == "local" and found and found[0]["photo_id"] == payload["photo_id"], args
                        assert "yellow" in found[0]["detail"].casefold()
                    elif name == desk_voice.VIEW_TOOL_NAME and measured_actions == [desk_voice.VIEW_TOOL_NAME, "pineacam_find_items"]:
                        assert args["action"] == "finish"
                        local.ready(True)
                        code, result = local.submit_view(args)
                        assert code == 200 and result["status"] == "ending", result
                    else:
                        raise AssertionError(f"Unexpected fixture action: {name}")
                    measured_actions.append(name)
                    print("English O5 tool consumed synthetic request:", name, flush=True)
                    result_by_call[call_id] = result
                    return call_id, result

                asyncio.run(asyncio.wait_for(exchange(
                    config, audio(prepare_audio), None, None, "fc", prompt=config["foreground"]["taskPrompt"],
                    tools=specs, custom_call=tool_call, expected="picture",
                    followups=[(audio(find_audio), "yellow mug"), (audio(finish_audio), None)]), 60))
                assert measured_actions == [desk_voice.VIEW_TOOL_NAME, "pineacam_find_items", desk_voice.VIEW_TOOL_NAME], measured_actions
                assert local.pending()[0] == "ending"
                # Consume the real O5 exit in the normal UI loop. The display,
                # mic lease and process are fixtures, so no hardware is opened.
                demo = Mock()
                demo.touch.read.return_value = (0, 0, False)
                application = Mock()
                application.need_exit.return_value = False
                process = Mock()
                process.poll.return_value = None
                log, lease = folder / "test-session.log", folder / "ui-lease"
                log.write_text("o5.session: state -> Ready\n")
                with patch.object(voice_session, "mic_active", return_value=True):
                    ended = voice_session.wait_for_dialog(demo, Mock(), application, "fixture", process,
                                                          lease, log, time.monotonic(), local)
                assert ended == "语音已结束", ended
                print("Production UI loop applied the real English exit and returned to preview", flush=True)
                with closing(memory_store.connect()) as db:
                    assert db.execute("SELECT count(*) FROM placements").fetchone()[0] == 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send-synthetic", action="store_true", required=True)
    parser.add_argument("photo", type=Path)
    parser.add_argument("prepare_audio", type=Path)
    parser.add_argument("find_audio", type=Path, help="Synthetic request for the last photographed item, without assuming its label")
    parser.add_argument("finish_audio", type=Path)
    args = parser.parse_args()
    run(args.photo, args.prepare_audio, args.find_audio, args.finish_audio)
