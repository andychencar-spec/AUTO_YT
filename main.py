import os
import json
import time
import asyncio
import urllib.parse
import requests
import edge_tts
from gtts import gTTS
from PIL import Image, ImageDraw
from google import genai
from moviepy.editor import (
    ImageClip, AudioFileClip, CompositeAudioClip,
    concatenate_videoclips, afx
)
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

STYLE_PROMPT = "minimalist editorial illustration, dark moody atmosphere, subtle golden and cyan rim lighting, clean vector aesthetic, 8k, no text"

history_file = "history.txt"
past_topics = ""
if os.path.exists(history_file):
    with open(history_file, "r", encoding="utf-8") as f:
        past_topics = f.read().strip()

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

async def try_edge_tts(text, audio_path, srt_path):
    communicate = edge_tts.Communicate(text, "zh-TW-HsiaoChenNeural", rate="+5%")
    submaker = edge_tts.SubMaker()
    with open(audio_path, "wb") as file:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                file.write(chunk["data"])
            elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                submaker.feed(chunk)
    srt_content = submaker.get_srt() if hasattr(submaker, "get_srt") else submaker.generate_subs()
    with open(srt_path, "w", encoding="utf-8") as f:
        f.write(srt_content)

def generate_voice_and_subs(text, audio_path, srt_path):
    for attempt in range(2):
        try:
            asyncio.run(try_edge_tts(text, audio_path, srt_path))
            if os.path.exists(audio_path) and os.path.getsize(audio_path) > 0:
                return
        except Exception as e:
            print(f"Edge-TTS 嘗試 {attempt+1} 失敗: {e}")
            time.sleep(1)

    print("自動切換為備用 Google 語音引擎...")
    tts = gTTS(text=text, lang="zh-tw")
    tts.save(audio_path)
    clip = AudioFileClip(audio_path)
    dur = clip.duration
    clip.close()
    end_str = format_srt_time(dur)
    with open(srt_path, "w", encoding="utf-8") as f:
        f.write(f"1\n00:00:00,000 --> {end_str}\n{text}\n")

