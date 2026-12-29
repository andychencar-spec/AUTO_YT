import os
import re
import json
import time
import math
import random
import asyncio
import datetime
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

TOPIC_NICHES = [
    {
        "niche": "商業心理學、認知偏誤與人類行為決策解析",
        "palette": [(18, 42, 56), (176, 122, 48)],
        "style": "rich detailed editorial illustration, dramatic cinematic lighting, warm golden and deep teal atmosphere, no text, 4k"
    },
    {
        "niche": "經典商業案例拆解、品牌逆轉勝策略與商業模式分析",
        "palette": [(16, 26, 56), (204, 156, 64)],
        "style": "modern architectural and business conceptual art, dramatic chiaroscuro lighting, deep navy and warm gold palette, no text, 4k"
    },
    {
        "niche": "人工智慧前沿趨勢、未來科技解析與改變世界的創新技術",
        "palette": [(16, 20, 48), (64, 205, 235)],
        "style": "futuristic sci-fi concept art, holographic glowing cyan and violet data streams, detailed lab environment, no text, 4k"
    },
    {
        "niche": "世界冷門歷史秘辛、真實歷史懸案與改變人類文明的關鍵轉折",
        "palette": [(44, 18, 24), (196, 142, 62)],
        "style": "dramatic historical oil painting style, cinematic museum lighting, rich dark shadows, antique gold and crimson tones, no text, 4k"
    },
    {
        "niche": "生活中的經濟學效應、賽局理論與反直覺的財富思維",
        "palette": [(14, 46, 42), (212, 175, 72)],
        "style": "surreal conceptual illustration, intricate clockwork and balance scales metaphor, emerald and gold accents, no text, 4k"
    },
    {
        "niche": "腦科學奧秘、演化生物學與令人驚訝的跨學科科學冷知識",
        "palette": [(18, 16, 38), (112, 198, 255)],
        "style": "detailed scientific visualization art, glowing bioluminescent neural networks and cosmic structures, no text, 4k"
    }
]

selected_topic = random.choice(TOPIC_NICHES)
CURRENT_NICHE = selected_topic["niche"]
PALETTE = selected_topic["palette"]
STYLE_PROMPT = selected_topic["style"]
print(f"今日隨機抽中領域：{CURRENT_NICHE}")

HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
}

TYPO_REPLACEMENTS = {
    "最大的書家": "最大的輸家",
    "這常競爭": "這場競爭",
    "孤職": "估值",
    "對手套權": "對手全",
    "好照頭": "好兆頭",
    "往不": "往往不",
}

def clean_narration_text(text: str) -> str:
    cleaned = (text or "").strip()
    for wrong, right in TYPO_REPLACEMENTS.items():
        cleaned = cleaned.replace(wrong, right)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned

def _clean_secret(name, fallback=""):
    val = os.environ.get(name, fallback) or fallback
    return val.strip().strip('"').strip("'").strip("[]").strip()

def _clean_url(url: str) -> str:
    url = (url or "").strip()
    m = re.match(r"^\[([^\]]+)\]\((https?://[^)]+)\)$", url)
    if m:
        return m.group(2).strip()
    return url.lstrip("[").split("]")[0].strip()

def build_youtube_client():
    client_id = _clean_secret("YT_CLIENT_ID")
    client_secret = _clean_secret("YT_CLIENT_SECRET")
    refresh_token = _clean_secret("YT_REFRESH_TOKEN")
    token_uri = "https://oauth2.googleapis.com/token"

    token_resp = requests.post(
        token_uri,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=30,
    )
    token_resp.raise_for_status()
    token_data = token_resp.json()

    creds = Credentials(
        token=token_data["access_token"],
        refresh_token=refresh_token,
        token_uri=token_uri,
        client_id=client_id,
        client_secret=client_secret,
    )
    creds.expiry = datetime.datetime.utcnow() + datetime.timedelta(
        seconds=int(token_data.get("expires_in", 3599))
    )
    return build("youtube", "v3", credentials=creds)

youtube = build_youtube_client()

history_file = "history.txt"
past_topics = ""
if os.path.exists(history_file):
    with open(history_file, "r", encoding="utf-8") as f:
        past_topics = f.read().strip()

client = genai.Client(api_key=_clean_secret("GEMINI_API_KEY"))

