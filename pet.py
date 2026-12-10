"""
桌宠：住在屏幕右下角的小魔女
- 提醒从她头顶的气泡里"说"出来；左键戳她会弹出输入框，打字就能和她聊天
  （聊天由 DeepSeek 用 persona.py 里的人设回答，回复也会进记忆 memory.json）
- 形象全部来自 pet_assets 文件夹（透明背景 PNG），换图片就能换角色
  - idle_1.png、idle_2.png ... 序列帧循环 | 透明 GIF 自动拆帧 | 单张 pet.png（必需）
  - 另备几张姿态图，程序自动加载：fly.png 骑扫帚飞行 / sit.png 盘坐发呆 /
    eat.png 啃面包 / yawn.png 打哈欠 / smug.png 得意（发消息夸她会触发得意）
- 平时上下浮动、左右轻摆，每隔几分钟骑着扫帚在桌面上飘一段
- 互动：左键戳她聊天（输入框支持系统输入法打中文）| 双击看今日日程 | 右键查天气 |
  中键退出 | Esc 关输入框/退出 | 按住拖动
"""
import ctypes
import glob
import json
import math
import os
import queue
import random
import sys
import threading
import time

# 让 Windows 输入法（微软拼音/搜狗等）能在 pygame 窗口里弹出候选框
# 这个环境变量必须在 pygame 初始化之前设置，所以放在 import pygame 上面
os.environ.setdefault("SDL_IME_SHOW_UI", "1")

import pygame

from weather import get_weather
from my_schedule import get_events_on
from persona import (PET_NAME, GREETING, REACT_LINES, IDLE_LINES,
                     WEATHER_PREFIX, SCHEDULE_PREFIX, SCHEDULE_EMPTY,
                     POSE_LINES, PRAISE_WORDS, POSE_NAMES, PRAISE_POSE,
                     POSE_DURATIONS, POSE_DEFAULT_DURATION)
import memory_agent

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
POSITION_FILE = os.path.join(BASE_DIR, "pet_state.json")   # 记住她被拖到的位置
ASSET_DIR = os.path.join(BASE_DIR, "pet_assets")           # 放形象图片的文件夹
SPRITE_HEIGHT = 190                                        # 图片模式下形象的显示高度

# ===== 窗口尺寸和颜色 =====
W, H = 300, 430
KEY = (1, 2, 3)              # 透明色：画面里这个颜色的像素会变透明（别在形象上用这个颜色）
BUBBLE_BG = (255, 253, 247)
BUBBLE_BORDER = (216, 203, 182)
TEXT_COLOR = (74, 59, 42)
INPUT_BG = (250, 248, 242)          # 输入框底色
INPUT_BORDER = (168, 156, 138)
INPUT_TEXT = (60, 50, 40)
INPUT_HINT = (150, 140, 125)
INPUT_COMPOSING = (110, 120, 190)   # 正在拼、还没上屏的拼音的颜色

# ===== Windows API：置顶 + 抠图透明 + 移动窗口 =====
user32 = ctypes.windll.user32
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010


def make_pet_window(hwnd, key_color):
    """把无边框窗口变成桌宠窗口：置顶、不出现在任务栏、颜色抠图透明"""
    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_TOPMOST = 0x00000008
    WS_EX_TOOLWINDOW = 0x00000080
    LWA_COLORKEY = 0x00000001

    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW)
    # COLORREF 的格式是 0x00BBGGRR
    color_ref = key_color[0] | (key_color[1] << 8) | (key_color[2] << 16)
    user32.SetLayeredWindowAttributes(hwnd, color_ref, 0, LWA_COLORKEY)


def move_window(hwnd, x, y):
    user32.SetWindowPos(hwnd, 0, int(x), int(y), 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)


def screen_size():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


# ===== 文字换行：按像素宽度把一段话折成多行 =====
def wrap_text(text, font, max_width):
    lines = []
    for paragraph in text.split("\n"):
        line = ""
        for ch in paragraph:
            if line and font.size(line + ch)[0] > max_width:
                lines.append(line)
                line = ch
            else:
                line += ch
        lines.append(line)
    return lines


