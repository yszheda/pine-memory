# Pine Memory · 松果记忆

[English slides](submission/Pine-Memory-EN.pdf) · [PowerPoint](submission/Pine-Memory-EN.pptx) · [One-minute demo script](docs/DEMO_JUDGE_CARD_EN.md)

Point to an object and tell Pine to remember where you left it. Later, OpenClaw can follow the photo history back one record at a time. Each result shows when the item was seen and where the evidence came from.

**Try it in English on a Mac.** Run `python3 integrations/openclaw/showcase.py`, select **EN**, then choose **Compare two earbud locations**. This offline demo uses sample records and illustrations. For official OpenClaw, open [the launcher](submission/现场演示.command) and choose **7** for samples or **8** for camera records. Both require a connected, configured camera. The language switch preserves the original wording of personal records.

**On the camera**, open **更多 → English**. When listening is ready, point and say **“Pine, remember this here.”** Wait for **“Saved.”** The first tone only acknowledges the request. For conversation, say **“Hello Pine”** or tap **Voice**. Try **“What can you see?”** and **“End conversation.”** To switch back, choose **More → 中文**.

**切换语言**　相机在「更多」里选 English，Mac 投屏右上角单独选 EN。相机会记住语言，投屏重启默认中文。切换投屏语言前先处理未确认的草稿。要向海外评委展示英文位置描述，建议用英文重新记一件现场物品。

For a fresh camera installation, run `sh scripts/install-wake.sh` on the board to install the Chinese runtime, then `sh scripts/install-wake.sh --english` for the English model. Only the selected recognizer runs. Allow about 13 seconds for a cold English start and wait for the blue listening indicator. If the spoken item name differs from yours, try **What did I just save?** on the projection.

**指一下，记住东西放在哪儿。忘了就问 OpenClaw。** 松果 CAM 把物品、位置和当时的照片存到本机。你可以问「上一次呢？」让 OpenClaw 用最新记录的编号继续往前查，再打开原图核对。

[一分钟看新版松果记忆](submission/Pine-Memory-60s.mp4) · [半分钟看 OpenClaw 实际操作](submission/Pine-Memory-OpenClaw.mp4) · [带旁白的项目介绍](submission/Pine-Memory.mp4) · [在线预览 PDF](submission/Pine-Memory.pdf) · [路演文稿](submission/Pine-Memory.pptx) · [现场脚本与验证记录](docs/HACKATHON.md)

一分钟短片使用合成场景、合成旁白和官方 OpenClaw 查询样例库的实际截图，压缩了等待时间。

先放好物品，食指靠近它，让位置和旁边的参照物一起入镜。开启唤醒后，在取景页直接说 **「松果，帮我记住这个放在这里」**。短音表示收到指令。保存成功后松果先说「记住了」，再复述位置。没有把握时，松果会追问或请你重新指一次。 [免触操作和验证范围](docs/VOICE_CAMERA.md) · [体验相机界面](submission/相机界面预览.html) · [触屏备选与评委演示](docs/POINT_MEMORY.md)

## 现场试一次

**想先玩一下？** 在 Mac 双击[松果投屏](submission/松果投屏.command)。点「钥匙在哪？」选车钥匙，再点「记个新位置」，随便编个藏身处。点「上一次在哪？」就能翻回旧位置。这个入口只用临时样例，无需网络、相机或密钥。

**给评委看 OpenClaw** 时打开[现场演示](submission/现场演示.command)，选 7。请评委问「耳机最近两次分别在哪？」右侧会显示实际工具调用、时间和照片编号。投屏时选 8 会查询真实记录，先确认适合公开展示。两种模式都需要能访问已配置 ModelBest 的相机。

下图是官方 OpenClaw 访问样例库的实际投屏。第一次查到照片 #42，第二次把 `photo:42` 传给 `before`，找到更早的 #41。两张场景图均为 AI 示意。

![官方 OpenClaw 用合成记录追查两次位置，图片是 AI 示意](submission/Pine-Memory-preview.png)

换 Wi-Fi 时在现场菜单选 5 更新地址。选 10 可在相机隔离库中演示 OpenClaw 补记，逐条确认后写入，退出后清理。网络不稳时选 11 播放一分钟样例剪辑，再选 6 离线互动。[评委问答](docs/HACKATHON.md#评委问答)列出了实测范围和限制。

### 终端入口

没有设备或网络时，在 Mac 双击[离线演练](submission/离线演练.command)，或运行 `python3 integrations/openclaw/offline.py`。可以临时改放物品并追问旧位置。这个入口仅演练 SQLite 查询，使用虚构数据，不调用 OpenClaw。

接好已经配置的松果 CAM，在 Mac 的项目目录运行 `./scripts/pine-openclaw.sh`。先问「耳机最近两次分别在哪里？」观察官方 OpenClaw 怎么用第一次返回的照片编号继续往前查。默认使用合成记录，调用真实 ModelBest 模型。视频重放了实际调用，场景图为 AI 示意。

确认同意发送匹配的真实文字后，运行 `./scripts/pine-openclaw.sh --live`。在相机上拍下同一件物品的两个位置，等描述保存后再提问。输入「看 42」可在 Mac 查看本次查到的照片，请换成实际编号。

| 入口 | 分工 |
| --- | --- |
| [官方 OpenClaw 原生工具](integrations/openclaw/README.md) | 在 Mac 管理多轮对话并决定何时查找。投屏和终端按查询记录显示时间、来源和位置线索 |
| [松果 CAM 语音与 PicoClaw](docs/PICO_BRIDGE.md) | CPM Harness 运行 O5 对话，经同意后可让板端 PicoClaw 整理候选。语音自动调用仍需核对，现场以工具记录和原图为准 |
| [通用工作区技能](docs/OPENCLAW.md) | 已有 OpenClaw 工作区时，可单独加载只读找物脚本 |

## 相机应用

首页有「找东西、自动拍照、看照片、语音对话、更多」。桌面观察和随身拍归到「自动拍照」。「更多 → 教它认物」保存外观。右下角「记这里」带照片记位置。普通首页点画面仍会直接拍照并上传识别。[逐屏评审](docs/CAMERA_UX.md)

![应用图标](photo_voice_demo/icon.png)

运行在松果 CAM 上的拍照、语音记物和生活记录应用。中文桌面名为 **松果记忆**，英文为 **Pine Memory**。内部 ID 沿用 `photo_voice_demo`，方便保留原来的入口和本地数据。

![6.0 首页，板端渲染的合成场景](submission/Pine-Memory-home.jpg)

| 想做什么 | 从这里开始 |
| --- | --- |
| 上手、查按钮、看提示、找语音指令 | [使用手册](docs/MANUAL.md) |
| 查看已知问题、未实现功能、恢复开发时的验收条件 | [问题与待办](docs/STATUS.md) |
| 查代码入口、数据位置、配置、部署、测试与 Git 记录 | [项目维护说明](docs/PROJECT.md) |

**当前建议** 打开应用后点画面拍照，点顶部「语音对话」进入对话。也可在蓝色监听提示出现后说「你好松果」。真人唤醒、口述记物和两件物品查询已有成功记录，连续唤醒和追问待验收。随身拍和语音会话不能同时运行。

![板端使用合成测试图生成的回忆海报](examples/poster.jpg)

上图是使用合成素材验证排版的样例。照片、对话配置和个人记忆不随仓库发布。