# 偵測可用生圖模型（若無則自動跳過該層）
AVAILABLE_IMAGE_MODELS = []
try:
    for m in client.models.list():
        name = (m.name or "").lower()
        if "imagen" in name or ("image" in name and "flash" in name):
            AVAILABLE_IMAGE_MODELS.append(m.name)
    print(f"偵測到可用影像模型：{AVAILABLE_IMAGE_MODELS}")
except Exception as e:
    print(f"查詢影像模型略過：{e}")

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
        "search_keywords": "2-3個具體英文圖庫檢索詞（例如: chess strategy, human brain, clock gears）",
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
        "search_keywords": "2-3個具體英文圖庫檢索詞",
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

def split_text_to_lines(text, max_chars=15):
    parts = [p.strip() for p in re.split(r"[，。！？；、：,.\!\?\;]+", text) if p.strip()]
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
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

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
    text = clean_narration_text(text)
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

def fit_and_save_image(src_path, target_w, target_h, save_path):
    with Image.open(src_path) as im:
        im.verify()
    with Image.open(src_path) as im:
        im = im.convert("RGB")
        src_w, src_h = im.size
        if src_w < 200 or src_h < 200:
            raise ValueError(f"圖片尺寸過小: {src_w}x{src_h}")
        scale = max(target_w / src_w, target_h / src_h)
        rw, rh = int(src_w * scale), int(src_h * scale)
        im = im.resize((rw, rh), Image.LANCZOS)
        left = max(0, (rw - target_w) // 2)
        top = max(0, (rh - target_h) // 2)
        im = im.crop((left, top, left + target_w, top + target_h))
        im.save(save_path, "JPEG", quality=92)

GEMINI_IMG_CACHE = {}
GEMINI_IMG_CALLS = 0
MAX_GEMINI_IMG_CALLS = 8

def fetch_gemini_image(prompt_text, is_shorts, seed, save_path):
    global GEMINI_IMG_CALLS
    if not AVAILABLE_IMAGE_MODELS or GEMINI_IMG_CALLS >= MAX_GEMINI_IMG_CALLS:
        return False
    cache_key = f"{is_shorts}:{seed % 6}"
    if cache_key in GEMINI_IMG_CACHE and os.path.exists(GEMINI_IMG_CACHE[cache_key]):
        return GEMINI_IMG_CACHE[cache_key]

    clean_p = re.sub(r"[^\w\s,.-]", "", prompt_text or "")
    full_prompt = f"{clean_p}, {STYLE_PROMPT}, no text, no watermark"
    aspect = "9:16" if is_shorts else "16:9"

    for model_name in AVAILABLE_IMAGE_MODELS[:2]:
        try:
            GEMINI_IMG_CALLS += 1
            if "imagen" in model_name.lower():
                res = client.models.generate_images(
                    model=model_name,
                    prompt=full_prompt,
                    config={"number_of_images": 1, "aspect_ratio": aspect},
                )
                imgs = getattr(res, "generated_images", None) or []
                if imgs and getattr(imgs[0], "image", None) and getattr(imgs[0].image, "image_bytes", None):
                    tmp_path = save_path + ".gem.png"
                    with open(tmp_path, "wb") as f:
                        f.write(imgs[0].image.image_bytes)
                    GEMINI_IMG_CACHE[cache_key] = tmp_path
                    return tmp_path
            else:
                res = client.models.generate_content(
                    model=model_name,
                    contents=full_prompt,
                )
                candidates = getattr(res, "candidates", None) or []
                for cand in candidates:
                    content = getattr(cand, "content", None)
                    for part in getattr(content, "parts", None) or []:
                        inline = getattr(part, "inline_data", None)
                        if inline and getattr(inline, "data", None):
                            tmp_path = save_path + ".gem.png"
                            with open(tmp_path, "wb") as f:
                                f.write(inline.data)
                            GEMINI_IMG_CACHE[cache_key] = tmp_path
                            return tmp_path
        except Exception as e:
            print(f"Gemini 生圖 ({model_name}) 略過: {e}")
    return False

def fetch_wikimedia_image(keywords, save_path):
    query = " ".join((keywords or "").split()[:2]).strip()
    if not query:
        return False
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrnamespace": "6",
        "gsrsearch": f"{query} filetype:bitmap",
        "gsrlimit": "6",
        "prop": "imageinfo",
        "iiprop": "url|size",
        "iiurlwidth": "1920",
    }
    resp = requests.get("[https://commons.wikimedia.org/w/api.php](https://commons.wikimedia.org/w/api.php)", params=params, headers=HTTP_HEADERS, timeout=15)
    resp.raise_for_status()
    pages = (resp.json().get("query") or {}).get("pages") or {}
    candidates = []
    for p in pages.values():
        infos = p.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        url = _clean_url(info.get("thumburl") or info.get("url") or "")
        w = info.get("width", 0)
        h = info.get("height", 0)
        if url and w >= 600 and h >= 400 and not url.lower().endswith(".svg"):
            candidates.append(url)
    random.shuffle(candidates)
    for url in candidates[:2]:
        r = requests.get(url, headers=HTTP_HEADERS, timeout=15)
        if r.status_code == 200 and "image" in r.headers.get("Content-Type", "") and len(r.content) > 5000:
            tmp_path = save_path + ".tmp"
            with open(tmp_path, "wb") as f:
                f.write(r.content)
            return tmp_path
    return False

def fetch_pollinations_image(prompt_text, is_shorts, seed, save_path):
    req_w, req_h = (1080, 1920) if is_shorts else (1920, 1080)
    clean_p = re.sub(r"[^\w\s,.-]", "", prompt_text or "")
    short_prompt = " ".join(clean_p.split()[:14])
    encoded = urllib.parse.quote(f"{short_prompt}, {STYLE_PROMPT}")

    urls = [
        f"[https://image.pollinations.ai/prompt/](https://image.pollinations.ai/prompt/){encoded}?width={req_w}&height={req_h}&seed={seed}&nologo=true",
        f"[https://image.pollinations.ai/prompt/](https://image.pollinations.ai/prompt/){encoded}?width={req_w}&height={req_h}&seed={seed+101}&nologo=true&model=flux",
    ]
    for url in urls:
        try:
            time.sleep(1.5)
            resp = requests.get(url, headers=HTTP_HEADERS, timeout=25)
            if resp.status_code == 200 and "image" in resp.headers.get("Content-Type", "") and len(resp.content) > 5000:
                tmp_path = save_path + ".tmp"
                with open(tmp_path, "wb") as f:
                    f.write(resp.content)
                return tmp_path
        except Exception as e:
            print(f"Pollinations 端點失敗: {e}")
    return False

def fetch_picsum_seeded_image(keywords, is_shorts, seed, save_path):
    req_w, req_h = (1080, 1920) if is_shorts else (1920, 1080)
    slug = re.sub(r"[^a-z0-9]+", "-", (keywords or "scene").lower()).strip("-") or "scene"
    url = f"[https://picsum.photos/seed/](https://picsum.photos/seed/){slug}-{seed}/{req_w}/{req_h}"
    resp = requests.get(url, headers=HTTP_HEADERS, timeout=15, allow_redirects=True)
    if resp.status_code == 200 and "image" in resp.headers.get("Content-Type", "") and len(resp.content) > 5000:
        tmp_path = save_path + ".tmp"
        with open(tmp_path, "wb") as f:
            f.write(resp.content)
        return tmp_path
    return False

def build_clean_procedural_visual(target_w, target_h, seed, save_path):
    c1, c2 = PALETTE
    img = Image.new("RGB", (target_w, target_h), c1)
    draw = ImageDraw.Draw(img, "RGBA")

    for y in range(target_h):
        ratio = y / max(target_h - 1, 1)
        r = int(c1[0] * (1 - ratio) + c2[0] * ratio * 0.42)
        g = int(c1[1] * (1 - ratio) + c2[1] * ratio * 0.42)
        b = int(c1[2] * (1 - ratio) + c2[2] * ratio * 0.42)
        draw.line([(0, y), (target_w, y)], fill=(r, g, b))

    rng = random.Random(seed)
    for _ in range(9):
        cx = rng.randint(int(target_w * 0.05), int(target_w * 0.95))
        cy = rng.randint(int(target_h * 0.10), int(target_h * 0.90))
        rad = rng.randint(int(min(target_w, target_h) * 0.16), int(min(target_w, target_h) * 0.42))
        draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(c2[0], c2[1], c2[2], 28))

    for _ in range(3):
        phase = rng.uniform(0, math.tau)
        amp = rng.randint(24, 68)
        freq = rng.uniform(0.004, 0.01)
        y_base = int(target_h * rng.uniform(0.25, 0.78))
        pts = []
        for x in range(0, target_w + 24, 24):
            y = y_base + math.sin(x * freq + phase) * amp
            pts.append((x, y))
        if len(pts) >= 2:
            draw.line(pts, fill=(min(255, c2[0] + 40), min(255, c2[1] + 40), min(255, c2[2] + 40), 48), width=3)

    img.save(save_path, "JPEG", quality=92)

