# --- FILE: media_generator.py --- V8 Studio
"""Media Explorer: existing stock images, videos and audio-library selections."""
from accounts import track_http

import os, random, requests
from dotenv import load_dotenv           # ← Fix 1: load .env before reading keys

# Load .env FIRST — must happen before any os.getenv() calls
# On HF Spaces the env vars are already injected, so this is a no-op there
# On localhost it reads the .env file
if os.getenv('PANDA_GUEST_ONLY') != '1':
    load_dotenv()

# ══════════════════════════════════════════════════════════════
# ENV KEYS — loaded & sanitised once at module import
# Fix 2: strip() + replace('"','') removes hidden quotes/spaces
#         that appear when .env values are copy-pasted with wrapping quotes
# ══════════════════════════════════════════════════════════════
def _clean_key(name: str, default: str = "") -> str:
    """Read env var and strip hidden whitespace / accidental quotes."""
    raw = os.getenv(name, default) or default
    return raw.strip().replace('"', "").replace("'", "")

_UNSPLASH_KEY = _clean_key("UNSPLASH_ACCESS_KEY")
_PEXELS_KEY = _clean_key("PEXELS_API_KEY")


def _unsplash_image(prompt: str) -> dict:
    """
    Unsplash fallback — returns a direct HTTPS image URL.
    Returns {"_us_error": "...", "details": "..."} on failure (never raises).
    """
    if not _UNSPLASH_KEY:
        return {"_us_error": "Unsplash key missing", "details": "UNSPLASH_ACCESS_KEY not set in .env or HF Secrets"}

    try:
        res = track_http("Unsplash", "image-discovery", requests.get,
            "https://api.unsplash.com/search/photos",
            params={"query": prompt, "per_page": 1, "orientation": "landscape"},
            headers={"Authorization": f"Client-ID {_UNSPLASH_KEY}"},
            timeout=10,
        )
        print(f"  Unsplash → HTTP {res.status_code}")

        if res.status_code == 401:
            return {"_us_error": "Unsplash 401 Unauthorized", "details": "Check UNSPLASH_ACCESS_KEY value"}
        if res.status_code != 200:
            return {"_us_error": f"Unsplash HTTP {res.status_code}", "details": res.text[:200]}

        results = res.json().get("results", [])
        if not results:
            return {"_us_error": "Unsplash: no results", "details": f"No photos found for prompt: '{prompt[:60]}'"}

        img_url = results[0]["urls"].get("full") or results[0]["urls"]["regular"]
        return {"url": img_url, "b64": None, "mime": "image/jpeg", "source": "unsplash"}

    except requests.exceptions.Timeout:
        return {"_us_error": "Unsplash timeout", "details": "Request timed out after 10s"}
    except Exception as e:
        return {"_us_error": f"Unsplash {type(e).__name__}", "details": str(e)}


def discover_image(prompt: str) -> dict:
    if not prompt or not prompt.strip():
        return {"error": "Search query is required."}
    result = _unsplash_image(prompt)
    if "_us_error" in result:
        return {"error": result["_us_error"]}
    return {**result, "type": "image", "prompt": prompt}


def discover_video(prompt: str) -> dict:
    """
    Public — called by app.py /generate-media video branch.
    Searches Pexels for HD video matching the prompt.
    Prefers HD (1280×720) over SD quality files.

    Returns:
      {type, url, thumb, source, prompt}   on success
      {error, details}                      on failure  ← structured, no crash
    """
    if not prompt or not prompt.strip():
        return {"error": "Prompt cannot be empty.", "details": ""}

    if not _PEXELS_KEY:
        return {
            "error":   "Pexels API key not configured.",
            "details": "PEXELS_API_KEY not set in .env or HF Secrets. Get a free key at pexels.com/api/",
        }

    try:
        print(f"  Pexels → searching '{prompt[:50]}'")
        res = track_http("Pexels", "video-discovery", requests.get,
            "https://api.pexels.com/videos/search",
            params={"query": prompt, "per_page": 3, "size": "medium"},
            headers={"Authorization": _PEXELS_KEY},
            timeout=10,
        )
        print(f"  Pexels → HTTP {res.status_code}")

        if res.status_code == 401:
            return {
                "error":   "Pexels 401 Unauthorized.",
                "details": "Check PEXELS_API_KEY — it may be incorrect or expired.",
            }
        if res.status_code == 403:
            return {
                "error":   "Pexels 403 Forbidden.",
                "details": "API key does not have video search access.",
            }
        if res.status_code != 200:
            return {
                "error":   f"Pexels API error: HTTP {res.status_code}",
                "details": res.text[:300],
            }

        videos = res.json().get("videos", [])
        if not videos:
            return {
                "error":   "No videos found for this prompt.",
                "details": f"Try broader keywords. Searched: '{prompt[:60]}'",
            }

        video  = videos[0]
        files  = video.get("video_files", [])
        if not files:
            return {"error": "Pexels video has no downloadable files.", "details": ""}

        hd     = [f for f in files if f.get("quality") == "hd"]
        sd     = [f for f in files if f.get("quality") == "sd"]
        chosen = (hd or sd or files)[0]

        print(f"  ✅ Video via Pexels: quality={chosen.get('quality','?')}")
        return {
            "type":   "video",
            "url":    chosen["link"],
            "thumb":  video.get("image", ""),
            "source": "pexels",
            "prompt": prompt,
        }

    except requests.exceptions.Timeout:
        return {"error": "Pexels request timed out.", "details": "Try again — Pexels was slow to respond."}
    except Exception as e:
        return {"error": f"Video search failed: {type(e).__name__}", "details": str(e)}


