# 松果记忆路演技术验收

## 板端口述追加

通过现有 SSH 在板端创建隔离库，用应用的 SQLite 初始化逻辑生成表结构。探针追加一条合成口述记录，丢弃第一次回执，重试相同确认号。独立 Python 进程查回一条位置和一条确认回执，照片表为空。相同确认号携带不同位置会被拒绝。

探针见 [tests/probe_note_ssh.py](../tests/probe_note_ssh.py)。在板端隔离目录按以下顺序运行，需复制探针、应用 Python 文件、OpenClaw 的 `run.py` 与 `notes.py`，以及 pine-memory 技能文件。

```sh
scratch=$(mktemp -d /maixapp/tmp/pine-note-isolated.XXXXXX)
python3 tests/probe_note_ssh.py init "$scratch"
python3 tests/probe_note_ssh.py write "$scratch" >/dev/null
python3 tests/probe_note_ssh.py write "$scratch"
python3 tests/probe_note_ssh.py read "$scratch"
```

菜单 7 的确认只写 Mac 临时演练库。常规菜单 8 继续只读。启用真实设备的独立受控入口须经复核及现场同意，夜间验收只写隔离库。

## 远程现看可行性

隔离探针用两张合成图模拟请求前后读帧。请求前已开始读取的旧图未提交，授权后选中的新图交给实际视觉模型。板上选帧和提交用时 0.019 秒，云端描述返回用时 1.241 秒。三秒限制针对收到请求至送入识别前的取帧路径，云端等待另计。

在板端隔离目录运行 `python3 tests/probe_remote_view_gate.py --send-synthetic`，同时复制应用 Python 文件及 `examples/pointing` 两张合成图。Mac 的 `test_remote_view_gate.py` 还覆盖一次授权只传一帧、过期、忙或息屏时作废、撤销和跨轮晚到。探针没有打开摄像头，也没有写记忆。

路演版先保留设备本地语音「你现在看到了什么」。Mac 远程现看未接入正在运行的相机前台，无法验证物理摄像头共存、屏幕授权和断开释放，因此菜单 8 不提供这个动作。

## 现场入口

打开 [现场演示](../submission/现场演示.command)，用菜单 5 填设备设置页显示的 Wi-Fi 地址。相机使用 6.2.2（`937f8ef`），等蓝色提示亮起再说完整口令「松果，帮我记住这个放在这里」。

|入口|数据范围与操作|
|---|---|
|菜单 8 · 真实只读|征得参与者同意后查本轮物品。单件物品沿游标查回两条记录后应自动并排。核对第二次调用的 `before` 与第一条游标相同。若只有起始记录，可点「对比上一次」追查。保持自动显图关闭，逐张确认要展示的原图。|
|菜单 7 · 模型样例|官方 OpenClaw 查询合成记录。样例耳机可查 #42，再查 #41。可演练出门清单和显式确认的 Mac 补记。|
|菜单 6 · 离线样例|使用 Mac 临时样例库。可追问、比较和编辑演练清单。无需相机或联网。|
|菜单 9 · 旧回放|32.52 秒官方 OpenClaw 样例操作，等待已缩短。|
|菜单 10 · 板端补记演练|沿用菜单 5 的设备地址。OpenClaw 提议后由人确认，只写板端合成隔离库。|
|菜单 11 · 一分钟离线剪辑|60 秒预制合成样例，无需联网。|

Wi-Fi 真机默认只读与完全离线可分别从仓库根目录启动。

```sh
PINEACAM_HOST=192.168.8.169 ./scripts/pine-openclaw.sh --screen --live
python3 integrations/openclaw/showcase.py
```

## 受控设备补记

优先使用菜单 10 的板端隔离演练。官方 OpenClaw 准备草稿，人工确认后经 SSH 写到板端合成库。用回执按钮发起独立读回，再问 OpenClaw 同一物品，核对它仍从同一隔离库查询。隔离目标无法访问时显示失败。结束时在终端按一次 Ctrl+C，等待清理隔离目录并返回菜单。

```sh
PINEACAM_HOST=192.168.8.169 ./scripts/pine-openclaw.sh --screen --device-note-rehearsal
```

经产品复核和现场同意后，才可用独立参数 `--device-note-append` 与 `--screen --live` 同时启动真实设备追加。该入口仍需打开页面许可并逐条确认，写入类型仅为口述。设备按板端时钟记录时间，已有未来时间时拒绝追加。回执和记录同事务提交。连接不明时先点「先查这次写入」，必要时使用同一确认号重试。夜间只验过隔离库。常规菜单 8 保留只读。

## 离线备用和验收

- 菜单 11 播放 [Pine-Memory-60s.mp4](../submission/Pine-Memory-60s.mp4) 的 60 秒预制合成剪辑，旧短片仍在菜单 9。两份视频都独立检查开头、中间和结尾可解码。
- 真机端以听到「记住了」后实际查回作为保存证据。词匹配失败、位置模糊、网络超时或只能查到一次时，保留现有结果或切到注明数据来源的演练。勿把模型依据的历史位置当作眼下位置。
- 真人胸前佩戴、展厅拾音和扬声器实际首声须现场确认。板端已验的测试使用合成音频、示例画面和隔离数据库。Func 键沿用系统退出行为。
- 上台前在新投屏页核对「本次单图自动显示」关闭。结束时收起照片并关闭投屏。从 6.2.2 回退应用可用板端 `/root/memory-backup-EXAMPLE`，新产生的记忆库应保留。

回归命令从仓库根目录执行。本地浏览器用例需要 Chrome 和 Playwright。开发机若有多个 Python，应用回归使用兼容的 3.12 或 3.13。

```sh
python3 -m unittest discover -s integrations/openclaw
python3 -m unittest discover -s tests
node integrations/openclaw/check_screen.cjs
```