# 生圖三重防護：驗證圖片有效性 + 失敗自動重試 + 備用質感背景保底
def download_valid_image(prompt_text, width, height, seed, save_path):
    base_host = "https://" + "image.pollinations.ai/prompt/"
    encoded = urllib.parse.quote(f"{prompt_text}, {STYLE_PROMPT}")
    img_url = f"{base_host}{encoded}?width={width}&height={height}&seed={seed}&nologo=true"

    for attempt in range(3):
        try:
            time.sleep(2)  # 間隔 2 秒避免免費伺服器限流
            resp = requests.get(img_url, timeout=60)
            if resp.status_code == 200 and "image" in resp.headers.get("Content-Type", ""):
                with open(save_path, "wb") as f:
                    f.write(resp.content)
                # 驗證圖片是否可正常開啟並轉為標準 RGB JPG
                with Image.open(save_path) as im:
                    im.convert("RGB").save(save_path, "JPEG")
                return
        except Exception as e:
            print(f"第 {attempt+1} 次生圖未成功 ({e})，重試中...")

    # 若免費生圖伺服器暫時滿載，自動生成深色質感幾何背景保底，確保流程不中斷
    print("使用質感深色背景保底...")
    img = Image.new("RGB", (width, height), color=(18, 22, 32))
    draw = ImageDraw.Draw(img)
    for r in range(min(width, height)//2, 50, -60):
        draw.ellipse(
            [width//2 - r, height//2 - r, width//2 + r, height//2 + r],
            outline=(38, 52, 75), width=2
        )
    img.save(save_path, "JPEG")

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

creds = Credentials(
    token=None,
    refresh_token=os.environ["YT_REFRESH_TOKEN"],
    token_uri="[https://oauth2.googleapis.com/token](https://oauth2.googleapis.com/token)",
    client_id=os.environ["YT_CLIENT_ID"],
    client_secret=os.environ["YT_CLIENT_SECRET"]
)
youtube = build("youtube", "v3", credentials=creds)

def build_and_upload(mode_name, video_data, is_shorts):
    print(f"=== 開始製作 [{mode_name}]：{video_data['title']} ===")
    width, height = (1080, 1920) if is_shorts else (1920, 1080)
    video_clips = []
    full_srt_lines = []
    time_offset = 0.0
    srt_index = 1

    for idx, scene in enumerate(video_data["scenes"]):
        print(f"處理第 {idx+1}/{len(video_data['scenes'])} 幕...")
        audio_path = f"{mode_name}_voice_{idx}.mp3"
        srt_path = f"{mode_name}_sub_{idx}.srt"
        img_path = f"{mode_name}_img_{idx}.jpg"

        generate_voice_and_subs(scene["narration"], audio_path, srt_path)
        voice_clip = AudioFileClip(audio_path)
        dur = voice_clip.duration

        if os.path.exists(srt_path):
            with open(srt_path, "r", encoding="utf-8") as f:
                blocks = f.read().strip().split("\n\n")
                for b in blocks:
                    lines = b.split("\n")
                    if len(lines) >= 3 and "-->" in lines[1]:
                        start_s, end_s = lines[1].split(" --> ")
                        new_start = format_srt_time(parse_srt_time(start_s) + time_offset)
                        new_end = format_srt_time(parse_srt_time(end_s) + time_offset)
                        full_srt_lines.append(f"{srt_index}\n{new_start} --> {new_end}\n{lines[2]}\n")
                        srt_index += 1
        time_offset += dur

        seed_offset = 500 if is_shorts else 100
        download_valid_image(scene["image_prompt"], width, height, idx + seed_offset, img_path)

        img_clip = (
            ImageClip(img_path)
            .set_duration(dur)
            .resize(lambda t: 1 + 0.03 * (t / dur))
            .crop(x_center=width/2, y_center=height/2, width=width, height=height)
            .set_audio(voice_clip)
        )
        video_clips.append(img_clip)

    srt_file = f"{mode_name}_final.srt"
    raw_mp4 = f"{mode_name}_raw.mp4"
    final_mp4 = f"{mode_name}_output.mp4"

    with open(srt_file, "w", encoding="utf-8") as f:
        f.write("\n".join(full_srt_lines))

    merged_video = concatenate_videoclips(video_clips, method="compose")
    total_dur = merged_video.duration

    if os.path.exists("bgm.mp3"):
        bgm = AudioFileClip("bgm.mp3")
        bgm_looped = afx.audio_loop(bgm, duration=total_dur).volumex(0.12)
        final_audio = CompositeAudioClip([merged_video.audio, bgm_looped])
        merged_video = merged_video.set_audio(final_audio)

    merged_video.write_videofile(raw_mp4, fps=24, codec="libx264", audio_codec="aac")

    font_size = 18 if is_shorts else 22
    margin_v = 75 if is_shorts else 35
    subtitle_style = f"FontName=Noto Sans CJK TC,FontSize={font_size},PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=1,Alignment=2,MarginV={margin_v}"

    os.system(f'ffmpeg -y -i {raw_mp4} -vf "subtitles={srt_file}:force_style=\'{subtitle_style}\'" -c:a copy {final_mp4}')

    request_body = {
        "snippet": {
            "title": video_data["title"][:100],
            "description": video_data["description"],
            "categoryId": "27"
        },
        "status": {
            "privacyStatus": "private",
            "containsSyntheticMedia": True
        }
    }

    media = MediaFileUpload(final_mp4, chunksize=-1, resumable=True)
    res = youtube.videos().insert(part="snippet,status", body=request_body, media_body=media).execute()
    print(f"=== [{mode_name}] 上傳成功！影片 ID: {res['id']} ===")
    return res["id"]

long_id = build_and_upload("long", all_data["long_video"], is_shorts=False)
all_data["shorts_video"]["description"] += f"\n\n完整版深度解析請看：[https://www.youtube.com/watch?v=](https://www.youtube.com/watch?v=){long_id}"
build_and_upload("shorts", all_data["shorts_video"], is_shorts=True)

with open(history_file, "a", encoding="utf-8") as f:
    f.write(f"- {all_data['topic_summary']}\n")

print("DONE!")
