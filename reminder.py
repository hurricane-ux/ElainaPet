"""
定时通知器
功能：
1. 每天早上 08:00 → 推送"今日天气""穿衣提醒""今日日程"
   （8 点时电脑没开机的话，开机后只要过了 8 点就会补发一次）
2. 每分钟检查日程 → 1 小时内要做的事发提醒

提醒的展示方式两种：
- 默认：Windows 系统通知（屏幕右下角弹 toast）
- --pet：桌宠模式——一只小宠物住在屏幕右下角，提醒从它头顶的气泡里说出来
  （形象可在 pet_assets 文件夹放图片换装，详见 pet.py 开头说明）

运行方式：
    python reminder.py              前台运行，按 Ctrl+C 退出（系统通知）
    python reminder.py --pet        桌宠模式（有窗口，关闭窗口即退出）
    python reminder.py --test       立刻发一组测试通知，然后退出
    python reminder.py --install    设置开机自启（登录后后台静默运行桌宠），并立即启动
    python reminder.py --uninstall  取消开机自启，并让后台运行的通知器退出
"""
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime

import schedule
from winotify import Notification, audio

from weather import get_weather
from my_schedule import check_upcoming, get_events_on

# 用"本文件所在的目录"拼出完整路径：不管程序从哪个目录启动，都能找到项目里的文件
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE_DIR, "reminder_state.json")   # 记录"今天的早报发过没有"
LOG_FILE = os.path.join(BASE_DIR, "reminder.log")            # 运行日志
STOP_FILE = os.path.join(BASE_DIR, "reminder.stop")          # 出现这个文件，通知器就退出

# 你所在的城市（改这里）
MY_CITY = "南京"
MORNING_TIME = "08:00"      # 每天发天气和日程的时间
APP_ID = "我的助手"          # 通知左上角显示的应用名
LOCK_PORT = 53317           # 用来防止同时开两个通知器的本地端口
notify_hook = None          # 桌宠模式会设置它：通知不再弹系统窗口，而是交给桌宠显示

# pythonw.exe 是"没有黑色窗口"的 Python，适合在后台静默运行
PYTHONW = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
# Windows 的"启动"文件夹：放进去的快捷方式会在每次登录时自动打开
STARTUP_DIR = os.path.join(
    os.environ["APPDATA"], "Microsoft", "Windows", "Start Menu", "Programs", "Startup"
)
SHORTCUT_FILE = os.path.join(STARTUP_DIR, "WeatherScheduleReminder.lnk")


# ===== 基础功能 =====

def log(text):
    """打印一行，同时写进日志文件（后台静默运行时看不到终端，就靠日志文件排查问题）"""
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {text}"
    print(line)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def notify(title, message, duration="short"):
    """发一条提醒：桌宠模式下由桌宠说出来，否则弹 Windows 系统通知"""
    log(f"通知：{title} | {message}")
    if notify_hook is not None:
        notify_hook(title, message, duration)
        return
    toast = Notification(app_id=APP_ID, title=title, msg=message, duration=duration)
    toast.set_audio(audio.Default, loop=False)            # 带提示音，不然很容易错过
    toast.tag = f"{title}-{time.time()}"                 # 每条通知编号不同，才不会互相覆盖
    toast.show()


# ===== 两种通知 =====

def send_daily_report():
    """今日天气 + 穿衣提醒 + 今日日程。分三条通知发，避免一条太长被截断"""
    try:
        report = get_weather(MY_CITY)
        facts, _, tips = report.partition("\n")    # 第 1 行是天气数据，第 2 行是穿衣提醒
        notify("今日天气", facts, duration="long")
        if tips:
            notify("穿衣提醒", tips.replace("提醒：", "", 1), duration="long")
    except Exception as e:
        notify("天气查询失败", str(e))

    events = get_events_on("今天")
    if events:
        notify("今日日程", "\n".join(f"{e['time']}  {e['title']}" for e in events), duration="long")
    else:
        notify("今日日程", "今天没有安排")


def check_schedule():
    """检查日程，1 小时内要做的事弹通知"""
    reminders = check_upcoming()
    for r in reminders:
        notify("日程提醒", r.replace("提醒：", "", 1))


# ===== 早报：定时发 + 错过了补发 =====

def load_state():
    """读取状态文件，不存在就返回空字典"""
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=4)


def send_morning_report():
    try:
        send_daily_report()
    except Exception:
        log("早报发送出错：\n" + traceback.format_exc())
    state = load_state()
    state["morning_report_date"] = datetime.now().strftime("%Y-%m-%d")
    save_state(state)


def morning_report_is_due(now):
    """现在要不要发早报：已过 8 点，并且今天还没发过"""
    return (
        now.strftime("%H:%M") >= MORNING_TIME
        and load_state().get("morning_report_date") != now.strftime("%Y-%m-%d")
    )


def catch_up_morning_report():
    """补发早报：比如 8 点时电脑没开机，开机后启动通知器时就补发一次"""
    if morning_report_is_due(datetime.now()):
        log("今天的早报还没发过，现在补发")
        send_morning_report()