def download_valid_image(scene, target_w, target_h, is_shorts, seed, save_path):
    keywords = scene.get("search_keywords", "")
    prompt_text = scene.get("image_prompt", "")

    sources = [
        ("Gemini", lambda: fetch_gemini_image(prompt_text, is_shorts, seed, save_path)),
        ("Wikimedia", lambda: fetch_wikimedia_image(keywords, save_path)),
        ("Pollinations", lambda: fetch_pollinations_image(prompt_text, is_shorts, seed, save_path)),
        ("Picsum", lambda: fetch_picsum_seeded_image(keywords, is_shorts, seed, save_path)),
    ]

    for source_name, fetcher in sources:
        try:
            tmp_path = fetcher()
            if tmp_path:
                fit_and_save_image(tmp_path, target_w, target_h, save_path)
                if tmp_path.endswith(".tmp") and os.path.exists(tmp_path):
                    os.remove(tmp_path)
                print(f"【成功】{source_name} 影像就緒 (seed={seed})")
                return
        except Exception as e:
            for suffix in (".tmp", ".gem.png"):
                p = save_path + suffix
                if os.path.exists(p) and p not in GEMINI_IMG_CACHE.values():
                    try:
                        os.remove(p)
                    except OSError:
                        pass
            print(f"【略過】{source_name}: {e}")

    print("【保底】使用無字幾何光影底圖")
    build_clean_procedural_visual(target_w, target_h, seed, save_path)

