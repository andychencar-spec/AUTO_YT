import os
import json
import asyncio
import urllib.parse
import requests
import edge_tts
from google import genai
from moviepy.editor import (
    ImageClip, AudioFileClip, CompositeAudioClip,
    concatenate_videoclips, afx
)
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

STYLE_PROMPT = "minimalist editorial illustration, dark moody atmosphere, subtle golden and cyan rim lighting, clean vector aesthetic, 8k, no text"

# 1. 讀取歷史主題避免重複
history_file = "history.txt"
past_topics = ""
if os.path.exists(history_file):
    with open(history_file, "r", encoding="utf-8") as f:
        past_topics = f.read().strip()

# 2. 初始化 Gemini 並自動挑選可用模型生成雙腳本
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

prompt = f"""
你是一位專業的知識型 YouTube 頻道編劇（專攻商業心理學、認知偏誤與人類行為深度解析）。
請針對同一個全新主題，同時規劃「1支完整長影片（約3分鐘）」與「1支精華導流 Shorts（約45秒）」。

【絕對禁止重複以下已經拍攝過的主題】：
{past_topics if past_topics else "目前無歷史紀錄"}

請嚴格輸出合法的 JSON 格式，不要包含 ```json 標記，結構如下：
{{
  "topic_summary": "一句話主題摘要（用於寫入歷史紀錄）",
  "long_video": {{
    "title": "吸引人深度點擊的繁體中文長影片標題",
    "description": "完整長影片的重點摘要與相關標籤",
    "scenes": [
      {{
        "narration": "長影片這一幕的純口語旁白（約2-3句，共需15-16幕以達3分鐘左右）",
        "image_prompt": "描述這一幕畫面的具體英文視覺場景（純英文，不含文字）"
      }}
    ]
  }},
  "shorts_video": {{
    "title": "極具反常識鉤子的短影音標題 #Shorts",
    "description": "短影音簡介（結尾加上：想看完整深度解析，請點擊頻道最新長影片！）",
    "scenes": [
      {{
        "narration": "短影音這一幕的緊湊口語旁白（約1-2句，共需6幕以達45秒左右，最後一幕引導觀看完整版）",
        "image_prompt": "描述這一幕畫面的具體英文視覺場景（純英文，不含文字）"
      }}
    ]
  }}
}}
"""

# 自動篩選支援文字生成的新版免費模型，跳過已停用版本並自動輪詢直到成功
candidate_models = [
    m.name for m in client.models.list()
    if "flash" in m.name.lower()
    and "2.5" not in m.name
    and "2.0" not in m.name
    and "image" not in m.name.lower()
    and "audio" not in m.name.lower()
]
candidate_models += ["gemini-3.1-flash-lite-preview", "gemini-3-flash-preview", "gemini-flash-latest"]

response = None
for model_name in candidate_models:
    try:
        print(f"嘗試使用模型：{model_name}")
        response = client.models.generate_content(model=model_name, contents=prompt)
        print(f"成功使用模型：{model_name}")
        break
    except Exception as e:
        print(f"模型 {model_name} 無法使用，切換下一個... ({e})")

if response is None:
    raise RuntimeError("所有免費 Gemini 模型皆無法呼叫，請檢查 GEMINI_API_KEY 權限。")

raw_json = response.text.strip().removeprefix("```json").removesuffix("```").strip()
all_data = json.loads(raw_json)

# 3. 語音合成與精準字幕時間軸函式
async def tts_with_subs(text, audio_path, srt_path):
    communicate = edge_tts.Communicate(text, "zh-TW-YunJheNeural", rate="+5%")
    submaker = edge_tts.SubMaker()
    with open(audio_path, "wb") as file:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                file.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                submaker.create_sub((chunk["offset"], chunk["duration"]), chunk["text"])
    with open(srt_path, "w", encoding="utf-8") as f:
        f.write(submaker.generate_subs())

def parse_srt_time(t_str):
    h, m, s_ms = t_str.split(":")
    s, ms = s_ms.split(",")
    return int(h)*3600 + int(m)*60 + int(s) + int(ms)/1000.0

def format_srt_time(seconds):
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int(round((seconds - int(seconds)) * 1000))
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

# 4. 建立 YouTube API 連線
creds = Credentials(
    token=None,
    refresh_token=os.environ["YT_REFRESH_TOKEN"],
    token_uri="[https://oauth2.googleapis.com/token](https://oauth2.googleapis.com/token)",
    client_id=os.environ["YT_CLIENT_ID"],
    client_secret=os.environ["YT_CLIENT_SECRET"]
)
youtube = build("youtube", "v3", credentials=creds)

# 5. 核心產片與上傳函式
def build_and_upload(mode_name, video_data, is_shorts):
