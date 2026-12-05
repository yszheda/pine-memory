"""Opt-in real O5 protocol probe with synthetic speech. Never invokes live memory tools."""
import argparse
import asyncio
from contextlib import closing
import json
from pathlib import Path
import subprocess
import tempfile
from urllib.request import Request, urlopen

from probe_voice_find_item import exchange, map_client, memory_store
import configure_voice
import desk_voice
import item_dialog
import view_memory


def run(recall):
    question = "我刚才拍照记的那件东西放在哪了？" if recall else "帮我记住，我把这个放在这里了。"
    audio = subprocess.run(["/usr/local/bin/ffmpeg","-v","error","-i","pipe:0","-ac","1","-ar","16000",
                            "-f","s16le","pipe:1"],input=map_client.synthesize(question),
                           stdout=subprocess.PIPE,check=True,timeout=12).stdout
    config = json.loads(configure_voice.CONFIG.read_text())
    with tempfile.TemporaryDirectory() as tmp, desk_voice.session_tool(Path(tmp),remember_view=True) as session:
        memory_store.DATABASE = Path(tmp)/"sample.db"
        with closing(memory_store.connect()) as db:
            view_memory.save(db,"2026-12-04T10:00:00+08:00",b"\xff\xd8fixture\xff\xd9",155,290,"黑色耳机盒","黄色杯子左侧")
        view = json.loads((Path(tmp)/desk_voice.VIEW_TOOL_FILE).read_text())
        desk = json.loads((Path(tmp)/desk_voice.TOOL_FILE).read_text())
        specs = [t for t in config["tools"]["custom"]["http"] if t["name"].startswith("pineacam_")
                 and t["name"] not in (view["name"],desk["name"])] + [desk,view]
        tools = [dict(type="function",function={k:t[k] for k in ("name","description","parameters")}) for t in specs]
        prompt = "\n".join([configure_voice.PROMPT,desk_voice.PROMPT,desk_voice.VIEW_PROMPT])
        def call(event):
            if event["type"] != "response.tool_call.done":
                return None
            tool = event.get("call") or {}
            name = tool.get("name")
            args = tool.get("arguments",{})
            if isinstance(args,str):
                args=json.loads(args)
            print("Synthetic tool",name,flush=True)
            if recall:
                assert name == "pineacam_find_items" and args["items"] == ["最近拍照记的物品"]
                result = item_dialog.find(dict(args,delegate_confirmed=False))
                assert result["results"][0]["records"][0]["photo_id"] == 1
            else:
                assert name == view["name"]
                session.ready(True)
                req = Request(view["url"],json.dumps(args).encode(),view["headers"])
                with urlopen(req,timeout=2) as response:
                    result=json.load(response)
                assert session.pending()[0]=="remember_view" and result["status"]=="pending"
            return event["tool_call_id"],result
        print("Synthetic question",question,"tool count",len(tools),flush=True)
        asyncio.run(asyncio.wait_for(exchange(config,audio,None,None,"fc",prompt=prompt,tools=tools,
                                              custom_call=call,expected="杯" if recall else "取景"),timeout=48))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send-synthetic",action="store_true",required=True)
    parser.add_argument("--recall",action="store_true")
    run(parser.parse_args().recall)
