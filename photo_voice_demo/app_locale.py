"""Language for the current camera app, with Chinese as the default."""
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


PREFERENCE = Path("/root/.config/pineacam/lang")
ENGLISH_WAKE = "Hello Pine"
ENGLISH_POINT = "Pine, remember this here"

LABELS = {
    "松果记忆": "Pine Memory", "更多": "More", "返回": "Back", "取消": "Cancel",
    "找东西": "Find", "看照片": "Photos", "语音对话": "Voice", "记这里": "Remember here",
    "自动拍照": "Auto capture", "停止观察": "Stop watch", "取消认物": "Cancel sample",
    "开启唤醒": "Enable wake", "关闭唤醒": "Disable wake", "语音唤醒已关闭": "Voice wake off",
    "观察免确认": "Hands-free", "退出应用": "Exit app", "教它认物": "Learn an item",
    "语音免确认": "Hands-free", "关闭免确认": "Require tap", "本次允许": "Allow this time",
    "开启语音唤醒和指物记忆？": "Enable voice wake and pointing memory?",
    "取景和随身拍时本机监听。说「你好松果」聊天。": "Local listening in Preview and Wear Capture. Say Hello Pine.",
    "松果，帮我记住这个放在这里。": "Pine, remember this here.",
    "上传单张给 ModelBest，清楚就保存，否则追问。": "Sends one image to ModelBest. It asks if the scene is unclear.",
    "唤醒会停止随身拍。可在更多关闭唤醒。": "Waking stops Wear Capture. Turn wake off in More.",
    "等待蓝色提示后再说「你好松果」": "Wait for blue, then say Hello Pine.",
    "你好松果 · 指物会上传一张并记位置": "Hello Pine · Pointing sends one photo",
    "点语音对话说「记住钥匙在玄关」· 唤醒已关": "Wake off · Tap Voice to remember or find items",
    "正在恢复唤醒监听…": "Starting local listening…",
    "松果，帮我记住这个放在这里": ENGLISH_POINT,
    "点画面拍照，上传识别并朗读": "Tap to photograph, describe, and read aloud",
    "取样时暂停唤醒和桌面观察 · 取消可回到取景": "Wake and watch paused while sampling",
    "教它认物 · 保存外观和名字": "Learn an item: save its picture and name",
    "把一件物品放进框里，点画面拍样本，再起名": "Place one item in the box, tap, then name it",
    "给物品拍样本、起名，以后尝试认出它。": "Take and name a sample to recognize it later.",
    "要记位置，点语音说「记住钥匙在玄关」。": "Tap Voice to remember where you left an item.",
    "开启后，可在取景时说「你好松果」。": "Say Hello Pine from Preview when wake is on.",
    "说「开始桌面观察」后，免去点屏确认。": "Start desk watch by voice without a tap.",
    "仅本次打开应用有效。对话中可说停止观察。": "This session only. Say Stop desk watch to stop.",
    "停止拍摄和监听，返回系统桌面。": "Stop capture and listening. Return to launcher.",
    "什么时候自动拍照？": "When should Pine take photos?", "开始桌面观察": "Start desk watch",
    "开始随身拍": "Start Wear Capture", "桌面观察中 · 请固定相机，移开手，等待几秒": "Hold camera still and move your hand away",
    "相机固定放好，先记住桌面原样。": "Set the camera down for an initial desk view.",
    "杯子等物品变化、手移开后存图。": "Saves changes when hands leave the scene.",
    "仅识别部分种类，不能保证认出小物件。": "Small items or some categories may be missed.",
    "手动开启，走动时自动挑选清晰画面。": "Start manually. Clear frames are chosen as you move.",
    "挂胸前或手持都可以，需手动停止。": "Wear or hold the camera. Stop manually.",
    "两种模式都在本机存照片。请先告知身边的人。": "Both modes save locally. Tell people nearby first.",
    "随身照片默认没有文字，需在「看照片」中补识别。": "Wear photos have no captions until you describe them in Photos.",
    "桌面观察已关闭": "Desk watch stopped", "桌面观察已开启 · 固定相机，移开手": "Desk watch started. Hold still and move your hand away.",
    "无法开启桌面观察 · 请检查本机模型": "Desk watch unavailable. Check the local model.",
    "允许用语音直接开启桌面观察？": "Allow voice to start desk watch without a tap?",
    "语音开启观察时，需要点屏确认": "Desk watch voice requests now need a tap",
    "进入语音对话，说「开始桌面观察」。": "In Voice, say Start desk watch.",
    "倒计时内可取消。随后结束对话，回到取景自动观察。": "Cancel during the countdown. Watch starts back in Preview.",
    "物品变化时会在本机存图。请先告知周围的人。": "Changes are saved locally. Tell nearby people first.",
    "设备可能听错，也可能响应旁人。退出应用后授权失效。": "Other voices can trigger it. Exiting ends permission.",
    "随时点「停止观察」，或在语音对话里说「停止观察」。": "Tap Stop watch or say Stop desk watch in Voice.",
    "本次允许语音直接开启桌面观察": "Hands-free desk watch allowed for this session",
    "正在启动取景…": "Starting preview…", "操作未完成，请重试": "Could not complete. Try again.",
    "已听到，正在看你指的地方…": "Heard you. Looking where you pointed…",
    "正在看你指的物品和位置…": "Looking at the item and its location…",
    "单张画面发给 ModelBest · 轻触取消": "One image goes to ModelBest. Tap to cancel.",
    "没有可用画面，请再指一次": "No current frame. Point again.",
    "上一张还在处理，请稍后再试。": "The previous photo is still processing. Try again shortly.",
    "已取消，这次没有保存。": "Cancelled. Nothing was saved.",
    "识别超时，这次没有保存。": "Recognition timed out. Nothing was saved.",
    "这次识别没完成，没有保存，请稍后再试。": "Couldn't identify it. Nothing saved. Please try again.",
    "没看清，还没保存。请靠近一点，再说「松果，帮我记住这个放在这里」。": "Couldn't see clearly. Nothing saved. Move closer and try again.",
    "正在合成语音…": "Preparing audio…", "播报中 · 轻触停止": "Speaking · Tap to stop",
    "位置播报 · 轻触停止": "Reading location · Tap to stop", "正在理解画面…": "Describing the photo…",
    "照片已保存": "Photo saved", "播报失败 · 描述已保存": "Audio failed. Description saved.",
    "已停止播报 · 照片和描述已保存": "Audio stopped. Photo and description saved.",
    "播报结束 · 已回到取景": "Audio finished. Back to preview.",
    "● 随身拍正在选照片": "● Wear Capture is selecting photos",
    "本地唤醒中 · 说你好松果可停止拍照并对话": "Say Hello Pine to stop capture and talk",
    "息屏后仍会拍照。息屏时轻触任意位置即停止。": "Capture continues with screen off. Tap to stop.",
    "在「看照片」里可逐张补识别。": "Open Photos to describe individual frames.",
    "息屏继续拍": "Screen off", "停止随身拍，返回取景": "Stop Wear Capture and return",
    "正在等待相机画面": "Waiting for camera", "桌面观察": "Desk watch", "说「取消」可撤回": "Say Cancel to stop",
    "点下方按钮确认": "Tap to confirm", "已停止观察": "Watch stopped", "还可继续说话": "You can keep talking",
    "指着物品说": "Point and say", "「拍照识别」": "Take a picture", "也可点去取景": "Or tap Open camera",
    "请听松果回答": "Listen for Pine", "没看清时再补充": "Add details if asked", "说取消可放弃": "Say Cancel to discard",
    "正在退出对话": "Ending conversation", "请等语音就绪": "Wait until ready", "试着问松果": "Ask Pine",
    "现在看到什么？": "What can you see?", "或指着物品说": "Or point and say", "记住这个放在这里": "Remember this here",
    "桌面观察已暂停": "Desk watch paused", "问画面或指物识别时发单张给 ModelBest · 说「关闭对话」可退出": "Visual requests send one photo to ModelBest. Say End conversation to leave.",
    "结束对话": "End conversation", "取消连接": "Cancel connect", "取消并退出": "Cancel and exit",
    "结束并开启": "Exit and start", "去取景": "Open camera", "已登记开启请求": "Start requested",
    "已暂停 · 结束后不恢复": "Paused until restarted", "已连接 · 请说话": "Connected · Speak now",
    "已登记取景请求": "Camera requested", "语音拍照记忆": "Photo memory", "正在结束语音": "Ending voice",
    "等待麦克风恢复…": "Waiting for microphone…", "正在识别当前画面": "Reading the picture",
    "已唤醒 · 正在准备语音": "Awake · Preparing voice", "绿灯亮后请说 · 轻触屏幕取消": "Speak when green. Tap to cancel.",
    "正在连接语音…": "Connecting…", "语音已结束": "Voice ended", "语音连接已断开": "Voice disconnected",
    "界面响应超时 · 语音已结束": "Interface timed out. Voice ended.", "未能连接语音": "Could not connect",
    "麦克风已停止 · 语音已结束": "Microphone stopped. Voice ended.", "语音连接超时": "Voice connection timed out",
    "语音服务未启动": "Voice did not start", "语音界面异常 · 语音已结束": "Voice ended after an interface error",
    "可回到取景后重新连接": "Return to Preview to reconnect", "未能进入取景 · 请重试": "Camera view unavailable. Try again.",
    "未能更新桌面观察状态": "Could not change desk watch", "按本轮原话执行指物记忆、查看当前画面或结束对话。": "Use only the current utterance for photo memory, a camera look, or ending voice.",
    "倒计时结束后将退出对话": "Voice exits when the countdown ends", "点「结束并开启」后回到取景": "Tap Exit and start to return to Preview",
    "改变主意请点「取消并退出」。取景页会显示实际状态。": "Tap Cancel and exit to discard the request.",
    "指着物品并说「拍照识别」": "Point at the item and say Take a picture.",
    "也可点「去取景」，对准物品和周围参照物。": "Or tap Open camera and frame the item and nearby landmarks.",
    "点「去取景」，对准物品和周围参照物": "Tap Open camera and frame the item and its surroundings.",
    "拍照后可以检查物品和位置，再选择保存。": "Check the item and location before choosing Save.",
    "请听语音提示": "Listen for the next step", "可说「取消记忆」或「结束对话」。": "Say Cancel memory or End conversation.",
    "即将返回取景": "Returning to Preview", "停止请求已收到，无需再次确认": "Stop requested. No confirmation needed.",
    "还可以继续说话。说「结束对话」返回取景。": "Keep talking, or say End conversation.",
    "还可以继续说话。点「结束对话」返回取景。": "Keep talking, or tap End conversation.",
    "试着说「钥匙在玄关，帮我记住」": "Try: Remember my keys are by the front door.",
    "桌面观察已暂停。说「停止观察」可阻止返回后继续。": "Desk watch is paused. Say Stop desk watch to keep it stopped.",
    "也可说「开始桌面观察」。对话期间相机暂停。": "You can say Start desk watch. It waits until voice exits.",
    "本次语音指令未获授权。": "This voice command is unauthorized.", "语音指令无效。": "Invalid voice command.",
    "本次取景请求已取消。": "Camera request cancelled.",
    "上一条口述记忆正在保存。": "The previous spoken note is still saving.",
    "上一条口述记忆正在保存，请稍后再开始指物记忆。": "The previous spoken note is still saving. Wait before starting a photo memory.",
    "当前语音会话无法处理这条拍照记忆指令。": "Photo memory is unavailable in this voice session.",
    "需要当前明确的指物记忆或拍照记忆指令。": "Say a clear photo memory command in this turn.",
    "需要用户在当前一轮明确说出这条指令。": "Please say that command explicitly now.",
    "仍在处理指物记忆。请用指物工具修改、确认或取消。": "A photo memory draft is still open. Correct, confirm, or cancel it first.",
    "请说出要改成的具体物品或位置。": "Say the new item name or specific location.",
    "请先说「帮我记住这个放在这里」。": "Say Remember this here to start.",
    "请先听完本次识别的物品和位置，再说「确认保存」。": "Listen to the result before saying Confirm save.",
    "上一条指令还在处理，请稍等。": "The previous command is still processing. Please wait.",
    "好的，正在退出对话。": "Ending the conversation.",
    "已登记开启请求。请点屏幕上的「结束并开启」确认。也可以说取消。": "Start requested. Tap Exit and start, or say Cancel.",
    "已登记开启观察，约四秒后结束对话并开启。可以说取消。": "Desk watch starts in about four seconds after voice ends. You can cancel.",
    "桌面观察已暂停，结束对话后不会恢复，无需确认。": "Desk watch is paused and will stay off after voice ends.",
    "已取消本次开启请求。": "Desk watch start cancelled.",
    "可输入字母、数字和空格": "Letters, digits, and spaces", "回到取景": "Back to preview",
    "确定": "OK", "清空": "Clear", "退格": "Delete", "空格": "Space", "上传取名": "Suggest name", "请输入": "Enter a name",
    "上传框内图片，获取中文名字建议？": "Send the crop for an English name suggestion?",
    "只发送中央裁剪图给云端模型。确认名字后才保存样本。": "Only the center crop is sent. Confirm the name to save.",
    "正在获取名称建议…": "Getting a name suggestion…", "确认名称后保存，可用退格或清空修改": "Confirm to save. Edit with Delete or Clear.",
    "自己输入或请云端取名": "Type or suggest a name", "给物品起名": "Name an item", "给框内物品命名": "Name the item in view",
    "看看框里拍清楚了吗？": "Is the item clear?", "选常用名字，或自己起名": "Choose or type a name",
    "保存后，手动拍照会尝试认出它。记位置请回首页点「记这里」。": "Manual capture can recognize saved samples. Tap Remember here to save a location.",
    "保存这个物品样本？": "Save this item sample?", "改名字": "Rename", "保存样本": "Save sample",
    "本机保存整张照片，中央区域用于认物。": "The full photo stays on camera. Its center is used for matching.",
    "已取消，未保存样本": "Cancelled. Sample not saved.", "最近拍照记的物品": "Recent photo item",
    "语音问松果": "Ask Pine", "输入名字": "Type a name", "上一页": "Previous", "下一页": "Next",
    "前一页": "Previous", "后一页": "Next", "你在找什么？": "What are you looking for?",
    "点名字查本机记录。想说中文或记新位置，点语音问松果。": "Tap a name to search locally. Tap Ask Pine to talk.",
    "语音需要联网，会发送音频。名字列表包含常用示例。": "Voice sends audio over the internet. The list includes examples.",
    "输入物品名": "Enter item name", "你指哪一件？请选择具体名字。": "Which one? Choose a specific item.",
    "另有只写泛称的记录，无法判断属于哪一件。": "A generic record exists. Its item is unclear.",
    "还有其他名字，返回后可输入更具体的名称。": "More names exist. Go back to type a specific name.",
    "没有位置描述": "No location description", "这是当时的记录，东西可能已经移动。": "Historical record. The item may have moved.",
    "看原照片": "Open photo", "再往前找": "Find earlier", "没有更早记录": "No earlier records", "没有更早的记录。": "No earlier records.",
    "没有匹配的文字。试试别名，或翻翻照片。": "No matching text. Try a different name or browse Photos.",
    "原记录已不可用，请重新查找。": "That record is unavailable. Search again.", "暂时无法查询，请返回重试。": "Search unavailable. Go back and retry.",
    "随身拍的照片可能还没有文字，可打开照片补识别。": "Wear photos may have no captions. Open one to describe it.",
    "去看照片": "Browse photos", "原照片已不可用": "Original photo unavailable", "原图已不可用": "Original unavailable",
    "全部": "All", "输入关键词": "Enter keyword", "筛选历史": "Filter history", "搜索物品": "Find an item", "搜索": "Search",
    "尚无描述 · 点开补识别": "No caption · Open to describe", "随身拍 · 点开补识别": "Wear capture · Open to describe",
    "没有匹配照片。口述位置请回首页点「找东西」。": "No matching photos. Use Find for spoken notes.",
    "还没有照片。返回后点取景画面拍第一张。": "No photos yet. Tap the preview to take one.",
    "历史照片": "Photo history", "回忆图": "Memory albums", "无法打开回忆图": "Album unavailable", "全屏": "Full screen",
    "查看原图": "Source photos", "原始照片": "Original photo", "这张回忆图没有原图记录": "No source photos recorded for this album",
    "回忆图的原始照片": "Album source photos", "这张原始照片已不可用": "This source photo is unavailable",
    "无法打开这张原始照片": "Could not open the original photo", "照片已保存，暂无描述": "Photo saved without a caption",
    "自动识别": "Automatic", "云端识别": "Describe photo", "云端朗读": "Read aloud", "看选点": "Show point", "隐藏绿框": "Hide marker",
    "所指位置": "Pointed location", "所指物品": "Pointed item", "绿框为估计指向": "Estimated pointing marker",
    "你确认的位置": "Owner-confirmed location", "你说的位置": "Spoken location",
    "看位置图": "Show location", "看物品图": "Show item", "无法打开位置图": "Could not open location photo",
    "发送描述文字给 VoxCPM2 朗读？": "Send the caption to VoxCPM2 to read aloud?", "朗读": "Read aloud",
    "朗读失败，请检查网络和扬声器": "Audio failed. Check the network and speaker.", "上传这张照片给 MiniCPM-V？": "Send this photo to MiniCPM-V?",
    "上传识别": "Send photo", "正在识别…": "Describing…", "请检查照片、网络、模型权限和存储空间": "Check the photo, connection, model access and storage.",
    "将按这条描述的原始语言朗读。": "Reads the caption in its original language.",
    "还没有回忆图。回到取景，点「语音对话」试着说": "No albums yet. From Preview, tap Voice and say",
    "「把今天的照片做成回忆图」。": "Make an album from today's photos.",
    "记这里 · 点画面里的那件物品": "Remember here · Tap the item",
    "把物品和周围一起拍进来。下一步再选是否上传。": "Frame the item and surroundings. Upload is optional.",
    "正在看你选的物品和周围的位置…": "Checking the selected item and its surroundings…",
    "轻触跳过等待，改为手填。图片可能已发送。": "Tap to enter manually. The photo may already have been sent.",
    "已跳过等待，请自行填写或重拍": "Enter details or retake the photo",
    "识别未完成，可手填或重拍": "Could not identify it. Enter details or retake.",
    "口述与识别用词不同，已优先填入口述，请核对": "The spoken details differ. Check the values filled from speech.",
    "没看清物品或位置，请补充或重拍": "Item or location unclear. Edit or retake.",
    "这是识别建议，请核对后再保存": "Check these suggested details before saving.",
    "用键盘修改": "Type to edit", "放在哪里？": "Where is it?", "这是什么？": "What is it?", "空": "Empty",
    "可输入字母和数字，也可选上面的中文": "Type a value or choose a label above.", "改物品": "Edit item", "改位置": "Edit location",
    "重拍": "Retake", "确认记住": "Confirm and save", "请点右侧填写": "Tap Edit to enter",
    "请填具体物品和位置，或重新拍照": "Enter a specific item and place, or retake the photo.",
    "这件东西，放在这里？": "Is this the right item and location?", "绿框选对了吗？": "Is the green box on the right item?",
    "请核对物品和位置，确认后连同原图保存在本机": "Check the details. Confirmation saves them with the photo.",
    "取景失败，未保存 · 请重新打开记这里": "Camera unavailable. Nothing saved. Reopen Remember here.",
    "只在本机填": "Enter locally", "上传这张帮我认": "Send for recognition",
    "上传局部、整张照片和口述提示给 ModelBest。": "Send the crop, full photo, and spoken hints to ModelBest.",
    "仅在本机填写，确认后保存原图": "Entered locally. Confirm to save the photo.",
    "没有保存成功 · 请检查空间或重拍": "Could not save. Check storage or retake.",
    "下次点「找东西」或问「刚才拍照记的那件放哪了？」": "Tap Find or ask Where is the last item I photographed?", "已取消，没有保存这次记录": "Cancelled. Nothing was saved.",
    "耳机": "Earbuds", "钥匙": "Keys", "工牌": "Badge", "手机": "Phone", "眼镜": "Glasses", "钱包": "Wallet",
    "雨伞": "Umbrella", "水杯": "Cup", "背包": "Backpack", "桌面左侧": "Desk left", "桌面右侧": "Desk right",
    "玄关": "By the door", "背包里": "In the backpack", "外套口袋": "In coat pocket", "抽屉里": "Inside drawer",
    "沙发旁": "Beside the sofa", "书架上": "On the shelf", "床头柜上": "On nightstand",
}

