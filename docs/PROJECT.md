# 项目维护说明

## 代码与版本

仓库根目录保留三个工作区。应用目录名和入口文件与板端一致，避免破坏启动器路径、模块导入和存量数据。5.2.0 的整理快照保留原始代码，5.3.0 起继续开发。

| 位置 | 内容 |
| --- | --- |
| photo_voice_demo/main.py、history_ui.py | 取景、触摸、模式切换、单次播报和历史界面 |
| voice_preview.py、finger_memory.py | 对话实时取景、按需发送单帧、指物草稿和语音确认。[验证方法](VOICE_CAMERA.md) |
| view_ui.py、view_memory.py | 点选、裁剪识别、核对、保存原图与位置。[验收记录](POINT_MEMORY.md) |
| observation.py、wear.py | 桌面变化、物品样本匹配、佩戴筛选与时间分段 |
| memory_store.py | SQLite 建表、兼容旧表、照片写入和搜索 |
| map_client.py | ModelBest 视觉和语音合成客户端 |
| wake.py、stream_wake.py、pine.txt | 唤醒进程、就绪心跳、流式采音、关键词，保留 Maix-Speech 路径 |
| voice_session.py | O5 双工音频、状态显示、独立服务及心跳退出 |
| configure_voice.py、voice_memory.py、pineacam-memory.service | 注册七个 O5 工具、回环 HTTP 服务和启动配置 |
| memory_dialog.py、poster.py、recall_image.py、gallery.py | 时间范围、后台任务、中文海报、本地拼图、可选插画、成品浏览及来源追溯 |
| app.yaml、icon.svg、icon.png、pin_entry.py | 应用清单、矢量图标、128 像素启动图标、入口排序 |
| scripts/ | Wi-Fi 更新与独立关键词模型安装 |
| tests/ | 回归用例、板端冒烟检查、真实模型海报验证 |
| examples/poster.jpg | 合成素材样例，可随仓库分发 |

本地 Git 主分支为 `main`。首次提交 `f3a78ae` 保存暂停时的源代码和整理前的说明；紧随其后的 f93d123 只整理文档。标签 `snapshot-2026-12-04` 用于定位整理后的快照。版本字段 5.2.0 覆盖了多次迭代，定位问题请同时记录提交号。没有重建更早版本的提交历史，也没有推送远端。

常用只读命令如下。

```sh
git status --short
git log --oneline --decorate
git show f3a78ae:README.md
git diff snapshot-2026-12-04 -- photo_voice_demo
```

本地旧资源 `photo_voice_demo/speech.zip` 是 PCM 音频包，当前部署脚本不使用，保留在磁盘并排除出 Git。缓存、数据库、录音、私密配置和模型权重也不纳入仓库。Git 快照只包含工程文件，无法单独恢复个人记忆或整机运行环境。

## 板端依赖与数据

已使用的环境为 MaixCAM2 系列板、MaixPy、Python 3、systemd、官方 O5 Harness、ALSA、FFmpeg、Pillow、NumPy、中文字体和预装视觉模型。新监听路径另依赖 Sherpa-ONNX 和中文模型。固件升级后需核对路径、设备名和实际音频布局。

| 板端路径 | 用途 |
| --- | --- |
| /maixapp/apps/photo_voice_demo/ | 应用程序 |
| /maixapp/apps/app.info | 启动器生成的应用索引，重新生成可能改变排序 |
| /root/.local/share/photo_voice_demo/captures.sqlite3 | 个人记忆数据库 |
| /root/.local/share/photo_voice_demo/recollections/ | 成品 JPEG 与同名 JSON 来源记录 |
| /root/.local/share/photo_voice_demo/kws/ | 独立唤醒模型和运行库 |
| /root/.config/pineacam/wake_enabled | 唤醒偏好标记 |
| /root/.config/pineacam/map_api_key | ModelBest 配置，支持拍照、播报和海报 |
| /root/.config/pineacam/image_api_key | 可选 OpenAI 插画配置，与 MAP 分开 |
| /root/.config/pineacam/memory_tool_token | 本地工具鉴权材料 |
| /root/o5_config.json | 实时会话和工具配置，含私密信息 |
| /maixapp/tmp/last_run.log | 应用运行日志，可能包含个人信息 |
| /run/pineacam-o5-*/ | 5.3 的会话配置和日志，由 systemd 管理，服务退出后清理 |
| /tmp/pineacam-o5-*/ | 5.3 的界面心跳。旧版本可能残留临时配置和日志 |

数据库中，`captures` 保存带时区的时间、JPEG、来源、描述、标签、状态和错误。`saved` 为已保存，`described` 为已描述，`played` 为播放程序完成，`vision_failed` 与 `speech_failed` 分别为识别和播报失败，`stopped` 表示主动停止播放。`object_samples` 关联学习名称与照片，`placements` 追加保存物品位置，`wear_events` 和 `wear_event_frames` 组织佩戴片段。`album_status` 保存最近一次制作请求及结果。

备份时应分别保存 SQLite 一致性副本和成品目录。应用更新脚本备份程序及已有 O5 配置，**不备份个人数据库和相册**。配置、备份、会话日志和个人数据应限制访问，勿提交或公开。

## 部署与测试参考

先退出 Pine Memory 和 O5。脚本复用原板的 SSH 主机密钥记录，地址可变。

- 更新脚本沿用原文件名。默认走 USB-C，执行 `sh scripts/deploy-wifi.sh usb`。Wi-Fi 可传当前地址，例如 `sh scripts/deploy-wifi.sh 192.168.8.169`。脚本更新程序、配置、服务和启动器索引。重新打开应用才能加载新代码。
- Type-C 有线连接曾使用板端 10.214.19.1、本机 10.214.19.100。旧传输示例见首次提交说明。网络地址随设备环境变化，使用前核对。
- `scripts/install-wake.sh` 在板端运行，联网下载模型和独立 Python 库。缺少该库时程序尝试使用旧 Maix-Speech。后者在本板存在采样兼容风险。
- `python3 -m unittest discover -s tests` 运行单元测试。需要匹配当前架构的 Pillow、NumPy；部分渲染用例需要中文字体。此前 Mac 出现过 Pillow 架构不匹配。
- `tests/smoke_board.py` 依赖板端 SDK 和已部署目录，用临时数据库、合成图和本地服务检查工具与拼图。
- `tests/live_poster.py` 使用合成图发起真实 MAP 调用，可能消耗额度，并在板上写入示例图。不要将其当作离线单测。

`tests/probe_voice_lifecycle.py` 需在板端仓库布局运行，模拟取消、界面卡死和桌面退出。

`sh scripts/check-board.sh usb` 将当前工作区的程序和测试复制到板端临时目录，运行单元测试后自动清理。也可把 usb 换成设备当前 IP。生命周期脚本额外传 `--mic` 可用真实麦克风验证释放，需要先退出应用，输入丢弃且不上传。

历史上各轮测试对应不同代码版本。当前快照没有统一的整机验收结果。详见[问题与待办](STATUS.md)。
