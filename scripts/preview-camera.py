"""Build an offline walkthrough from the actual camera menu definitions."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import json
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_camera_navigation import load_camera, memory_store

main, demo = load_camera()
demo.wake_enabled = demo.wake_ready = True
ui = demo.history
pages = {}


def page(key, title, buttons, lines, links, tip, scene=""):
    assert len(links) == len(buttons), (key, buttons, links)
    pages[key] = dict(title=title, buttons=[[*button, target] for button, target in zip(buttons, links)],
                      lines=lines, tip=tip, scene=scene)


def taken(key, call, links, tip, scene=""):
    args = call.args
    page(key, args[0], args[1], args[2] if len(args)>2 else [], links, tip, scene)


def home(key, links, tip):
    buttons = [(name,x,3,w,54) for name,x,w,_ in demo.header_buttons()]
    label = "取样时暂停唤醒和桌面观察 · 取消可回到取景" if demo.teaching else "你好松果 · 指物会上传一张并记位置"
    lines = [(42,69,label),(18,438,demo.preview_hint())]
    if demo.teaching:
        lines.append((175,17,"教它认物 · 保存外观和名字"))
    else:
        buttons.append(("记这里",455,427,177,52))
        links.append("point")
        if demo.observer:
            lines[-1]=(18,438,"观察中 · 手动拍会上传")
    page(key,"",buttons,lines,links,tip,"sample" if demo.teaching else "view")


home("home",["find","auto","photos","voice","more"],"试试下面这句。真机在「更多」开启唤醒后，指着已经放好的物品说。松果会上传一张画面识别，清楚就记住。")
pages["home"]["speech"] = [("松果，帮我记住这个放在这里","instantHome"),("你好松果","voice")]
pages["home"]["examples"] = [("试试位置看不清时怎么回答","unclear"),("试试没看清手指","missed")]
demo.desk_saved = 0
demo.observer = SimpleNamespace(baseline=[])
home("desk",["find","home","photos","voice","more"],"固定相机。开始时先建立基准，之后识别到物品变化才存图。点停止观察结束。")
demo.observer = None
demo.teaching = True
home("teach",["home"],"点画面取样。取样只教松果认外观，记位置请回首页点「记这里」。")
demo.teaching = False
ui.screen = Mock(return_value=0)
demo.auto_menu()
taken("auto",ui.screen.call_args,["home","desk","wear"],"先选场景。只有点了对应的开始按钮才会自动拍。")
demo.more_menu()
taken("more",ui.screen.call_args,["home","teach",None,None,"permit"],"偶尔才用的认物、唤醒、免确认和退出集中在这里。")
demo.toggle_hands_free()
taken("permit",ui.screen.call_args,["back","allow"],"授权仅在本次运行有效。预览不会改变你的设备设置。")
page("wear","● 随身拍正在选照片",[("息屏继续拍",482,20,136,54),("停止随身拍，返回取景",30,388,580,60)],
     [(30,116,"本次已保存 0 张 · 照片留在本机"),(30,230,"息屏后仍会拍照。息屏时轻触任意位置即停止。"),(30,280,"在「看照片」里可逐张补识别。")],
     ["dark","home"],"手动开始，自动选帧。不会感知佩戴状态。亮屏时点底部按钮停止。")
page("dark","",[("模拟轻触息屏设备",156,204,328,72)],[],["home"],"真机此时不亮屏，仍在选拍。触屏会停止并回到取景。")
def conversation(key, tip, speech, *, place=False, handoff=False):
    buttons = [("去取景",128,350,176,54),("取消",336,350,176,54)] if handoff else [("结束对话",242,350,156,54)]
    links = ["point","resume"] if handoff else ["resume"]
    hints = ["指着物品说","「拍照识别」","也可点去取景"] if handoff else ["试着问松果","现在看到什么？","或指着物品说","记住这个放在这里"]
    if key in ("voiceItem","voicePlace"):
        hints = ["请听松果回答","没看清时再补充","说取消可放弃"]
    lines = [(454,24,"● 语音对话"),(454,60,"已连接 · 请说话"),(14,432,"问画面或指物识别时发单张给 ModelBest · 说「关闭对话」可退出")]
    lines += [(454,104+i*38,t) for i,t in enumerate(hints)]
    page(key,"",buttons,lines,links,tip,"livePlace" if place else "liveItem")
    pages[key]["speech"] = speech + [("关闭对话，不想跟你说了","resume")]

questions = [("你现在看到了什么","voiceLook"),("松果，帮我记住这个放在这里","instant"),("帮我拍照记住这个","handoff"),
             ("开始桌面观察","request"),("停止观察","stopped")]
conversation("voice","相机在对话时继续取景。下面的按钮模拟说话，不会打开麦克风。",questions)
conversation("voiceLook","松果说「我看到手指正指向黑色耳机盒，旁边有黄色杯子和蓝色本子。」这次只回答，没有存照片。",questions[1:])
conversation("handoff","松果说「食指靠近物品，保持指向。说拍照识别，会拍一张发给云端 ModelBest。也可以取消。」", [("拍照识别","voiceItem"),("取消记忆","voice")],handoff=True)
conversation("voiceItem","松果说「黑色耳机盒放在木桌上，黄色杯子左侧。对的话说确认保存。要换位置就指着说拍这里。」", [("确认保存","voiceDone"),("拍这里","voicePlace"),("取消记忆","voice")])
conversation("voicePlace","你改指抽屉。松果说「要记住黑色耳机盒放在抽屉里的蓝色收纳盒，对吗？」", [("确认保存","placeDone"),("取消记忆","voice")],place=True)
def returned(key, tip, notice):
    home(key,["find","auto","photos","voice","more"],tip)
    pages[key]["lines"][-1] = (18,438,notice)

returned("instantHome","松果说「记住了，黑色耳机盒放在木桌上，黄色杯子左侧。」照片和位置已记下，回到取景。","记住了，耳机盒在黄杯左侧")
pages["instantHome"]["speech"] = [("你好松果","askAgain")]
pages["instantHome"]["examples"] = pages["home"]["examples"]
conversation("askAgain","又想找耳机盒了？连物品名也可以省略。", [("刚才拍照记的那件在哪","autoRecall")])
conversation("unclear","松果问「我看到黑色耳机盒，它放在哪儿？」还没保存。等语音接通，直接回答地点。", [("在玄关蓝色盒子里","clarified"),("取消记忆","discarded")])
pages["unclear"]["buttons"][0][-1] = "discarded"
pages["unclear"]["speech"][-1] = ("关闭对话","discarded")
returned("clarified","松果说「记住了，黑色耳机盒放在玄关蓝色盒子里。」位置补齐，松果已退出追问。","记住了，耳机盒在玄关蓝盒里")
returned("discarded","已放弃这次草稿，回到取景。","这次没有保存")
returned("missed","松果没有看清你指的是哪件，这次没有保存。靠近一点，把指尖和物品一起放进画面，再说一次。","没看清指向，请重新指一次")
pages["missed"]["speech"] = pages["home"]["speech"]
conversation("autoRecall","松果说「上次照片里识别到黑色耳机盒在黄色杯子左侧。可以翻原图核对。」",[])
conversation("instant","松果说「记住了，黑色耳机盒放在木桌上，黄色杯子左侧。」这是模拟的自动识别记录。看不清时松果才会追问。", [("刚才拍照记的那件在哪","autoRecall")])
conversation("voiceDone","已在预览中确认耳机盒在黄色杯子左侧。真机会保存照片编号，之后可问「刚才拍照记的那件在哪？」。", [("刚才拍照记的那件在哪","voiceRecall")])
conversation("placeDone","已在预览中确认耳机盒在蓝色收纳盒里。真机可在照片详情切换物品图和位置图。", [("刚才拍照记的那件在哪","placeRecall")],place=True)
conversation("voiceRecall","松果说「你刚才确认黑色耳机盒在木桌上，黄色杯子左侧。这是当时的记录。」",[])
conversation("placeRecall","松果说「你刚才确认黑色耳机盒放在抽屉里的蓝色收纳盒。这是当时的记录。」",[],place=True)
page("point","记这里 · 点画面里的那件物品",[("取消",519,3,110,50)],[(18,436,"把物品和周围一起拍进来。下一步再选是否上传。")],
     ["resume"],"这是可点击示意。点左边耳机或右边杯子。预览只模拟这两个目标，真机会按点击位置截图。","point")
for key,name,place in [("buds","黑色耳机盒","木桌上，黄色杯子左侧"),("cup","黄色杯子","木桌上，黑色耳机盒右侧")]:
    page(key,"绿框选对了吗？",[("取消",519,3,110,50),("重拍",14,406,113,60),("只在本机填",146,406,188,60),("上传这张帮我认",352,406,269,60)],
         [(20,347,"上传局部、整张照片和口述提示给 ModelBest。")],["resume","point",None,key+"Review"],"预览不会上传。识别建议取自合成图片的实际模型测试。",key)
    page(key+"Review","这件东西，放在这里？",[("取消",519,3,110,50),("改物品",485,262,134,51),("改位置",485,326,134,51),("重拍",20,410,118,56),("确认记住",400,410,218,56)],
         [(18,222,"这是识别建议，请核对后再保存"),(18,277,"物品  "+name),(18,337,"位置  "+place)],
         ["resume",None,None,"point",key+"Saved"],"确认前可以重拍。真机还可以修改名称和位置。",key)
    page(key+"Saved","已记住 · 示例照片 #3",[("回到取景",214,406,212,60)],
         [(18,265,name),(18,295,place),(18,361,"下次点「找东西」或问「刚才拍照记的那件放哪了？」")],
         ["resume"],"回到首页点「找东西 → 最近拍照记的物品」，验证刚才选的是哪一件。刷新预览会清除模拟选择。",key)
    page(key+"Recall","找 最近拍照记的物品",[("返回",526,6,100,52),("看原照片",22,385,170,62)],
         [(22,80,"示例 · 本人确认 · 照片 #3"),(22,134,name+" · "+place),(22,323,"这是当时的记录，东西可能已经移动。")],
         ["back",key+"Original"],"原图会标出你当时点选的物品。", "")
    page(key+"Original","示例照片 #3",[("返回",526,6,100,52),("隐藏绿框",12,118,132,54)],
         [(22,375,name+" · "+place)],["back","toggleMark"],"点「隐藏绿框」看原图，再点「看选点」核对当时的位置。",key)
page("confirmDesk","已登记开启请求",[("结束并开启",105,350,176,54),("取消并退出",336,350,176,54)],
     [(35,165,"对话期间观察暂停。确认后结束对话，返回取景。")],["desk","resume"],
     "默认要点屏确认。想试免确认流程，可先点下方「语音免确认」。")
page("countdown","语音免确认 · 模拟倒计时",[("取消并退出",242,350,156,54)],
     [],["resume"],"本次已允许免确认。真机要等语音服务正常结束并成功加载观察模型才会开始。")
page("stopped","已暂停 · 结束后不恢复",[("结束对话",242,350,156,54)],
     [(35,160,"停止观察的请求已收到，可以继续对话。")],["home"],
     "停止观察无需再确认。结束对话后回取景。")
with tempfile.TemporaryDirectory() as tmp:
    db = memory_store.connect(Path(tmp)/"preview.db")
    with db:
        db.executemany("INSERT INTO placements VALUES(?,?,?,?,?)",[
            (1,"车钥匙","外套右口袋","2026-12-04T09:30:00","spoken"),
            (2,"家门钥匙","玄关木盘","2026-12-04T09:29:00","spoken")])
    memory_store.save_capture(db,"2026-12-04T09:21:52",b"example","黑色耳机在黄色杯子旁")
    memory_store.save_capture(db,"2026-12-04T09:21:10",b"example","黑色耳机在蓝色笔记本上")
    ui.find(db)
    targets={"返回":"back","语音问松果":"voice","车钥匙":"car","家门钥匙":"house","钥匙":"choose","耳机":"ear","雨伞":"missing"}
    taken("find",ui.screen.call_args,[targets.get(b[0]) for b in ui.screen.call_args.args[1]],"选钥匙试试同名澄清。选耳机可翻回上一次，选雨伞可看没有线索时怎么办。")
    for key,name,links in [("car","车钥匙",["back"]),("house","家门钥匙",["back"]),("choose","钥匙",["back","car","house"]),("missing","雨伞",["back","photos"])]:
        ui.clues(db,name)
        taken(key,ui.screen.call_args,links,"只展示有来源的记录。点返回会回到上一层。")
    ui.screen = Mock(side_effect=[2,0,0])
    ui.clues(db,"耳机")
    taken("ear",ui.screen.call_args_list[0],["back","yellow","older"],"最新照片提到黄杯子。如果那里没有，点「再往前找」。")
    taken("older",ui.screen.call_args_list[1],["back","blue"],"这是更早的线索。点「看原照片」核对画面。")
    ui.screen = Mock(return_value=0)
    ui.browse(db)
    taken("photos",ui.screen.call_args,["back",None,"blue","yellow",None],"看照片按保存顺序排列。口述位置请从「找东西」进入。")
    frame = Mock()
    frame.width.return_value, frame.height.return_value = 640,480
    ui.screen = Mock(side_effect=[4,0,0])
    ui.learn(db,frame,"2026-12-04")
    taken("names",ui.screen.call_args_list[0],["home",None,None,None,"save",None,None,None],"点「耳机」试试用常用中文名。完整应用也支持输入和上传取名。","crop")
    taken("save",ui.screen.call_args_list[1],["back","home"],"确认后才保存。这个预览不会写入记忆。","confirm")
    db.close()
for key,caption in [("yellow","黑色耳机在黄色杯子旁"),("blue","黑色耳机在蓝色笔记本上")]:
    page(key,"照片详情 · 流程示意",[("返回",526,6,100,52)],[(28,383,caption)],["back"],"本页为合成示例。真机可查看时间、描述和可用的云端操作。",key)
assert all(target in pages for p in pages.values() for _,target in p.get("examples",[]))
assert all(target in (*pages,"resume","request") for p in pages.values() for _,target in p.get("speech",[]))
assert all(b[-1] in (None,"back","allow","request","resume","toggleMark",*pages) for p in pages.values() for b in p["buttons"])
template = (ROOT/"scripts/camera-preview.html").read_text()
(ROOT/"submission/相机界面预览.html").write_text(template.replace("/*SCREENS*/",json.dumps(pages,ensure_ascii=False)))
