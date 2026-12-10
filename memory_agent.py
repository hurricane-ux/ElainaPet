"""
带持久记忆的对话 agent（DeepSeek API 版）
核心思路：
1. 启动时 load 历史记忆
2. 每轮对话把"历史记忆 + 用户发言"一起发给 DeepSeek
3. AI 的回复存回记忆
"""
import json
import os
import requests
from datetime import datetime, timedelta

from env import DeepSeek_API_key, model_name
from weather import get_weather, get_weather_data
from my_schedule import add_event, show_schedule, parse_add_command
from persona import system_prompt as persona_system_prompt

MEMORY_FILE = "memory.json"

# ===== 记忆的"保质期"设置（想调整就改这里）=====
MEMORY_MAX_AGE_DAYS = 3          # 记忆最多保留几天，过期自动删
MEMORY_MAX_BYTES = 20 * 1024     # 记忆总量上限（字节），超出后从最旧的开始删，像队列

# AI 最多连续调用几轮工具（防止它卡在死循环里）
MAX_TOOL_ROUNDS = 5

# 工具清单：告诉 AI "你有哪些工具可以用、每个工具要什么参数"同时要自己加工具的话也在这里
# AI 不会真的执行代码，它只会回复"我想调用哪个工具 + 参数"
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": (
                "查询某个城市今天的原始天气数据：天气现象、当前气温、体感温度、"
                "今日最低/最高气温、降水概率。数据只供你自己解读："
                "请结合用户的场景用你的口吻给出建议（带伞、穿衣、适不适合运动），"
                "不要原样罗列数据，不要照抄 JSON。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "城市名，如：南京、北京"},
                },
                "required": ["city"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_event",
            "description": "添加一条日程",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "日期，格式 YYYY-MM-DD"},
                    "time": {"type": "string", "description": "时间，格式 HH:MM，如 15:00"},
                    "title": {"type": "string", "description": "事项名称"},
                },
                "required": ["date", "time", "title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "show_schedule",
            "description": "查看所有日程",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]


def run_tool(name, args):
    """
    真正执行工具的地方
    name: AI 想调用的工具名
    args: AI 给出的参数（字典）
    返回值统一是字符串，方便直接塞回给 AI
    """
    try:
        if name == "get_weather":
            data = get_weather_data(args["city"])
            if data is None:
                return f"没有找到城市：{args['city']}"
            # 只给原始数字，让 AI 自己解读、自己组织语言
            return json.dumps(data, ensure_ascii=False)
        elif name == "add_event":
            return add_event(args["date"], args["time"], args["title"])
        elif name == "show_schedule":
            return show_schedule()
        else:
            return f"没有这个工具：{name}"
    except KeyError as e:
        return f"缺少参数：{e}"
    except Exception as e:
        return f"工具执行失败：{e}"


def load_memory():
    """读取记忆文件，不存在就返回空结构；顺便清掉过期的旧记忆"""
    memory = {"conversations": []}
    if os.path.exists(MEMORY_FILE):
        try:
            with open(MEMORY_FILE, "r", encoding="utf-8") as f:
                memory = json.load(f)
        except (json.JSONDecodeError, OSError):
            memory = {"conversations": []}     # 文件坏了就当空的，不让程序崩
    memory.setdefault("conversations", [])
    trim_memory(memory)
    return memory


def memory_size(convs):
    """记忆内容占多少字节（就是发给 AI 的那部分有多大）"""
    return len(json.dumps(convs, ensure_ascii=False).encode("utf-8"))


def trim_memory(memory):
    """
    记忆的"队列式"清理：
    1. 先删超过保质期的（默认 3 天前的；老格式没有时间戳的条目也一并清掉）
    2. 再看总量：超过上限就从最旧的开始一条一条删（先进先出）
    """
    convs = memory["conversations"]
    cutoff = (datetime.now() - timedelta(days=MEMORY_MAX_AGE_DAYS)).strftime("%Y-%m-%d %H:%M")
    convs[:] = [m for m in convs if m.get("time", "") >= cutoff]
    while convs and memory_size(convs) > MEMORY_MAX_BYTES:
        convs.pop(0)


def save_memory(memory):
    """把记忆存进文件"""
    trim_memory(memory)
    with open(MEMORY_FILE, "w", encoding="utf-8") as f:
        json.dump(memory, f, ensure_ascii=False, indent=4)


def add_message(memory, role, content):
    """往记忆里追加一条对话记录（带时间戳），自动按时间和大小清理旧的"""
    memory["conversations"].append({
        "role": role,
        "content": content,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
    })
    trim_memory(memory)


def show_history(memory):
    """打印历史对话"""
    if not memory["conversations"]:
        print("（还没有记忆）")
        return
    print(f"\n===== 历史记忆（保留 {MEMORY_MAX_AGE_DAYS} 天 / 上限 {MEMORY_MAX_BYTES // 1024} KB）=====")
    for msg in memory["conversations"]:
        print(f"[{msg.get('time', '??')} {msg['role']}] {msg['content']}")
    print("====================\n")


