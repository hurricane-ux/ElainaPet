"""
日程管理模块
功能：添加日程、查看日程、查看某一天的日程、检查即将到来的事项
日程格式：{"date": "2026-12-03", "time": "15:00", "title": "开会"}
"""
import json
import os
from datetime import datetime, timedelta

# 用"本文件所在的目录"拼出完整路径：不管程序从哪个目录启动，都能找到 schedule.json
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SCHEDULE_FILE = os.path.join(BASE_DIR, "schedule.json")


def load_schedule():
    """读取日程文件，不存在就返回空结构"""
    if os.path.exists(SCHEDULE_FILE):
        with open(SCHEDULE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"events": []}


def save_schedule(schedule):
    """把日程存进文件"""
    with open(SCHEDULE_FILE, "w", encoding="utf-8") as f:
        json.dump(schedule, f, ensure_ascii=False, indent=4)


def to_full_date(date_str):
    """把"今天""明天""后天"换成真正的日期，其他写法原样返回"""
    today = datetime.now().date()
    if date_str == "今天":
        return today.strftime("%Y-%m-%d")
    elif date_str == "明天":
        return (today + timedelta(days=1)).strftime("%Y-%m-%d")
    elif date_str == "后天":
        return (today + timedelta(days=2)).strftime("%Y-%m-%d")
    return date_str


def add_event(date_str, time_str, title):
    """
    添加一条日程
    date_str: "2026-12-03" 或 "今天"/"明天"
    time_str: "15:00"
    title: "开会"
    """
    schedule = load_schedule()

    # 支持用"今天""明天"快捷输入
    date_str = to_full_date(date_str)

    event = {
        "date": date_str,
        "time": time_str,
        "title": title,
        "notified": False,      # 标记是否已提醒过 通过键来标注
    }

    schedule["events"].append(event)
    save_schedule(schedule)

    return f"已添加：{date_str} {time_str} {title}"


def show_schedule():
    """查看所有日程，按时间排序"""
    schedule = load_schedule()

    if not schedule["events"]:
        return "目前没有任何日程。"

    # 按日期+时间排序
    events = sorted(schedule["events"], key=lambda e: e["date"] + " " + e["time"])

    lines = ["===== 我的日程 ====="]
    for e in events:
        lines.append(f"{e['date']} {e['time']}  {e['title']}")

    lines.append(f"共 {len(events)} 条")
    lines.append("====================")

    return "\n".join(lines)


def get_events_on(date_str):
    """
    返回某一天的日程列表，按时间排序
    date_str: "2026-12-10" 或 "今天"/"明天"
    """
    date_str = to_full_date(date_str)
    events = [e for e in load_schedule()["events"] if e.get("date") == date_str]
    return sorted(events, key=lambda e: e.get("time", ""))


def check_upcoming():
    """
    检查 1 小时内的日程，返回需要提醒的事项列表
    每条只提醒一次（notified 标记）
    """
    schedule = load_schedule()
    now = datetime.now()
    reminders = []

    for event in schedule["events"]:
        if event["notified"]:
            continue   # 已经提醒过了，跳过

        # 把日期+时间拼成 datetime 对象
        try:
            event_time = datetime.strptime(
                f"{event['date']} {event['time']}", "%Y-%m-%d %H:%M"
            )
        except ValueError:
            continue   # 格式不对就跳过

        # 时间差
        diff = event_time - now

        # 在未来 1 小时内（0 ~ 60 分钟）
        if 0 < diff.total_seconds() <= 3600:
            minutes_left = int(diff.total_seconds() / 60)
            reminders.append(f"提醒：{event['title']} 还有 {minutes_left} 分钟到（{event['time']}）")
            event["notified"] = True   # 标记已提醒

    # 如果有新提醒，保存标记
    if reminders:
        save_schedule(schedule)

    return reminders


def parse_add_command(text):
    """
    解析 /add 命令
    支持的格式：
      /add 2026-12-03 15:00 开会
      /add 明天 09:00 体检
      /add 今天 20:00 跑步
    返回 (date, time, title) 或 None
    """
    parts = text.split(maxsplit=3)
    if len(parts) < 4:
        return None
    return parts[1], parts[2], parts[3]
