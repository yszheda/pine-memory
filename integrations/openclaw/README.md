# 用官方 OpenClaw 找东西

## Try the English demo

Open [现场演示](../../submission/现场演示.command) on the Mac and choose **6** for an offline sample, **7** for official OpenClaw with sample records, or **8** for read-only camera history. Modes 7 and 8 need the configured camera and network. Select **EN** in the browser header.

1. Try **Compare two earbud locations**. Check how the second lookup uses the first photo's cursor. In the sample, photo #42 shows the yellow mug and #41 shows the blue notebook.
2. Try **Find my earbuds, badge and umbrella**. The sample includes a photo, a spoken note and an item with no record.
3. In camera mode, ask “What did I just save?” or use names such as “house keys”, “power bank” or “mug”. Open only photos you have permission to share.

English search can match common Chinese item names. Original camera text and user-added notes stay in the recorded language. A result labeled **From pine_recall** summarizes the tool records when the model wording cannot be verified. Records describe the past.

Switching language affects all tabs of this local session. It clears the current result, starts fresh conversation context and disables note entry. Finish any pending confirmation first. Saved notes remain in their original library. A new projection starts in Chinese.

## 浏览器投屏

投屏页顶部可切换「中文 / EN」。同一会话的各标签页共用语言。切换后清除本轮结果、未确认草稿和临时授权，保留已写入的记忆。菜单 6、7 的预置样例可切换英文，真实相机记录和用户补记保留原文。投屏语言与相机设置独立。

在 Mac 双击[现场演示](../../submission/现场演示.command)。使用 Wi-Fi 时先选 5 填相机当前地址。投屏只在这台 Mac 打开。结束时关闭页面，在终端按 Ctrl+C。若正在调用模型，等当前查询结束。

| 菜单 | 能做什么 | 数据去向 |
| --- | --- | --- |
| 6 离线 | 增加临时位置、追查、更换候选、重置 | 本机 SQLite，退出清除新增记录。只解析物品名和少量常见问法 |
| 7 模型 | 看 OpenClaw 最终建议、逐次工具进度和证据卡 | 合成记录，问题和匹配文字经板端发送给 ModelBest |
| 8 真实 | 同上，可点「查看这张」打开本轮引用的相机原图 | 问题和匹配文字交给 ModelBest。原图默认隐藏，按需取回 Mac |
| 10 板端补记演练 | 官方 OpenClaw 提议并在确认后追加 | 只写本次板端合成隔离库 |
| 11 一分钟离线剪辑 | 播放预制合成样例 | 本机视频，无需联网 |

也可在仓库运行 `python3 integrations/openclaw/showcase.py` 离线演练，或运行 `./scripts/pine-openclaw.sh --screen` 用模型查样例。Wi-Fi 时可在命令前设置 `PINEACAM_HOST=相机当前地址`。同意展示和处理真实文字时才加 `--live`。密钥留在板端。合成照片统一标示为 AI 示意。

等待时可以看到已收到问题、实际工具参数及其返回条数和用时。工具返回后，页面分开显示 OpenClaw 的最终建议和可核对的记录。无记录或名称歧义时，可显示来自查询工具的澄清。断线、超时或引用了本轮未查到的照片时，页面保留已有证据。若只查了一条，可点「上一次在哪？」继续。数据源不会自动切换。

菜单 8 的照片占位显示编号、时间和来源。「本次单图自动显示」仅对当前打开的投屏页生效，查询完成后取回选中的单张原图。对比中的原图需逐张打开。关闭开关或开始新一轮时会清掉旧图，刷新恢复默认关闭。

## 查刚才点选的物品

在新开的投屏点「刚才拍照记的那件在哪？」。模式 7 的样例先找到本人确认的黑色耳机和照片 #42，再追问可查到 #41。模式 8 读取相机上最近一次拍照记位置的记录。核对时间和来源，「自动识别」表示没有经过本人完整核对。普通快照和口述不会覆盖这条入口。[演示和实测边界](../../docs/POINT_MEMORY.md)

菜单 7 或 8 在一轮内查到同一物品的两条记录，且第二次查询沿用第一条记录的游标时，自动在首屏并排展示。菜单 6 可点「比较耳机的两次位置」在离线样例中体验。只查到一条时仍可点「对比上一次」，使用所选记录的游标继续查。收起对比后可从本轮记录重新打开。相机原图需逐张点开，有坐标的照片可隐藏或显示估计指向。收起对比、换题或关闭单图自动显示时清除已打开的原图。

点「出门清单」可选黑客松路演、上班出门或自定义。编辑只改变本页清单，最多查六件不同物品。每一行只显示本轮实际查询得到的照片线索、口述、歧义或无记录。尚未查询的物品会单独标出。