def call_deepseek(messages):
    """
    调 DeepSeek API（超时或网络抖动会自动重试一次，桌宠等不了太久）
    messages 是对话历史列表，格式：
    [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}]
    返回 AI 这一轮的 message（字典）
    """
    last_error = {"content": "（网络不太顺畅，刚才没连上。稍后再戳我一次试试）"}

    # 发布给别人用时：Key 没填就给一句友好提示，而不是一堆报错
    if not str(DeepSeek_API_key).strip():
        return {"content": "（聊天功能还没配置好：打开 env.py，把你的 DeepSeek API Key 填进引号里，保存后重新启动我）"}

    for attempt in range(2):
        try:
            response = requests.post(
                "https://api.deepseek.com/chat/completions",
                headers={
                    "Authorization": f"Bearer {DeepSeek_API_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model_name,
                    "messages": messages,
                    "tools": TOOLS,            # 把工具清单一起发过去
                    "tool_choice": "auto",     # 由 AI 自己决定要不要用工具
                },
                timeout=45,
            )
            result = response.json()

            # 按你学过的：先检查有没有出错，再取值
            if "choices" not in result:
                return {"content": f"API 出错了: {result.get('error', result)}"}

            # 从"包裹"里剥出答案
            return result["choices"][0]["message"]

        except requests.exceptions.Timeout:
            last_error = {"content": "（等太久了，这次先放弃。稍后再戳我一次试试）"}
        except requests.exceptions.RequestException as e:
            last_error = {"content": f"（网络出错了：{e}）"}
    return last_error


def chat_with_memory(memory, user_input, style="terminal"):
    """
    带记忆对话：历史 + 新发言 一起发给 AI，
    style="terminal"：终端聊天，正常长度
    style="pet"：桌宠气泡模式，回复强制很短（人设和长度规则在 persona.py 里）
    """
    # 系统提示词：人设 + 工具规则 + 现在几点，全部由 persona.py 生成
    messages = [
        {"role": "system", "content": persona_system_prompt(style)},
    ]
    # 把历史对话加进去（API 里 assistant 就代表 AI 自己）
    for msg in memory["conversations"]:
        role = "assistant" if msg["role"] == "agent" else "user"
        messages.append({"role": role, "content": msg["content"]})
    # 加上用户这句新话
    messages.append({"role": "user", "content": user_input})

    for round_no in range(MAX_TOOL_ROUNDS):
        message = call_deepseek(messages)
        tool_calls = message.get("tool_calls")

        # 没有 tool_calls，说明 AI 已经给出最终回答
        if not tool_calls:
            return message.get("content", "")

        # AI 想调用工具：先把它这个"决定"记进对话，再执行工具
        messages.append(message)

        for call in tool_calls:
            name = call["function"]["name"]
            try:
                args = json.loads(call["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {}   # 参数不是合法 JSON，当作空参数，让工具返回报错提示

            print(f"agent: [调用工具] {name}({args})")
            result = run_tool(name, args)

            # 工具结果用 role="tool" 送回给 AI
            messages.append({
                "role": "tool",
                "tool_call_id": call["id"],
                "content": result,
            })

    return "工具调用次数太多，我先停下来了。"


def main():
    memory = load_memory()
    size_kb = memory_size(memory["conversations"]) / 1024
    print(f"记忆加载完成！保留 {len(memory['conversations'])} 条（约 {size_kb:.1f} KB）"
          f"｜保质期 {MEMORY_MAX_AGE_DAYS} 天、总量上限 {MEMORY_MAX_BYTES // 1024} KB，超出自动从最旧的删起")
    #自己测试
    print("命令：/history 看记忆 | /clear 清空记忆 | /weather 城市 查天气 | /add 日期 时间 事项 添加日程 | /schedule 看日程 | /quit 退出\n")

    while True:
        user_input = input("你: ").strip()

        if user_input == "/quit":
            save_memory(memory)
            print("记忆已保存，再见！")
            break
        elif user_input == "/history":
            show_history(memory)
            continue
        elif user_input == "/clear":
            # 清空记忆：旧的对话可能会把 AI "带偏"，清掉就能重新开始
            memory["conversations"].clear()
            save_memory(memory)
            print("记忆已清空！")
            continue
        elif user_input == "":
            continue
        elif  user_input.startswith("/weather"):
            parts = user_input.split(maxsplit=1)
            city =parts[1] if len(parts)>1 else "南京"
            print(get_weather(city))
            continue
        elif user_input.startswith("/add"):
            parsed = parse_add_command(user_input)
            if parsed:
                date, time, title = parsed
                print(add_event(date, time, title))
            else:
                print("格式：/add 日期 时间 事项（如 /add 明天 09:00 体检）")
            continue
        elif user_input == "/schedule":
            print(show_schedule())
            continue

        # 记住用户说的话
        add_message(memory, "user", user_input)

        # 调 AI 拿回复
        print("agent: (思考中...)")
        reply = chat_with_memory(memory, user_input)
        print(f"agent: {reply}")

        # 记住 AI 的回复
        add_message(memory, "agent", reply)

        # 每轮都存一次
        save_memory(memory)


if __name__ == "__main__":
    main()
