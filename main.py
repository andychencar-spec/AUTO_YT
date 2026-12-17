import os
import re
import json
import time
import random
import asyncio
import subprocess
import urllib.parse
import requests
import edge_tts
from gtts import gTTS
from PIL import Image, ImageDraw
from google import genai
from moviepy.editor import (
    ImageClip, AudioFileClip, CompositeAudioClip, CompositeVideoClip,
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
        "narration": "長影片這一幕的純口語旁白（約2-3句，節奏明快有起伏，共需15-16幕以達3分鐘左右）",
        "image_prompt": "具體包含鏡頭景別(close-up/wide shot)、人物動作、戲劇光影與材質細節的純英文場景描述（不含任何文字）"
      }}
    ]
  }},
  "shorts_video": {{
    "title": "極具反常識鉤子的短影音標題 #Shorts",
    "description": "短影音簡介（結尾加上：想看完整深度解析，請點擊頻道最新長影片！）",
    "scenes": [
      {{
        "narration": "短影音這一幕的緊湊口語旁白（約1-2句，開頭要有強烈懸念鉤子，共需6幕以達45秒左右，最後一幕引導觀看完整版）",
        "image_prompt": "具體包含鏡頭景別(close-up/wide shot)、人物動作、戲劇光影與材質細節的純英文場景描述（不含任何文字）"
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

# 4. 固定高度單行短句字幕切分函式
def split_text_to_lines(text, max_chars=15):
    parts = [p.strip() for p in re.split(r'[，。！？；、：,\.\!\?\;]+', text) if p.strip()]
    lines = []
    for p in parts:
        while len(p) > max_chars:
            lines.append(p[:max_chars])
            p = p[max_chars:]
        if p:
            lines.append(p)
    return lines if lines else [text]

def parse_srt_time(t_str):
    h, m, s_ms = t_str.split(":")
    s, ms = s_ms.split(",")
    return int(h)*3600 + int(m)*60 + int(s) + int(ms)/1000.0

def format_srt_time(seconds):
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int(round((seconds - int(seconds)) * 1000))
    if ms >= 1000:
        s += 1
        ms -= 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

async def try_edge_tts(text, audio_path):
    communicate = edge_tts.Communicate(text, "zh-TW-HsiaoChenNeural", rate="+7%", pitch="+1Hz")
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

# 5. 高成功率 AI 生圖（放大至 2K 並預留運鏡安全邊距）
def download_valid_image(prompt_text, target_w, target_h, is_shorts, seed, save_path):
    req_w, req_h = (720, 1280) if is_shorts else (1280, 720)
    base_host = "[https://image.pollinations.ai/prompt/](https://image.pollinations.ai/prompt/)"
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
                print(f"AI 場景圖下載成功（{target_w}x{target_h}）")
                return
        except Exception as e:
            print(f"第 {attempt+1} 次生圖未成功 ({e})，重試中...")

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

# 6. 視覺強化工具：電影暗角漸層遮罩 + 多向動態運鏡 + 進度條
def create_cinema_overlay(width, height, is_shorts, out_path):
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # 頂部微暗角
    top_h = int(height * 0.12)
    for y in range(top_h):
        alpha = int(95 * (1.0 - y / max(top_h, 1)))
        draw.line([(0, y), (width, y)], fill=(5, 8, 15, alpha))

    # 底部字幕護眼漸層遮罩（讓白字高對比清晰、增加電影質感）
    bot_h = int(height * (0.28 if is_shorts else 0.24))
    start_y = height - bot_h
    for y in range(start_y, height):
        ratio = (y - start_y) / max(bot_h, 1)
        alpha = int(175 * (ratio ** 1.3))
        draw.line([(0, y), (width, y)], fill=(5, 8, 15, alpha))

    overlay.save(out_path, "PNG")
    return out_path

def build_dynamic_scene_clip(img_path, dur, width, height, scene_idx, voice_clip):
    safe_dur = max(dur, 0.1)
    # 預先放大 1.14 倍確保平移與縮放絕不露黑邊
    overscan = 1.14
    base_w = int(width * overscan)
    base_h = int(height * overscan)
    base_clip = ImageClip(img_path).set_duration(safe_dur).resize((base_w, base_h))

    motion_mode = scene_idx % 4
    def _pan_frame(gf, t, to_right=True):
        frame = gf(t)
        fh, fw = frame.shape[:2]
        max_x = max(0, fw - width)
        max_y = max(0, fh - height)
        ratio = min(1.0, max(0.0, t / safe_dur))
        pos = ratio if to_right else (1.0 - ratio)
        x0 = int(round(max_x * pos))
        y0 = int(round(max_y * 0.5))
        return frame[y0:y0 + height, x0:x0 + width]

    if motion_mode == 0:
        # 鏡頭 1：緩慢推進特寫 (Zoom In)
        clip = base_clip.resize(
            lambda t: (1.0 / overscan) + (1.0 - 1.0 / overscan) * min(1.0, max(0.0, t / safe_dur))
        ).crop(x_center=base_w / 2.0, y_center=base_h / 2.0, width=width, height=height)
    elif motion_mode == 1:
        # 鏡頭 2：緩慢拉遠全景 (Zoom Out)
        clip = base_clip.resize(
            lambda t: 1.0 - (1.0 - 1.0 / overscan) * min(1.0, max(0.0, t / safe_dur))
        ).crop(x_center=base_w / 2.0, y_center=base_h / 2.0, width=width, height=height)
    elif motion_mode == 2:
        # 鏡頭 3：從左向右平搖 (Pan Right)
        clip = base_clip.fl(lambda gf, t: _pan_frame(gf, t, to_right=True))
    else:
        # 鏡頭 4：從右向左平搖 (Pan Left)
        clip = base_clip.fl(lambda gf, t: _pan_frame(gf, t, to_right=False))

    return clip.set_audio(voice_clip)

# 7. 建立 YouTube API 連線
import httplib2

if "https" not in httplib2.SCHEME_TO_CONNECTION and hasattr(
    httplib2, "HTTPSConnectionWithTimeout"
):
  httplib2.SCHEME_TO_CONNECTION["https"] = httplib2.HTTPSConnectionWithTimeout

creds = Credentials(
    token=None,
    refresh_token=os.environ["YT_REFRESH_TOKEN"],
    token_uri="https://oauth2.googleapis.com/token",
    client_id=os.environ["YT_CLIENT_ID"],
    client_secret=os.environ["YT_CLIENT_SECRET"],
)
youtube = build("youtube", "v3", credentials=creds)

# 8. 核心產片與上傳函式（2K 60fps + 動態運鏡 + 轉場 + 電影遮罩 + 進度條）
def build_and_upload(mode_name, video_data, is_shorts):
    print(f"=== 開始製作 [{mode_name}]：{video_data['title']} ===")
    width, height = (1440, 2560) if is_shorts else (2560, 1440)
    video_clips = []
    full_srt_lines = []
    time_offset = 0.0
    srt_index = 1
    fade_dur = 0.35

    for idx, scene in enumerate(video_data["scenes"]):
        print(f"處理第 {idx+1}/{len(video_data['scenes'])} 幕...")
        audio_path = f"{mode_name}_voice_{idx}.mp3"
        srt_path = f"{mode_name}_sub_{idx}.srt"
        img_path = f"{mode_name}_img_{idx}.jpg"

        generate_voice_and_fixed_subs(scene["narration"], audio_path, srt_path)
        voice_clip = AudioFileClip(audio_path)
        dur = voice_clip.duration

        # 轉場重疊時間補償，確保字幕與旁白完全同步不偏移
        effective_overlap = fade_dur if idx > 0 else 0.0
        clip_start_time = max(0.0, time_offset - effective_overlap)

        if os.path.exists(srt_path):
            with open(srt_path, "r", encoding="utf-8") as f:
                blocks = f.read().strip().split("\n\n")
                for b in blocks:
                    lines = b.split("\n")
                    if len(lines) >= 3 and "-->" in lines[1]:
                        start_s, end_s = lines[1].split(" --> ")
                        new_start = format_srt_time(parse_srt_time(start_s) + clip_start_time)
                        new_end = format_srt_time(parse_srt_time(end_s) + clip_start_time)
                        full_srt_lines.append(f"{srt_index}\n{new_start} --> {new_end}\n{lines[2]}\n")
                        srt_index += 1

        time_offset = clip_start_time + dur

        seed_offset = 500 if is_shorts else 100
        download_valid_image(scene["image_prompt"], width, height, is_shorts, idx + seed_offset, img_path)

        scene_clip = build_dynamic_scene_clip(img_path, dur, width, height, idx, voice_clip)
        if idx > 0 and dur > fade_dur * 2:
            scene_clip = scene_clip.crossfadein(fade_dur)

        video_clips.append(scene_clip)

    srt_file = f"{mode_name}_final.srt"
    raw_mp4 = f"{mode_name}_raw.mp4"
    final_mp4 = f"{mode_name}_output.mp4"
    overlay_png = f"{mode_name}_overlay.png"

    with open(srt_file, "w", encoding="utf-8") as f:
        f.write("\n".join(full_srt_lines))

    merged_video = concatenate_videoclips(video_clips, method="compose", padding=-fade_dur)
    total_dur = max(merged_video.duration, 0.1)

    # 疊加電影感暗角遮罩與動態時間進度條
    create_cinema_overlay(width, height, is_shorts, overlay_png)
    overlay_clip = ImageClip(overlay_png).set_duration(total_dur)

    bar_height = 10 if is_shorts else 8
    prog_bg_path = f"{mode_name}_prog_bg.png"
    prog_fg_path = f"{mode_name}_prog_fg.png"
    Image.new("RGB", (width, bar_height), (40, 45, 55)).save(prog_bg_path, "PNG")
    Image.new("RGB", (width, bar_height), (255, 200, 55)).save(prog_fg_path, "PNG")

    progress_bg = (
        ImageClip(prog_bg_path)
        .set_opacity(0.6)
        .set_duration(total_dur)
        .set_position((0, height - bar_height))
    )
    progress_fg = (
        ImageClip(prog_fg_path)
        .set_duration(total_dur)
        .resize(lambda t: (max(2, int(width * min(1.0, t / total_dur))), bar_height))
        .set_position((0, height - bar_height))
    )

    final_visual = CompositeVideoClip(
        [merged_video, overlay_clip, progress_bg, progress_fg],
        size=(width, height)
    ).set_audio(merged_video.audio)

    if os.path.exists("bgm.mp3"):
        bgm = AudioFileClip("bgm.mp3")
        bgm_looped = afx.audio_loop(bgm, duration=total_dur).volumex(0.11)
        final_audio = CompositeAudioClip([final_visual.audio, bgm_looped])
        final_visual = final_visual.set_audio(final_audio)

    final_visual.write_videofile(
        raw_mp4,
        fps=60,
        codec="libx264",
        audio_codec="aac",
        bitrate="16000k",
        preset="veryfast",
        threads=4
    )

    # 字幕精準固定在畫面正下方安全區
    font_size = 18 if is_shorts else 20
    margin_v = 55 if is_shorts else 22
    subtitle_style = (
        f"FontName=Noto Sans CJK TC,FontSize={font_size},"
        f"PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        f"BorderStyle=1,Outline=2,Shadow=1,Alignment=2,MarginV={margin_v}"
    )

    cmd = [
        "ffmpeg", "-y", "-i", raw_mp4,
        "-vf", f"subtitles={srt_file}:force_style='{subtitle_style}'",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
        "-c:a", "copy", final_mp4
    ]
    subprocess.run(cmd, check=True)

    request_body = {
        "snippet": {
            "title": video_data["title"][:100],
            "description": video_data["description"],
            "categoryId": "27"
        },
        "status": {
            "privacyStatus": "public",
            "containsSyntheticMedia": True,
            "selfDeclaredMadeForKids": False
        }
    }

    media = MediaFileUpload(final_mp4, chunksize=-1, resumable=True)
    res = youtube.videos().insert(part="snippet,status", body=request_body, media_body=media).execute()
    print(f"=== [{mode_name}] 上傳成功！影片 ID: {res['id']} ===")
    return res["id"]

# 9. 依序產出「完整長影片」與「精華 Shorts」
long_id = build_and_upload("long", all_data["long_video"], is_shorts=False)
yt_watch = "[https://www.youtube.com/watch?v=](https://www.youtube.com/watch?v=)"
all_data["shorts_video"]["description"] += f"\n\n完整版深度解析請看：{yt_watch}{long_id}"
build_and_upload("shorts", all_data["shorts_video"], is_shorts=True)

# 10. 更新歷史紀錄避免未來重複
with open(history_file, "a", encoding="utf-8") as f:
    f.write(f"- {all_data['topic_summary']}\n")

print("DONE!")
