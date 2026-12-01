import os
import re
import json
import time
import random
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

# 1. 多元知識領域庫與對應專屬視覺畫風
TOPIC_NICHES = [
    {
        "niche": "商業心理學、認知偏誤與人類行為決策解析",
        "style": "rich detailed editorial illustration, dramatic cinematic lighting, warm golden and deep teal atmosphere, intricate visual storytelling, 8k, no text"
    },
    {
        "niche": "經典商業案例拆解、品牌逆轉勝策略與商業模式分析",
        "style": "modern architectural and business conceptual art, dramatic chiaroscuro lighting, deep navy and warm gold palette, rich details, 8k, no text"
    },
    {
        "niche": "人工智慧前沿趨勢、未來科技解析與改變世界的創新技術",
        "style": "futuristic sci-fi concept art, holographic glowing cyan and violet data streams, detailed cybernetic lab environment, 8k, no text"
    },
    {
        "niche": "世界冷門歷史秘辛、真實歷史懸案與改變人類文明的關鍵轉折",
        "style": "dramatic historical oil painting style, cinematic museum lighting, rich dark shadows, antique gold and crimson tones, detailed scene, 8k, no text"
    },
    {
        "niche": "生活中的經濟學效應、賽局理論與反直覺的財富思維",
        "style": "surreal conceptual illustration, intricate clockwork and balance scales metaphor, emerald and gold accents, rich textures, 8k, no text"
    },
    {
        "niche": "腦科學奧秘、演化生物學與令人驚訝的跨學科科學冷知識",
        "style": "detailed scientific visualization art, glowing bioluminescent neural networks and cosmic structures, deep obsidian background, 8k, no text"
    }
]

selected_topic = random.choice(TOPIC_NICHES)
CURRENT_NICHE = selected_topic["niche"]
STYLE_PROMPT = selected_topic["style"]
print(f"今日隨機抽中領域：{CURRENT_NICHE}")

# 2. 讀取歷史主題避免重複
history_file = "history.txt"
past_topics = ""
if os.path.exists(history_file):
    with open(history_file, "r", encoding="utf-8") as f:
        past_topics = f.read().strip()

# 3. 初始化 Gemini 並自動挑選可用模型生成雙腳本
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