def create_cinema_overlay(width, height, is_shorts, out_path):
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    top_h = int(height * 0.12)
    for y in range(top_h):
        alpha = int(95 * (1.0 - y / max(top_h, 1)))
        draw.line([(0, y), (width, y)], fill=(5, 8, 15, alpha))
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
        clip = base_clip.resize(
            lambda t: (1.0 / overscan) + (1.0 - 1.0 / overscan) * min(1.0, max(0.0, t / safe_dur))
        ).crop(x_center=base_w / 2.0, y_center=base_h / 2.0, width=width, height=height)
    elif motion_mode == 1:
        clip = base_clip.resize(
            lambda t: 1.0 - (1.0 - 1.0 / overscan) * min(1.0, max(0.0, t / safe_dur))
        ).crop(x_center=base_w / 2.0, y_center=base_h / 2.0, width=width, height=height)
    elif motion_mode == 2:
        clip = base_clip.fl(lambda gf, t: _pan_frame(gf, t, to_right=True))
    else:
        clip = base_clip.fl(lambda gf, t: _pan_frame(gf, t, to_right=False))

    return clip.set_audio(voice_clip)

def build_and_upload(mode_name, video_data, is_shorts):
    global youtube
    print(f"=== 開始製作 [{mode_name}]：{video_data['title']} ===")
    width, height = (1080, 1920) if is_shorts else (1920, 1080)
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
        download_valid_image(scene, width, height, is_shorts, idx + seed_offset, img_path)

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
        fps=30,
        codec="libx264",
        audio_codec="aac",
        bitrate="8000k",
        preset="veryfast",
        threads=4
    )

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
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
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

    last_err = None
    for attempt in range(3):
        try:
            media = MediaFileUpload(final_mp4, chunksize=-1, resumable=True)
            res = youtube.videos().insert(part="snippet,status", body=request_body, media_body=media).execute()
            print(f"=== [{mode_name}] 上傳成功！影片 ID: {res['id']} ===")
            return res["id"]
        except Exception as e:
            last_err = e
            print(f"第 {attempt+1} 次上傳失敗，重新整理權杖後重試... ({e})")
            youtube = build_youtube_client()
            time.sleep(5)
    raise last_err

long_id = build_and_upload("long", all_data["long_video"], is_shorts=False)
yt_watch = _clean_url("[https://www.youtube.com/watch?v=](https://www.youtube.com/watch?v=)")
all_data["shorts_video"]["description"] += f"\n\n完整版深度解析請看：{yt_watch}{long_id}"
build_and_upload("shorts", all_data["shorts_video"], is_shorts=True)

with open(history_file, "a", encoding="utf-8") as f:
    f.write(f"- {all_data['topic_summary']}\n")

print("DONE!")
