import requests

WEATHER_TEXT = {
    0: "晴",
    1: "大部晴朗",
    2: "多云",
    3: "阴",
    45: "有雾",
    48: "雾凇",
    51: "毛毛雨",
    53: "毛毛雨",
    55: "毛毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    80: "阵雨",
    81: "阵雨",
    82: "强阵雨",
    95: "雷暴",
}

RAIN_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82}   # 降水类 weather_code（备用参考）
SNOW_CODES = {71, 73, 75, 77, 85, 86}


def get_weather_data(city):
    """
    查询城市今天的"原始天气数据"，返回字典（数字本身，不带任何建议文案）
    给 AI 用的入口：AI 拿到数字后自己解读、自己给建议
    查不到城市时返回 None
    """
    # 1. 城市名 → 经纬度
    geo_response = requests.get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": city, "count": 1, "language": "zh", "format": "json"},
        timeout=10,
    )
    geo_response.raise_for_status()
    results = geo_response.json().get("results", [])

    if not results:
        return None

    place = results[0]
    latitude = place["latitude"]
    longitude = place["longitude"]

    # 2. 经纬度 → 天气
    weather_response = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,apparent_temperature,weather_code",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "auto",
            "forecast_days": 1,
        },
        timeout=10,
    )
    weather_response.raise_for_status()
    data = weather_response.json()

    current = data["current"]
    daily = data["daily"]

    return {
        "city": place["name"],
        "weather": WEATHER_TEXT.get(current["weather_code"], "未知天气"),
        "temperature": current["temperature_2m"],
        "apparent_temperature": current["apparent_temperature"],
        "today_low": daily["temperature_2m_min"][0],
        "today_high": daily["temperature_2m_max"][0],
        "rain_probability": daily["precipitation_probability_max"][0],
    }


def get_weather(city):
    """
    排好版的一句话天气（直接展示用：定时通知、桌宠右键查询）
    聊天走的是 get_weather_data——数据交给 AI，让它自己组织语言
    """
    w = get_weather_data(city)
    if w is None:
        return f"没有找到城市：{city}"

    code_text = w["weather"]
    low, high = w["today_low"], w["today_high"]
    rain_probability = w["rain_probability"]

    # 从天气现象代码反查晴雨雪，生成穿衣建议（直接展示的模板用）
    suggestions = []
    if code_text in ("毛毛雨", "小雨", "中雨", "大雨", "阵雨", "强阵雨", "雷暴") or rain_probability >= 50:
        suggestions.append("可能下雨，记得带伞。")
    if code_text in ("小雪", "中雪", "大雪", "雾凇"):
        suggestions.append("可能下雪，注意保暖和路面湿滑。")
    if low <= 10:
        suggestions.append("早晚较冷，建议加厚外套。")
    elif low <= 18:
        suggestions.append("早晚有凉意，建议带一件薄外套。")
    if high - low >= 8:
        suggestions.append("昼夜温差较大，适合分层穿衣。")

    if not suggestions:
        suggestions.append("天气较平稳，按日常穿着即可。")

    return (
        f"{w['city']}：{code_text}，当前 {w['temperature']}°C，"
        f"体感 {w['apparent_temperature']}°C，今日 {low}～{high}°C，"
        f"降水概率 {rain_probability}%。\n"
        f"提醒：{' '.join(suggestions)}"
    )