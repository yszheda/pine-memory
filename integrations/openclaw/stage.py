"""Choose a clearly labelled demo without silently switching data sources."""
import ipaddress
import os
import signal
import sys
from pathlib import Path
import subprocess
import offline
from run import ssh

ROOT = Path(__file__).resolve().parents[2]


def ready(host, live):
    check = "test -r /maixapp/apps/photo_voice_demo/map_client.py"
    if live:
        check += " && test -r /root/.local/share/photo_voice_demo/captures.sqlite3"
    try:
        result = subprocess.run(ssh(host) + [check], timeout=7, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        print("连接失败。可重试、换地址、播放视频或选离线演练。")
        return False
    if result.returncode:
        print("相机未连接或所需文件不可读。未启动模型，也未切换到样例。")
        return False
    print("相机连接和所需文件检查通过。云端状态以实际请求为准。")
    return True


def launch(choice, host):
    if choice == "3":
        return offline.main()
    elif choice == "4":
        command = ["open", str(ROOT / "submission/Pine-Memory.mp4")]
    elif choice == "9":
        command = ["open", str(ROOT / "submission/Pine-Memory-OpenClaw.mp4")]
    elif choice == "11":
        command = ["open", str(ROOT / "submission/Pine-Memory-60s.mp4")]
    elif choice == "6":
        command = [sys.executable, str(ROOT / "integrations/openclaw/showcase.py")]
    elif choice in ("1", "2", "7", "8", "10"):
        live = choice in ("1", "8")
        try:
            host = str(ipaddress.IPv4Address(host))
        except ValueError:
            print("请选择 5 设置有效的相机 IPv4 地址。")
            return
        print("正在检查相机连接…", flush=True)
        if not ready(host, live):
            return
        command = [str(ROOT / "scripts/pine-openclaw.sh")]
        if choice in ("7", "8", "10"):
            command.append("--screen")
        if choice == "10":
            command.append("--device-note-rehearsal")
        if live:
            command.append("--live")
    else:
        print("请输入菜单编号。")
        return
    try:
        env = dict(os.environ, PINEACAM_HOST=host)
        if choice == "10":
            # Give the rehearsal time to remove its remote scratch database on Ctrl+C.
            with subprocess.Popen(command, cwd=ROOT, env=env, start_new_session=True) as child:
                try:
                    returncode = child.wait()
                except KeyboardInterrupt:
                    child.send_signal(signal.SIGINT)
                    returncode = child.wait()
                    if not returncode:
                        print("已结束演示。")
                if returncode:
                    raise subprocess.CalledProcessError(returncode, command)
        else:
            subprocess.run(command, cwd=ROOT, env=env, check=True)
    except KeyboardInterrupt:
        print("已结束演示。")
    except (OSError, subprocess.CalledProcessError):
        print("本次演示未正常结束。可以重试或选择其他模式。")


def main():
    host = os.environ.get("PINEACAM_HOST", "10.214.19.1")
    while True:
        print(f"""
松果记忆    当前相机地址 {host}
1  真实找物    选择即同意将问题和匹配文字发送给 ModelBest，并在屏幕显示
2  模型演练    官方 OpenClaw 使用合成记录，仍需相机联网
3  离线演练    临时样例，可改位置和追问，不调用模型
4  播放视频    约 72 秒，真实调用回放，使用合成记录
5  更换地址    仅对本次演示生效

浏览器投屏，结束时在此按 Ctrl+C
6  离线投屏    可改位置、追问和重置，无需相机或网络
7  模型投屏    官方 OpenClaw 查询合成记录，需相机联网
8  真实投屏    只读。问题和匹配文字交给 ModelBest 并投屏，原图默认隐藏，可开启本次自动显示
9  操作短片    约半分钟，官方 OpenClaw 实际操作回放，合成记录，等待已缩短
10 板端补记演练    沿用 5 的地址，确认后只写板端合成隔离库
11 一分钟离线剪辑   预制样例，无需联网
""")
        choice = input("选择 1–11，回车退出 > ").strip()
        if not choice:
            return
        if choice == "5":
            value = input("相机 IPv4，直接回车保留当前地址 > ").strip()
            if value:
                try:
                    host = str(ipaddress.IPv4Address(value))
                except ValueError:
                    print("地址无效，保留当前设置。")
        else:
            launch(choice, host)


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print()
