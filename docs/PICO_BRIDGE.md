# 板端 PicoClaw 找物桥接

CPM Harness 把找物问题及具体物品名交给 Pine Memory 的回环 HTTP 工具。查询层复用 SQLite 只读检索代码，取得候选时间、来源和文字线索。会话确认后，桥接以一次性的 PicoClaw 命令调用 ModelBest MiniCPM5-15B-A2.5B，要求模型选择有用的记录编号。板端校验编号，并根据原记录整理可供口播的文字。出现不同来源的记录时按实际时间列出，提示位置可能已变。引用的照片编号对应历史页的原图编号。

交互示例

- 「我要出门了，帮我找耳机、工牌和雨伞。」
- 「上一次呢？」沿用刚引用的记录作为起点，返回更早的匹配。
- 没有匹配时逐件说明。未同意、PicoClaw 未配置或超时时，结果标注为本地查询。

## 安装与回退

1. 在项目目录通过 SSH 运行安装脚本。命令只针对已校验主机密钥的开发板。

   ```sh
   ssh -o StrictHostKeyChecking=yes -o HostKeyAlias=192.168.117.60 \
     root@10.214.19.1 'sh -s' < scripts/install-pico-bridge.sh
   ```

2. 按项目板端部署流程更新 Pine Memory 与 Harness 工具定义。PicoClaw 使用现有 MAP 个人凭据文件。安装脚本只写入 `/opt/pine-memory-pico/picoclaw`，校验固定发行包的 SHA-256，无需启动 PicoClaw Gateway 或改它的全局配置。
3. 若需停用桥接，停用新工具入口或把专用二进制移至该目录下别名。原有相机和基于 SQLite 的文本查询可以独立使用。

PicoClaw 进程降为 UID/GID 65534，禁用已注册工具并设置空白名单。模型请求携带的工具数量在每次运行后验证为零。每次调用的配置、工作区和会话文件放在专用临时目录，进程退出后清理。查询文字通过标准输入交给 PicoClaw，不放进进程参数。只有经过同意的本次问题、物品名、限定的候选时间、来源和文字送往 ModelBest。照片二进制、完整数据库和历史对话不在请求内。正常结束会删除临时凭据副本。整机突然断电可能留下临时目录，由系统临时目录清理流程处理。12 秒进程超时之后回退到本地查询。

[CPM Harness 自定义工具说明](https://github.com/TheNight-Watch/pineacam-docs/blob/main/docs/03-CPM-Harness.md) · [PicoClaw 0.3.1 官方发行](https://github.com/sipeed/picoclaw/releases/tag/v0.3.1)

## 测试

- 本地单测 `python3 -m unittest discover -s tests -p test_pico_bridge.py` 校验候选字段、证据顺序和游标、非法返回、未配置及超时。
- 在板端临时仓库副本运行 `python3 tests/probe_pico_bridge.py`，使用虚构数据真实调用模型，检查三件物品分别返回口述、照片和无记录。
- 同样运行 `python3 tests/probe_pico_http.py`，使用回环临时端口与模拟 SQLite 查询生产处理器。已实测未经同意时走本地路径、同意后真实使用 PicoClaw、追问返回更早的口述位置。关闭时回收临时服务。
- 此板端已安装 PicoClaw 0.3.1，并验证 ModelBest 调用和回环 HTTP 链路。测试没有读取个人历史。现场真人记录和查找已由用户确认，多轮追问仍待验收。


## O5 协议 5 合成联调

在板端的临时代码副本运行 `python3 tests/probe_voice_find_item.py /root/o5_config.json`。脚本默认用固定文本合成语音，也可通过 `--synthetic-audio` 供给同一句话的离线合成音频。脚本读取 O5 配置用于鉴权，向临时库写入虚构工牌位置，使用临时回环 HTTP 端口。关闭后回收测试服务和数据库。

- 函数调用会话启用 `runtime=fc_duplex` 和 `protocol_version=5`。通过 `system.tools` 声明工具，显式提供 TTS 参考音频。每个语音帧为 16 kHz 单声道 WAV，`input_id` 在 `input` 内。
- 客户端等待完整的 `response.tool_call.done`，校验测试物品和委托确认。真实 PicoClaw 返回后，客户端用同一个 `tool_call_id` 发送 `input.tool_result`。接上电源后，经 Wi-Fi `192.168.8.169` 在板端用同一离线合成问题复跑两轮。每轮均发出 1 次找物调用，确认消费 1 个真实 PicoClaw 结果，收到 17 块语音及完整回复结束事件。回复包含合成库的位置「青色抽屉第二格」，并说明物品可能已移动。
- `--runtime public` 与 `--runtime configured` 复现普通协议对照。两条路径都能生成语音，测试中都跳过了工具。原厂 Harness 的现场测试已确认 `/remember`、`/find_items` 和实际口播。是否成功委派 PicoClaw 以合成联调的后端与消费事件为准。 [CPM Harness 文档](https://github.com/TheNight-Watch/pineacam-docs/blob/main/docs/03-CPM-Harness.md)