def load_position():
    if os.path.exists(POSITION_FILE):
        try:
            with open(POSITION_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    sw, sh = screen_size()
    return {"x": sw - W - 16, "y": sh - H - 70}   # 默认待在右下角


def save_position(x, y):
    with open(POSITION_FILE, "w", encoding="utf-8") as f:
        json.dump({"x": x, "y": y}, f)


# ===== 形象素材：全部来自 pet_assets 文件夹 =====

def load_sprite_frames(asset_dir=None):
    """
    读取形象素材，返回 (帧列表 pygame.Surface, 每秒帧数)；没有素材返回 (None, 0)
    优先级：PNG 序列帧 > pet.png 单张 > GIF 自动拆帧
    """
    asset_dir = asset_dir or ASSET_DIR
    if not os.path.isdir(asset_dir):
        return None, 0

    # 1) PNG 序列帧（idle_1.png ~ idle_8.png），按文件名顺序循环（姿态图 fly/sit/eat... 不算）
    pngs = sorted(glob.glob(os.path.join(asset_dir, "idle_*.png")))
    if len(pngs) >= 2:
        return [pygame.image.load(p).convert_alpha() for p in pngs], 8

    # 2) 单张透明图 pet.png：静止形象（程序会加浮动和轻摆）
    pet_png = os.path.join(asset_dir, "pet.png")
    if os.path.exists(pet_png):
        return [pygame.image.load(pet_png).convert_alpha()], 0

    # 3) GIF：用 Pillow 拆成逐帧透明图
    gifs = glob.glob(os.path.join(asset_dir, "*.gif"))
    if gifs:
        try:
            from PIL import Image, ImageSequence
            img = Image.open(gifs[0]).convert("RGBA")
            frames = []
            for frame in ImageSequence.Iterator(img):
                raw = frame.tobytes()
                surf = pygame.image.frombuffer(raw, frame.size, "RGBA")
                frames.append(surf.convert_alpha())
            return frames, 10
        except Exception as e:
            print(f"GIF 素材读取失败：{e}")

    return None, 0


class Pet:
    def __init__(self, messages, city, auto_quit_ms=None, asset_dir=None):
        self.messages = messages          # 提醒队列：(文本, 显示秒数)，外部往里放
        self.city = city
        self.auto_quit_deadline = None if auto_quit_ms is None else time.monotonic() + auto_quit_ms / 1000

        # 聊天用的记忆和 DeepSeek 都按项目目录找文件，先切过去
        os.chdir(BASE_DIR)
        self.memory = memory_agent.load_memory()

        pygame.init()
        pygame.key.set_repeat(400, 35)            # 按住退格键连续删除
        self.screen = pygame.display.set_mode((W, H), pygame.NOFRAME)
        self.hwnd = pygame.display.get_wm_info()["window"]
        make_pet_window(self.hwnd, KEY)
        self.font = pygame.font.SysFont(["microsoftyahei", "msyh", "simhei"], 15)
        self.small_font = pygame.font.SysFont(["microsoftyahei", "msyh", "simhei"], 13)

        # 形象：必须有图片素材（pet.png / idle_N 序列帧 / 透明 GIF），没有就友好报错退出
        self.frames, self.frame_fps = load_sprite_frames(asset_dir)
        self.sprite_h = 0
        if not self.frames:
            pygame.quit()
            print("=" * 62)
            print("没有找到形象图片！请在 pet_assets 文件夹里放一张透明背景 PNG，")
            print("命名为 pet.png（也可以用 idle_1.png、idle_2.png... 序列帧，或透明 GIF）")
            print("=" * 62)
            sys.exit(1)
        w, h = self.frames[0].get_size()
        scale = min(SPRITE_HEIGHT / h, 260 / w)
        size = (max(1, int(w * scale)), max(1, int(h * scale)))
        self.frames = [pygame.transform.smoothscale(f, size) for f in self.frames]
        self.sprite_h = size[1]
        print(f"图片形象已加载：{len(self.frames)} 帧，显示尺寸 {size[0]}x{size[1]}")

        # 飞行姿态：pet_assets/fly.png（骑扫帚的图），没有就用普通形象加倾斜凑合
        self.fly_frame = None
        fly_path = os.path.join(asset_dir or ASSET_DIR, "fly.png")
        if os.path.exists(fly_path):
            f = pygame.image.load(fly_path).convert_alpha()
            fw, fh = f.get_size()
            fs = min(SPRITE_HEIGHT / fh, 260 / fw)
            self.fly_frame = pygame.transform.smoothscale(
                f, (max(1, int(fw * fs)), max(1, int(fh * fs))))
            print("飞行姿态已加载：fly.png")

        # 动作姿态：sit(发呆) / eat(啃面包) / yawn(打哈欠) / smug(得意)，缺哪张就少哪个动作
        self.pose_frames = {}
        for name in POSE_NAMES:            # 动作名单在 persona.py 里配置
            p_path = os.path.join(asset_dir or ASSET_DIR, f"{name}.png")
            if os.path.exists(p_path):
                f = pygame.image.load(p_path).convert_alpha()
                fw, fh = f.get_size()
                fs = min(SPRITE_HEIGHT / fh, 260 / fw)
                self.pose_frames[name] = pygame.transform.smoothscale(
                    f, (max(1, int(fw * fs)), max(1, int(fh * fs))))
        if self.pose_frames:
            print("动作姿态已加载：" + "、".join(self.pose_frames))

        # 状态
        self.frame = 0                    # 帧计数，用来算浮动、摆动
        self.hop_start = -10              # 刚收到提醒时开心地跳一下
        self.bubble = None                # (行列表, 到期时间)
        self.next_idle = time.monotonic() + 300
        self.last_click = 0               # 双击检测
        self.drag_start = None
        self.moved = False

        # 聊天输入框状态
        self.input_active = False         # 输入框是否打开
        self.input_text = ""              # 已经上屏的字
        self.composition = ""             # 输入法正在拼、还没上屏的拼音
        self.thinking = False             # DeepSeek 正在生成回复
        self.chat_reply = None            # 她的回答专属通道：(回复, 秒数)，优先级最高

        # 骑扫帚飘行状态
        self.fly = None                   # {"x0", "x1", "t0", "dur", "dir"}
        self.next_fly = time.monotonic() + random.uniform(120, 300)

        # 动作姿态状态（发呆 / 啃面包 / 打哈欠 / 得意）
        self.pose = None                  # 当前姿态名
        self.pose_until = 0               # 姿态持续到什么时候
        self.next_pose = time.monotonic() + random.uniform(150, 300)

        pos = load_position()
        move_window(self.hwnd, pos["x"], pos["y"])
        self.win_pos = (pos["x"], pos["y"])

    # ---- 主循环 ----
    def run(self):
        clock = pygame.time.Clock()
        running = True
        while running:
            running = self._handle_events()
            self._update()
            self._draw()
            pygame.display.flip()
            clock.tick(30)                # 每秒 30 帧
        save_position(*self.win_pos)
        pygame.quit()

    # ---- 输入框开关：打开时接入系统输入法，关闭时把按键还给系统 ----
    def _open_input(self):
        self.input_active = True
        self.input_text = ""
        self.composition = ""
        pygame.key.start_text_input()
        # 告诉输入法"光标"在输入框这里，候选框就会贴着输入框弹出
        pygame.key.set_text_input_rect(pygame.Rect(12, H - 60, W - 24, 30))

    def _close_input(self):
        self.input_active = False
        self.input_text = ""
        self.composition = ""
        pygame.key.stop_text_input()

    # ---- 事件：拖动、点击、打字、退出 ----
    def _handle_events(self):
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            if event.type == pygame.KEYDOWN:
                if self.input_active:
                    if event.key == pygame.K_ESCAPE:
                        self._close_input()
                    elif self.composition:
                        pass        # 拼音还没上屏：退格/回车这些按键先归输入法管
                    elif event.key == pygame.K_BACKSPACE:
                        self.input_text = self.input_text[:-1]
                    elif event.key == pygame.K_RETURN:
                        self._send_chat()
                elif event.key == pygame.K_ESCAPE:
                    return False
            elif event.type == pygame.TEXTEDITING and self.input_active:
                self.composition = event.text       # 输入法正在拼的拼音（还没选字）
            elif event.type == pygame.TEXTINPUT and self.input_active:
                self.input_text += event.text       # 输入法选好上屏的字（中文/英文/数字都走这里）
                self.composition = ""
            elif event.type == pygame.MOUSEBUTTONDOWN:
                if event.button == 2:                 # 中键退出
                    return False
                if event.button == 1:
                    self.fly = None                   # 一上手拖动/点击，中止飘行
                    if self.pose and self.pose != "smug":
                        self.pose = None              # 点她一下就从发呆/吃东西里回过神
                    if self.thinking:
                        self.drag_start = event.pos   # 施法中：只允许拖动，点别的都不响应
                        self.moved = False
                    elif time.monotonic() - self.last_click < 0.35:
                        self.last_click = 0
                        self._close_input()           # 双击：关输入框、看今日日程
                        self._show_today_schedule()
                    else:
                        self.last_click = time.monotonic()
                        self.drag_start = event.pos   # 可能是要拖动
                        self.moved = False
                elif event.button == 3:
                    self._show_weather()              # 右键：查天气
            elif event.type == pygame.MOUSEMOTION and self.drag_start and event.buttons[0]:
                dx = event.pos[0] - self.drag_start[0]
                dy = event.pos[1] - self.drag_start[1]
                if abs(dx) + abs(dy) > 5:
                    self.moved = True
                    x = self.win_pos[0] + dx
                    y = self.win_pos[1] + dy
                    move_window(self.hwnd, x, y)
                    self.win_pos = (x, y)
                    self.drag_start = event.pos
            elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                if self.drag_start and not self.moved and not self.thinking:
                    if self.input_active:
                        self.messages.put((random.choice(REACT_LINES), 6))   # 已经开着输入框：调侃一句
                    else:
                        self._open_input()              # 单击：打开聊天输入框（连输入法一起接好）
                self.drag_start = None
                if self.moved:
                    save_position(*self.win_pos)
        return True

    # ---- 发送聊天：后台线程调 DeepSeek，回复进气泡 ----
    def _send_chat(self):
        text = self.input_text.strip()
        if not text:
            self._close_input()
            return
        if self.thinking:
            return        # 还在施法：输入框和打好的字都留着，等这句答完再按回车
        self._close_input()

        # 你的问题一发出，之前排队的闲聊台词全部作废（定时提醒除外，提醒不能丢）
        kept = []
        while True:
            try:
                item = self.messages.get_nowait()
            except queue.Empty:
                break
            if len(item) > 2 and item[2] == "reminder":
                kept.append(item)
        for item in kept:
            self.messages.put(item)

        self.thinking = True
        self.bubble = None                  # 清掉旧气泡；"施法中"改由画面直接绘制（见 _draw）
        # 夸她的话：不用等回复，马上得意起来（触发词和动作都在 persona.py 配置）
        if any(w in text for w in PRAISE_WORDS) and PRAISE_POSE in self.pose_frames:
            self.pose = PRAISE_POSE
            self.pose_until = time.monotonic() + 10

        def work():
            try:
                reply = memory_agent.chat_with_memory(self.memory, text, style="pet")
            except Exception as e:
                reply = f"呜，施法失败了：{e}"
            # 聊过的内容也进记忆，终端里 /history 能看到
            memory_agent.add_message(self.memory, "user", text)
            memory_agent.add_message(self.memory, "agent", reply)
            memory_agent.save_memory(self.memory)
            self.thinking = False           # 一到这里，画面立刻换成真回复（优先通道下一帧就取走）
            self.chat_reply = (reply, max(6, min(16, len(reply) // 6 + 6)))

        threading.Thread(target=work, daemon=True).start()

    # ---- 每帧更新：收提醒、闲聊、飘行 ----
    def _update(self):
        now = time.monotonic()
        self.frame += 1

        if self.auto_quit_deadline and now > self.auto_quit_deadline:
            pygame.event.post(pygame.event.Event(pygame.QUIT))

        # 骑扫帚飘来飘去：每隔几分钟在桌面上滑一段（发呆时不飘）
        if (self.fly is None and not self.pose and not self.input_active
                and self.drag_start is None and now > self.next_fly):
            sw, _ = screen_size()
            direction = random.choice((-1, 1))
            distance = direction * random.uniform(140, 320)
            x0 = self.win_pos[0]
            x1 = min(max(4, x0 + distance), sw - W - 4)
            if abs(x1 - x0) > 60:
                self.fly = {"x0": x0, "x1": x1, "t0": now,
                            "dur": max(2.5, abs(x1 - x0) / 90.0),
                            "dir": 1 if x1 > x0 else -1}
            self.next_fly = now + random.uniform(180, 420)
        if self.fly:
            t = (now - self.fly["t0"]) / self.fly["dur"]
            if t >= 1.0:
                self.win_pos = (self.fly["x1"], self.win_pos[1])
                move_window(self.hwnd, *self.win_pos)
                self.fly = None
            else:
                ease = t * t * (3 - 2 * t)        # 平滑起步、平滑停住
                x = self.fly["x0"] + (self.fly["x1"] - self.fly["x0"]) * ease
                self.win_pos = (x, self.win_pos[1])
                move_window(self.hwnd, x, self.win_pos[1])

        # 随机小动作：发呆（坐得久一点）、啃面包、打哈欠、得意
        if self.pose and now > self.pose_until:
            self.pose = None
        if (not self.pose and not self.fly and not self.input_active
                and not self.thinking and now > self.next_pose and self.pose_frames):
            name = random.choice(list(self.pose_frames))
            self.pose = name
            lo, hi = POSE_DURATIONS.get(name, POSE_DEFAULT_DURATION)   # 时长也在 persona.py 配置
            self.pose_until = now + random.uniform(lo, hi)
            if name in POSE_LINES:
                self.bubble = (wrap_text(random.choice(POSE_LINES[name]), self.font, W - 64), now + 8)
            self.next_pose = now + random.uniform(240, 480)

        # 她的回答优先级最高：一生成就立刻顶掉当前气泡，绝不让闲聊台词插在答案前面
        if not self.thinking and self.chat_reply is not None:
            reply, seconds = self.chat_reply
            self.chat_reply = None
            self.bubble = (wrap_text(reply, self.font, W - 64), now + seconds)
            self.hop_start = now
        # 其余消息（提醒/天气/日程）照常排队，等当前气泡过期再显示
        elif not self.thinking and (self.bubble is None or now > self.bubble[1]):
            try:
                item = self.messages.get_nowait()
            except queue.Empty:
                item = None
            if item and item[0] == "__退出__":
                pygame.event.post(pygame.event.Event(pygame.QUIT))
            elif item:
                self.bubble = (wrap_text(item[0], self.font, W - 64), now + item[1])
                self.hop_start = now

        # 没提醒、没在思考、没在发呆的时候，偶尔说句闲话
        if (not self.thinking and self.pose != "sit"
                and (self.bubble is None or now > self.bubble[1]) and now > self.next_idle):
            self.bubble = (wrap_text(random.choice(IDLE_LINES), self.font, W - 64), now + 7)
            self.next_idle = now + random.uniform(240, 480)

        if self.bubble and now > self.bubble[1]:
            self.bubble = None

    # ---- 画：先整个铺满透明色，再画气泡、输入框和形象 ----
    def _draw(self):
        self.screen.fill(KEY)

        bob = int(3 * math.sin(self.frame * 0.09))            # 上下浮动
        if self.pose == "sit":
            bob = int(1.2 * math.sin(self.frame * 0.05))      # 发呆时只剩呼吸般的微动
        now = time.monotonic()
        dt = now - self.hop_start
        hop = -int(8 * abs(math.sin(dt * 12))) if dt < 0.55 else 0   # 收到提醒时跳一下
        dy = bob + hop
        if self.fly:                                          # 飘行时飘得更高一点
            dy -= int(4 * math.sin(self.frame * 0.2))

        # 倾斜角：平时轻轻左右摇，飘行时朝前进方向压低身子
        if self.fly:
            t = min(1.0, (now - self.fly["t0"]) / self.fly["dur"])
            angle = self.fly["dir"] * 9 * math.sin(math.pi * t)
        else:
            angle = 2.2 * math.sin(self.frame * 0.03)

        # 气泡贴在形象头顶上方：施法中显示"施法中…"（点点会动），结束后显示真气泡
        bubble_bottom = H - self.sprite_h - 16 + dy
        if self.thinking:
            dots = "…" * (1 + (self.frame // 15) % 3)
            self._draw_bubble(wrap_text(f"（施法中{dots}）", self.font, 200), bubble_bottom)
        elif self.bubble:
            self._draw_bubble(self.bubble[0], bubble_bottom)
        if self.input_active:
            self._draw_input()
        self._draw_pet(dy, angle)

    def _draw_bubble(self, lines, bottom):
        line_h = self.font.get_linesize()
        text_h = len(lines) * line_h
        y0 = max(2, bottom - text_h - 18)
        y1 = y0 + text_h + 18
        rect = pygame.Rect(20, y0, W - 40, y1 - y0)

        pygame.draw.rect(self.screen, BUBBLE_BG, rect, border_radius=10)
        pygame.draw.rect(self.screen, BUBBLE_BORDER, rect, width=2, border_radius=10)
        cx = W // 2
        pygame.draw.polygon(self.screen, BUBBLE_BG, [(cx - 10, y1 - 1), (cx + 10, y1 - 1), (cx, y1 + 12)])
        pygame.draw.line(self.screen, BUBBLE_BORDER, (cx - 10, y1 - 1), (cx, y1 + 11), 2)
        pygame.draw.line(self.screen, BUBBLE_BORDER, (cx + 10, y1 - 1), (cx, y1 + 11), 2)

        y = y0 + 9
        for line in lines:
            self.screen.blit(self.font.render(line, True, TEXT_COLOR), (34, y))
            y += line_h

    def _draw_input(self):
        rect = pygame.Rect(12, H - 34, W - 24, 24)
        pygame.draw.rect(self.screen, INPUT_BG, rect, border_radius=8)
        pygame.draw.rect(self.screen, INPUT_BORDER, rect, width=2, border_radius=8)

        if not self.input_text and not self.composition:
            hint = "说点什么吧，回车发送…（可用输入法打中文）"
            cursor = "|" if (time.monotonic() * 2) % 2 < 1 else ""
            surf = self.font.render(hint + cursor, True, INPUT_HINT)
            while surf.get_width() > rect.width - 16 and len(hint) > 1:
                hint = hint[:-1]
                surf = self.font.render(hint + cursor, True, INPUT_HINT)
            self.screen.blit(surf, (rect.x + 10, rect.y + 4))
            return

        # 已上屏的字（深色）+ 正在拼的拼音（蓝紫色带下划线，就像聊天软件）
        committed = self.input_text
        comp = self.composition
        max_w = rect.width - 20
        while committed and self.font.size(committed + comp)[0] > max_w:
            committed = committed[1:]             # 太长就丢掉最前面的字
        while comp and self.font.size(committed + comp)[0] > max_w:
            comp = comp[1:]
        x = rect.x + 10
        surf_c = self.font.render(committed, True, INPUT_TEXT)
        self.screen.blit(surf_c, (x, rect.y + 4))
        x += surf_c.get_width()
        if comp:
            surf_p = self.font.render(comp, True, INPUT_COMPOSING)
            self.screen.blit(surf_p, (x, rect.y + 4))
            pygame.draw.line(self.screen, INPUT_COMPOSING,
                             (x, rect.y + 21), (x + surf_p.get_width(), rect.y + 21), 1)
            x += surf_p.get_width()
        # 光标
        if (time.monotonic() * 2) % 2 < 1:
            pygame.draw.line(self.screen, INPUT_TEXT, (x, rect.y + 5), (x, rect.y + 19), 1)

    def _draw_pet(self, dy, angle):
        # 图片模式：飘行时换骑扫帚的 fly.png，做小动作时换对应姿态图，平时用普通形象
        if self.frames:
            frame = None
            if self.fly and self.fly_frame is not None:
                frame = self.fly_frame                # 骑扫帚飞行姿态
            elif self.pose and self.pose in self.pose_frames:
                frame = self.pose_frames[self.pose]   # 发呆/啃面包/打哈欠/得意
            else:
                idx = 0
                if len(self.frames) > 1 and self.frame_fps:
                    step = max(1, round(30 / self.frame_fps))     # 游戏跑 30 帧/秒
                    idx = (self.frame // step) % len(self.frames)
                frame = self.frames[idx]
            if abs(angle) > 0.3:
                frame = pygame.transform.rotozoom(frame, angle, 1.0)
            fw, fh = frame.get_size()
            x = max(0, W // 2 - fw // 2)
            self.screen.blit(frame, (x, H - fh - 8 + dy))

    # ---- 互动 ----
    def _show_today_schedule(self):
        events = get_events_on("今天")
        if events:
            text = SCHEDULE_PREFIX + "\n" + "\n".join(f"{e['time']}  {e['title']}" for e in events)
        else:
            text = SCHEDULE_EMPTY
        self.messages.put((text, 12))

    def _show_weather(self):
        def work():
            try:
                report = get_weather(self.city)
            except Exception as e:
                report = f"查询失败：{e}"
            self.messages.put((f"{WEATHER_PREFIX}{self.city}：\n{report}", 14))
        threading.Thread(target=work, daemon=True).start()


def run(messages, city, auto_quit_ms=None, asset_dir=None):
    """启动桌宠。messages 是队列：(要说的文本, 显示秒数)；放入 "__退出__" 会让桌宠关闭"""
    Pet(messages, city, auto_quit_ms, asset_dir).run()


if __name__ == "__main__":
    q = queue.Queue()
    q.put((GREETING, 10))
    q.put(("这是一条测试提醒：三点要去开会啦", 6))
    run(q, "南京")