prompt = f"""
你是一位專業的知識型 YouTube 頻道編劇，本集負責的專屬主題領域為：【{CURRENT_NICHE}】。
請針對該領域挑選一個極具吸引力、反常識或發人深省的全新主題，同時規劃「1支完整長影片（約3分鐘）」與「1支精華導流 Shorts（約45秒）」。

【絕對禁止重複以下已經拍攝過的主題】：
{past_topics if past_topics else "目前無歷史紀錄"}

請嚴格輸出合法的 JSON 格式，不要包含 ```json 標記，結構如下：
{{
  "topic_summary": "一句話主題摘要（格式：[領域] 主題名稱，用於寫入歷史紀錄）",
  "long_video": {{
    "title": "吸引人深度點擊的繁體中文長影片標題",
    "description": "完整長影片的重點摘要與相關標籤",
    "scenes": [
      {{
        "narration": "長影片這一幕的純口語旁白（約2-3句，共需15-16幕以達3分鐘左右）",
        "image_prompt": "描述這一幕具體人物、物件與動作的英文視覺場景（純英文，具象豐富，不含任何文字）"
      }}
    ]
  }},
  "shorts_video": {{
    "title": "極具反常識鉤子的短影音標題 #Shorts",
    "description": "短影音簡介（結尾加上：想看完整深度解析，請點擊頻道最新長影片！）",
    "scenes": [
      {{
        "narration": "短影音這一幕的緊湊口語旁白（約1-2句，共需6幕以達45秒左右，最後一幕引導觀看完整版）",
        "image_prompt": "描述這一幕具體人物、物件與動作的英文視覺場景（純英文，具象豐富，不含任何文字）"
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

# 4. 固定高度單行短句字幕切分函式（防止字幕換行與上下亂飄）
def split_text_to_lines(text, max_chars=15):
    parts = [p.strip() for p in re.split(r'[，。！？；、：,.\!\?\;]+', text) if p.strip()]
    lines = []
    for p in parts:
        while len(p) > max_chars:
            lines.append(p[:max_chars])
            p = p[max_chars:]
        if p:
            lines.append(p)
    return lines if lines else [text]

async def try_edge_tts(text, audio_path):
    communicate = edge_tts.Communicate(text, "zh-TW-HsiaoChenNeural", rate="+5%")
    await communicate.save(audio_path)

def generate_voice_and_fixed_subs(text, audio_path, srt_path):
    success = False
    for attempt in range(2):
        try:
            asyncio.run(try_edge_tts(text, audio_path))
            if os.path.exists(audio_path) and os.path.getsize(audio_path) > 0:
                success = True
                break
        except Exception as e:
            print(f"Edge-TTS 嘗試 {attempt+1} 失敗: {e}")
            time.sleep(1)

    if not success:
        print("自動切換為備用 Google 語音引擎...")
        tts = gTTS(text=text, lang="zh-tw")
        tts.save(audio_path)

    clip = AudioFileClip(audio_path)
    total_dur = clip.duration
    clip.close()

    # 依字數比例精準分配單行短句時間軸，讓字幕永遠固定在正下方同一高度
    lines = split_text_to_lines(text, max_chars=15)
    total_chars = sum(len(l) for l in lines)
    curr_t = 0.0
    srt_blocks = []
    for i, line in enumerate(lines):
        seg_dur = total_dur * (len(line) / total_chars) if total_chars > 0 else total_dur
        start_str = format_srt_time(curr_t)
        end_str = format_srt_time(curr_t + seg_dur)
        srt_blocks.append(f"{i+1}\n{start_str} --> {end_str}\n{line}\n")
        curr_t += seg_dur

    with open(srt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(srt_blocks))

# 5. 高成功率 AI 生圖（請求標準尺寸確保秒出圖，再放大至 2K 渲染）
def download_valid_image(prompt_text, target_w, target_h, is_shorts, seed, save_path):
    req_w, req_h = (720, 1280) if is_shorts else (1280, 720)
    base_host = "https://" + "image.pollinations.ai/prompt/"
    encoded = urllib.parse.quote(f"{prompt_text}, {STYLE_PROMPT}")
    img_url = f"{base_host}{encoded}?width={req_w}&height={req_h}&seed={seed}&nologo=true"

    for attempt in range(3):
        try:
            time.sleep(1.5)
            resp = requests.get(img_url, timeout=45)
            if resp.status_code == 200 and "image" in resp.headers.get("Content-Type", ""):
                with open(save_path, "wb") as f:
                    f.write(resp.content)
                with Image.open(save_path) as im:
                    im_2k = im.convert("RGB").resize((target_w, target_h), Image.LANCZOS)
                    im_2k.save(save_path, "JPEG", quality=95)
                print(f"AI 場景圖下載成功（已無損放大至 {target_w}x{target_h}）")
                return
        except Exception as e:
            print(f"第 {attempt+1} 次生圖未成功 ({e})，重試中...")

    # 豐富版質感科技網格星空保底背景
    print("使用質感科技網格背景保底...")
    img = Image.new("RGB", (target_w, target_h), color=(14, 19, 30))
    draw = ImageDraw.Draw(img)
    step = 120
    for x in range(0, target_w, step):
        draw.line([(x, 0), (x, target_h)], fill=(25, 36, 56), width=1)
    for y in range(0, target_h, step):
        draw.line([(0, y), (target_w, y)], fill=(25, 36, 56), width=1)
    rng = random.Random(seed)
    for _ in range(90):
        px = rng.randint(0, target_w)
        py = rng.randint(0, target_h)
        pr = rng.randint(2, 6)
        draw.ellipse([px - pr, py - pr, px + pr, py + pr], fill=(70, 130, 180))
    img.save(save_path, "JPEG", quality=95)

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

# 6. 建立 YouTube API 連線
creds = Credentials(
    token=None,
    refresh_token=os.environ["YT_REFRESH_TOKEN"],
    token_uri="https://" + "[oauth2.googleapis.com/token](https://oauth2.googleapis.com/token)",
    client_id=os.environ["YT_CLIENT_ID"],
    client_secret=os.environ["YT_CLIENT_SECRET"]
)
youtube = build("youtube", "v3", credentials=creds)

# 7. 核心產片與上傳函式（2K 60fps 規格）
def build_and_upload(mode_name, video_data, is_shorts):
    print(f"=== 開始製作 [{mode_name}]：{video_data['title']} ===")
    width, height = (1440, 2560) if is_shorts else (2560, 1440)
    video_clips = []
    full_srt_lines = []
    time_offset = 0.0
    srt_index = 1

    for idx, scene in enumerate(video_data["scenes"]):
        print(f"處理第 {idx+1}/{len(video_data['scenes'])} 幕...")
        audio_path = f"{mode_name}_voice_{idx}.mp3"
        srt_path = f"{mode_name}_sub_{idx}.srt"
        img_path = f"{mode_name}_img_{idx}.jpg"

        generate_voice_and_fixed_subs(scene["narration"], audio_path, srt_path)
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
        download_valid_image(scene["image_prompt"], width, height, is_shorts, idx + seed_offset, img_path)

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

    merged_video.write_videofile(raw_mp4, fps=60, codec="libx264", audio_codec="aac", bitrate="16000k")

    # 字幕精準固定在畫面正下方安全區（不遮擋進度條、也不會上下亂飄）
    font_size = 18 if is_shorts else 20
    margin_v = 55 if is_shorts else 18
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
            "containsSyntheticMedia": True,
            "selfDeclaredMadeForKids": False
        }
    }

    media = MediaFileUpload(final_mp4, chunksize=-1, resumable=True)
    res = youtube.videos().insert(part="snippet,status", body=request_body, media_body=media).execute()
    print(f"=== [{mode_name}] 上傳成功！影片 ID: {res['id']} ===")
    return res["id"]

# 8. 依序產出「完整長影片」與「精華 Shorts」
long_id = build_and_upload("long", all_data["long_video"], is_shorts=False)
all_data["shorts_video"]["description"] += f"\n\n完整版深度解析請看：[https://www.youtube.com/watch?v=](https://www.youtube.com/watch?v=){long_id}"
build_and_upload("shorts", all_data["shorts_video"], is_shorts=True)

# 9. 更新歷史紀錄避免未來重複
with open(history_file, "a", encoding="utf-8") as f:
    f.write(f"- {all_data['topic_summary']}\n")

print("DONE!")