def run_with_pet():
    """
    桌宠模式：主线程画桌宠（pygame 的窗口必须开在主线程），
    后台线程照常跑定时任务；通知经过 notify_hook 转成桌宠头顶的气泡
    """
    import pet    # 放在函数里导入，避免循环导入

    if is_another_notifier_running():
        print("通知器已经在运行了，不用再开一个。")
        return

    bubble_q = queue.Queue()

    def to_bubble(title, message, duration="short"):
        """把通知翻译成小宠物会说的话（按时间打招呼，更有温度）"""
        hour = datetime.now().hour
        if hour < 11:
            hello = "早上好呀！"
        elif hour < 14:
            hello = "中午好！"
        elif hour < 18:
            hello = "下午好！"
        else:
            hello = "晚上好！"
        if title == "今日天气":
            text = f"{hello}{message}"
        elif title == "今日日程":
            text = "今天没有安排，好好休息~" if message == "今天没有安排" else f"今天的安排来啦：\n{message}"
        elif title == "日程提醒":
            text = f"别忘了——{message}"
        elif title == "天气查询失败":
            text = f"呜，天气没查到：{message}"
        else:
            text = message
        bubble_q.put((text, 15 if duration == "long" else 9, "reminder"))   # 第3位是身份标签：桌宠发消息时会保留 reminder、清掉闲聊

    def scheduler():
        global notify_hook
        notify_hook = to_bubble
        try:
            run()                                     # 复用原来的定时循环
        finally:
            bubble_q.put(("__退出__", 0))              # 收到退出指令时，让桌宠一起关闭

    threading.Thread(target=scheduler, daemon=True).start()
    pet.run(bubble_q, MY_CITY)                        # 主线程开桌宠窗口，关窗口就整个退出


# ===== 防止开两个 + 开机自启 =====

def acquire_lock():
    """
    试着占用一个本地端口，用来防止同时运行两个通知器（否则通知会弹两遍）
    占用成功 → 返回这个 socket（要一直留着，程序退出时端口才会释放）
    占用失败 → 返回 None，说明已经有一个通知器在运行
    """
    lock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        lock.bind(("127.0.0.1", LOCK_PORT))
    except OSError:
        return None
    return lock


def is_another_notifier_running():
    lock = acquire_lock()
    if lock is None:
        return True
    lock.close()      # 刚才只是探测一下，没人在运行就把端口还回去
    return False


def install_autostart():
    """在 Windows 的"启动"文件夹里放一个快捷方式：以后每次登录 Windows，通知器都会自动在后台运行"""
    import win32com.client    # 来自 pywin32 库，用来创建 Windows 快捷方式

    shortcut = win32com.client.Dispatch("WScript.Shell").CreateShortcut(SHORTCUT_FILE)
    shortcut.TargetPath = PYTHONW
    shortcut.Arguments = f'"{os.path.abspath(__file__)}" --pet'
    shortcut.WorkingDirectory = BASE_DIR
    shortcut.Description = "定时推送天气和日程提醒"
    shortcut.Save()


def uninstall_autostart():
    """删除"启动"文件夹里的快捷方式；通知器如果正在后台运行，让它自己退出"""
    if os.path.exists(SHORTCUT_FILE):
        os.remove(SHORTCUT_FILE)
        log("已取消开机自启")
    else:
        log("没有设置过开机自启，不用处理")

    if is_another_notifier_running():
        with open(STOP_FILE, "w"):
            pass
        log("已通知后台运行的通知器退出")
    else:
        log("通知器当前没有在运行")


def start_in_background():
    """在后台静默启动一个通知器（没有窗口）"""
    subprocess.Popen([PYTHONW, os.path.abspath(__file__)], cwd=BASE_DIR)


# ===== 主流程 =====

def run():
    """前台运行通知器：一直循环，到点就发通知"""
    lock = acquire_lock()    # 从这里开始占住端口，直到程序退出

    if os.path.exists(STOP_FILE):
        os.remove(STOP_FILE)      # 清掉上次留下的退出指令，不然一启动就退出

    log("=" * 50)
    log("定时通知器已启动")
    log(f"城市: {MY_CITY} | 早报: 每天 {MORNING_TIME} | 日程检查: 每 1 分钟")
    log(f"日志文件: {LOG_FILE}")
    log("=" * 50)

    # 启动时检查一次：今天的早报要不要补发、有没有快到的日程
    catch_up_morning_report()
    check_schedule()

    # === 定时任务设置 ===
    schedule.every().day.at(MORNING_TIME).do(send_morning_report)
    schedule.every(1).minutes.do(check_schedule)

    # 主循环：每秒检查一次有没有到点的任务
    while True:
        try:
            schedule.run_pending()
            if os.path.exists(STOP_FILE):       # 收到退出指令（--uninstall 放进来的）
                os.remove(STOP_FILE)
                log("收到退出指令，通知器已退出")
                break
            time.sleep(1)
        except KeyboardInterrupt:
            log("已退出")
            break


def main():
    if "--test" in sys.argv:
        log("发一组测试通知")
        send_daily_report()
        return

    if "--pet" in sys.argv:
        run_with_pet()
        return

    if "--install" in sys.argv:
        install_autostart()
        log(f"已设置开机自启：{SHORTCUT_FILE}")
        start_in_background()
        log("通知器已在后台启动，没有窗口；想取消就运行：python reminder.py --uninstall")
        return

    if "--uninstall" in sys.argv:
        uninstall_autostart()
        return

    if is_another_notifier_running():
        print("通知器已经在运行了，不用再开一个。")
        return

    run()


if __name__ == "__main__":
    main()