菜单 7 可明确开启「补记演练」。填写物品和新位置后，OpenClaw 提议一条草稿。点「确认补记」才追加到临时样例库。也可以关联本轮已查到的同一物品记录作为更正，旧时间和照片继续保留。关闭演练、换题或草稿过期后，旧确认失效。现场菜单 8 的常规入口保持只读。

设备补记采用独立的受控启动入口。板端隔离演练使用 `./scripts/pine-openclaw.sh --screen --device-note-rehearsal`，查写绑定同一个临时合成库，失联会提示失败。真实设备追加还需明确使用 `--screen --live --device-note-append`、页面开启及逐条确认。真实追加只接收口述位置，写入回执可用同一确认号独立查回。此入口须经复核与现场同意后才纳入演示。

## 终端演示

在 Mac 上打开终端，进入仓库，通过 USB 或 Wi-Fi 连接松果 CAM。运行下面的脚本。首次启动用 npm 把 Node 24.23.0 和官方 OpenClaw 2026.12.2 安装到个人缓存，不切换全局版本。需要 Python 3、npm、已验证的板端 SSH 连接、板上 Pine Memory 和可用的 ModelBest 配置。

```sh
./scripts/pine-openclaw.sh
```

默认使用临时的合成文字记录，仍会调用真实模型、消耗额度。问「我要出门，耳机、工牌、雨伞分别去哪找？」再问「耳机上一次呢？」。应看到 OpenClaw 调用 pine_recall，第二次请求带上第一次引用的游标。样例照片编号只存在于演练数据库。直接回车退出。

在私人环境下，确认同意把匹配的真实文字交给 ModelBest 后，改用下面的命令。投屏会显示查询结果，提前清理画面中的私人信息。

```sh
./scripts/pine-openclaw.sh --live
```

看到照片编号后，可在同一会话单独输入「看 42」或「看 #42」。这条本地命令只接受本次查到的照片编号。Mac 通过 SSH 取回这一张原图，在快速查看中打开，关闭后清理临时副本。此操作不调用模型。系统可能缓存预览，投屏前注意周围人的隐私。也可直接在相机历史按编号核对。

**推荐现场提问**　「帮我查耳机最近两次出现在哪里，按时间说说变化。」观察助手是否主动调用两次工具。默认演练中，第一次应找到 #42，第二次应使用 photo:42 找到 #41。真实模式按实际记录回答。

可在命令前设置 PINEACAM_HOST 为板端 Wi-Fi IPv4。默认通过 USB 连接本项目原设备，沿用已核对的 SSH 主机身份。更换设备时按[技能说明](../../docs/OPENCLAW.md)配置主机身份。

## 演示时怎么解释

1. 官方 OpenClaw 在 Mac 上管理会话和调用原生工具。普通查询只提供 pine_recall。明确发起菜单 7 的补记演练时，当前轮才会额外提供 pine_note_memory，且工具只能提议待确认草稿。专用会话独立于通用工作区的 Markdown 技能。
2. 插件通过临时的本机回环接口执行查询。真实模式通过已有 SSH 连接只读查询板端 SQLite，返回时间、来源和有限文字，不读取 JPEG。按文字匹配，可能漏掉同义词，也可能命中否定句。
3. 模型请求也经 SSH 交给板上的 map_client，再由它调用 ModelBest MiniCPM5。MAP 密钥留在板端。专用助手只发送找物任务说明、工具定义和本次对话，不需要把通用工作区说明送给模型。模型仍可能误读证据，应在相机历史里核对编号。
4. 会话退出时清理临时目录。终端滚屏、系统或服务商日志可能留存。SSH 使用已有板端管理账号，应用的查询逻辑只读。不要将此演示入口开放给访客远程使用。

复测中模型曾把两条照片混称为口述和照片，也曾只查一条就结束。因此终端只显示本轮工具实际返回的线索和引用，模型负责选择查询及追问。没有查询时明确提示。若只看到一次调用和「还有更早的记录」，可单独问「耳机上一次呢」。此限制只适用于本演示入口，板端 O5 口播仍须核对。

设备或模型不可用时打开相机历史。可在无网络时单独运行 `python3 integrations/openclaw/test_run.py` 测试查询逻辑。


## 投屏回归

从仓库根目录运行 `python3 -m unittest discover -s integrations/openclaw`。已安装 Chrome 和 Playwright 的 Mac 可运行 `node integrations/openclaw/check_screen.cjs`，检查离线交互、两次调用进度、超时重试和切轮显图。两组测试都无需相机。现场菜单 9 可播放带字幕的实际操作回放。