# ══════════════════════════════════════════════════════════════
# AUDIO ENGINE — CDN Library
# SoundHelix royalty-free MP3s · CORS: * · zero API key
# 9 categories · 18 tracks · keyword → category routing
# ══════════════════════════════════════════════════════════════

_CDN_TRACKS = {
    "happy": [
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-1.mp3", "title": "Upbeat Sunshine"},
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-2.mp3", "title": "Cheerful Bounce"},
    ],
    "lofi": [
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-3.mp3", "title": "Late Night Lofi"},
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-4.mp3", "title": "Study Lofi Vibes"},
    ],
    "cinematic": [
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-5.mp3", "title": "Cinematic Journey"},
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-6.mp3", "title": "Epic Trailer Score"},
    ],
    "nature": [
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-7.mp3", "title": "Forest Morning"},
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-8.mp3", "title": "Ocean Breeze"},
    ],
    "techno": [
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-9.mp3", "title": "Electronic Pulse"},
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-10.mp3", "title": "Synthwave Drive"},
    ],
    "meditation": [
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-11.mp3", "title": "Calm Meditation"},
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-12.mp3", "title": "Mindful Breathing"},
    ],
    "epic": [
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-13.mp3", "title": "Epic Battle Theme"},
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-14.mp3", "title": "Heroic Rise"},
    ],
    "jazz": [
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-15.mp3", "title": "Smooth Jazz Evening"},
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-16.mp3", "title": "Cafe Jazz"},
    ],
    "ambient": [                               # default / fallback
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-1.mp3", "title": "Panda Ambient — Bamboo Dreams"},
        {"url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-2.mp3", "title": "Panda Ambient — Forest Calm"},
    ],
}

# keyword lists → category  (first match wins, order matters)
_KEYWORD_MAP = [
    (["happy","fun","joy","upbeat","cheerful","positive","dance","party"],   "happy"),
    (["lofi","lo-fi","study","focus","chill","relax","coffee","calm study"], "lofi"),
    (["cinematic","film","movie","trailer","dramatic","emotional","story"],  "cinematic"),
    (["nature","forest","rain","ocean","birds","water","trees","outdoor"],   "nature"),
    (["techno","electronic","edm","synth","beat","club","rave","cyber"],     "techno"),
    (["meditation","meditate","yoga","breathe","mindful","peace","zen"],     "meditation"),
    (["epic","battle","war","hero","power","action","intense","thunder"],    "epic"),
    (["jazz","blues","swing","saxophone","piano","smooth","cafe","night"],   "jazz"),
]


def discover_audio(prompt: str) -> dict:
    """
    Public — called by app.py /generate-media audio branch.

    Instant — no network call, no API key, no latency.
    Keyword routing: prompt → category → random.choice(tracks)
    Falls back to 'ambient' (Panda default) if no keyword matches.

    Returns:
      {type, url, title, category, source, prompt}
    """
    if not prompt or not prompt.strip():
        return {"error": "Prompt cannot be empty."}

    q        = prompt.lower()
    category = "ambient"
    for keywords, cat in _KEYWORD_MAP:
        if any(kw in q for kw in keywords):
            category = cat
            break

    tracks = _CDN_TRACKS.get(category, _CDN_TRACKS["ambient"])
    track  = random.choice(tracks)

    print(f"  ✅ CDN Audio: category='{category}' → '{track['title']}'")
    return {
        "type":     "audio",
        "url":      track["url"],
        "title":    track["title"],
        "category": category,
        "source":   "cdn",
        "prompt":   prompt,
    }


# ══════════════════════════════════════════════════════════════
# DISPATCHER — single entry-point (optional convenience)
# app.py can call this OR call each function directly
# ══════════════════════════════════════════════════════════════
def discover_media(media_type: str, query: str) -> dict:
    """Return existing media with explicit provenance; never claim generation."""
    if not isinstance(query, str) or not query.strip():
        return {"error": "Search query is required."}
    handlers = {"image": discover_image, "video": discover_video, "audio": discover_audio}
    if media_type not in handlers:
        return {"error": "Unsupported media type."}
    result = handlers[media_type](query.strip())
    if "error" in result:
        return {"error": result["error"]}
    return {**result, "mode": "discovery", "generated": False}