FORMATS = (
    (r"正在连接语音 · (\d+) 秒", r"Connecting · \1 s"),
    (r"(\d+) 秒后开启桌面观察", r"Start desk watch in \1 s"),
    (r"桌面观察已关闭 · 本次存了 (\d+) 张", r"Desk watch stopped · \1 photos"),
    (r"观察已存 (\d+) 张 · 等待变化，手动拍会上传", r"\1 saved · A manual photo is sent for recognition"),
    (r"本次已保存 (\d+) 张 · 照片留在本机", r"\1 saved on this camera"),
    (r"随身拍已停止 · 本次 (\d+) 张", r"Wear Capture stopped · \1 photos"),
    (r"已存照片 #(\d+) · 点「找东西」可以再看", r"Saved photo #\1 · Find to see it again"),
    (r"已记住 · 照片 #(\d+)", r"Saved · Photo #\1"),
    (r"照片 #(\d+)(.*)", r"Photo #\1\2"),
    (r"自动识别 · 照片 #(\d+)", r"Automatic · Photo #\1"),
    (r"本人确认 · 照片 #(\d+)", r"Owner confirmed · Photo #\1"),
    (r"已记住「(.+)」的样子 · 照片 #(\d+)", r"Sample saved: \1 · Photo #\2"),
    (r"历史照片 · (.+)", r"Photo history · \1"),
    (r"回忆图 · 第 (\d+) 页", r"Memory albums · Page \1"),
    (r"当前填写　(.*)", r"Current: \1"),
    (r"物品  (.*)", r"Item: \1"),
    (r"位置  (.*)", r"Location: \1"),
    (r"已存照片 #(\d+) · (.*)", r"Saved photo #\1 · \2"),
)


def read(path=None):
    try:
        return "en" if (path or PREFERENCE).read_text(encoding="ascii").strip() == "en" else "zh"
    except (OSError, UnicodeError):
        return "zh"


def save(language, path=None):
    if language not in ("zh", "en"):
        raise ValueError("Unsupported language")
    path = path or PREFERENCE
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="ascii", dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(language + "\n")
            output.flush()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def english(demo):
    return getattr(demo, "language", "zh") == "en"


def select(demo, chinese, english_text):
    return english_text if english(demo) else chinese


def translate(language, text):
    if language != "en" or not isinstance(text, str):
        return text
    if text in LABELS:
        return LABELS[text]
    for pattern, replacement in FORMATS:
        match = re.fullmatch(pattern, text)
        if match:
            return match.expand(replacement).replace("请点右侧填写", "Tap Edit to enter")
    return text
