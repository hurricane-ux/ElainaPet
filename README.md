# 伊蕾娜桌宠 · 使用说明

一只住在屏幕右下角的小魔女桌宠：每天定时播报天气和日程，可以打字聊天，还会发呆、啃面包、骑扫帚飞来飞去。

**换图片、改台词，就能变成你自己的角色。**

---

## 一、快速开始（3 步）

1. **安装 Python 3**：去 https://www.python.org/downloads/ 下载安装。
   安装时**务必勾选 "Add Python to PATH"**（否则双击启动会提示找不到 Python）。
2. **双击 `start_pet.bat`**：第一次运行会自动安装依赖（等 1~2 分钟），然后桌宠就出现在右下角了。
3. 之后每次想用，再双击 `start_pet.bat` 即可。

> 天气播报和日程提醒**不用填任何 Key 就能用**；想让桌宠会聊天，继续看第三节。

---

## 二、换成你自己的形象

所有图片都在 **`pet_assets` 文件夹**里，把你的图片放进去、按下面的名字命名即可（推荐透明背景 PNG）：

| 文件名 | 作用 | 必需？ |
|---|---|---|
| `pet.png` | 平时的样子 | **必需** |
| `fly.png` | 飞行时的样子 | 可选 |
| `sit.png` | 坐下发呆 | 可选 |
| `eat.png` | 吃东西 | 可选 |
| `yawn.png` | 打哈欠 | 可选 |
| `smug.png` | 被夸时得意 | 可选 |

- 只放一张 `pet.png` 也能跑，其他动作自动消失。
- 想要动画：放 `idle_1.png`、`idle_2.png`...（会按顺序循环播放），或一个透明背景 GIF（自动拆帧）。
- 图片高度程序会自动缩放到约 190 像素，方图、长图都可以。
- **做图小技巧**：原图最好是纯色背景（白底即可），抠图工具很多；AI 生图时提示词写"纯透明背景，无背景元素、无阴影、无文字"，生成后再抠一次图最干净。

---

## 三、填写 API Key（解锁聊天功能）

1. 打开 https://platform.deepseek.com 注册并登录。
2. 左侧菜单 **API keys** → 创建 API key → 复制。
3. 打开本文件夹里的 **`env.py`**，把 Key 粘贴到 `DeepSeek_API_key = ""` 的引号中间，保存。
4. 重新启动桌宠，左键戳她就能打字聊天了。输入框**直接用系统输入法打中文**（微软拼音/搜狗都行），正在拼的拼音会以蓝紫色下划线显示在输入框里，候选框贴着输入框弹出。

⚠️ **Key 等同于密码**：不要发给别人，不要截图发到网上。

---

## 四、改名字、性格、台词

打开 **`persona.py`**，里面全是中文注释，改完保存重启即可：

- `PET_NAME`：她的名字
- `LOOK` / `TEMPERAMENT`：外形和性格描述（给 AI 看的人设）
- `GREETING`：出场白
- `IDLE_LINES`：平时闲聊的台词
- `POSE_LINES`：做动作时说的话
- `PRAISE_WORDS`：包含这些词的消息会触发"得意"动作
- `DEFAULT_CITY`：没说城市时默认查哪里

改完形象和台词后，记得换掉 `pet_assets` 里对不上的姿态图，让动作和人设一致。

---

## 五、更多玩法

**开机自启**（每次开机桌宠自动出现）：
```
python reminder.py --install
```
取消自启：`python reminder.py --uninstall`

**修改提醒时间/城市**：打开 `reminder.py`，改顶部的 `MY_CITY`（城市）和 `MORNING_TIME`（每天播报时间，默认 08:00）。

**添加日程**：直接对桌宠说"明天下午3点开会"，或者终端里运行 `python memory_agent.py` 用命令管理。

**终端聊天**：`python memory_agent.py`（`/clear` 清空记忆，`/quit` 退出）。

---

## 六、文件结构

```
ElainaPet/
├─ start_pet.bat      ← 双击启动
├─ env.py             ← 填 DeepSeek API Key
├─ persona.py         ← 名字、性格、台词都在这里改
├─ reminder.py        ← 定时提醒 + 桌宠模式入口
├─ pet.py             ← 桌宠本体
├─ memory_agent.py    ← AI 聊天（DeepSeek）
├─ weather.py         ← 天气查询
├─ my_schedule.py     ← 日程管理
├─ requirements.txt   ← 依赖清单
└─ pet_assets/        ← 换形象就换这里的图片
```

运行后会自动生成几个数据文件（对话记忆 `memory.json`、日程 `schedule.json`、日志等），删掉也不影响使用，会自动重建。

---

## 七、常见问题

**双击 bat 闪退**：先确认装了 Python 并且勾选了 Add Python to PATH；也可以在文件夹里打开终端手动运行 `python reminder.py --pet` 看报错信息。

**桌宠不见了**：看任务栏右下角有没有通知；她可能骑着扫帚飘去别处了，她住屏幕最上层，不会被其他窗口挡住。

**聊天没反应/说没配置 Key**：检查 `env.py` 里的 Key 是否粘贴完整、有没有多余的引号或空格。

**提醒不弹**：Windows 设置 → 系统 → 通知，确认通知总开关是开的；桌宠模式则看她头顶的气泡。

**想上传到 GitHub**：`.gitignore` 已经配好，`env.py`（含 Key）不会被提交；别人克隆后把 `env_example.py` 复制一份重命名为 `env.py` 再填 Key 即可。
