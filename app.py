"""
Aplikasi Text-to-Speech (TTS) — Flask + edge-tts (suara neural Microsoft)

Fitur:
- Dropdown bahasa (default Bahasa Indonesia; juga Jawa, Sunda, English)
- Karakter suara Pria / Wanita + tipe suara sesuai jenis kelamin
- Pilihan emosi / vibe (ceria, sedih, puitis, dll.)
- Narasi tanpa batas karakter: teks dipecah per kalimat lalu digabung,
  dengan parameter suara yang SAMA di setiap potongan → suara stabil sampai akhir
- Hasil berupa file MP3 yang bisa diunduh ke penyimpanan internal

Jalankan:
    pip install -r requirements.txt
    python app.py
Lalu buka http://localhost:5000 (atau http://IP-komputer:5000 dari HP di Wi-Fi yang sama)
"""

import asyncio
import io
import os
import re
import threading
import time
import uuid
from datetime import datetime

from flask import Flask, jsonify, render_template, request, send_file, abort

import edge_tts

app = Flask(__name__)
app.json.sort_keys = False  # pertahankan urutan pilihan seperti di bawah

# ---------------------------------------------------------------------------
# 1. DATA PILIHAN
# ---------------------------------------------------------------------------

# Bahasa → suara neural pria & wanita
LANGUAGES = {
    "id-ID": {"label": "Bahasa Indonesia", "pria": "id-ID-ArdiNeural",  "wanita": "id-ID-GadisNeural"},
    "jv-ID": {"label": "Bahasa Jawa",      "pria": "jv-ID-DimasNeural", "wanita": "jv-ID-SitiNeural"},
    "su-ID": {"label": "Bahasa Sunda",     "pria": "su-ID-JajangNeural","wanita": "su-ID-TutiNeural"},
    "en-US": {"label": "English (US)",     "pria": "en-US-GuyNeural",   "wanita": "en-US-JennyNeural"},
}

# Tipe suara sesuai jenis kelamin (geseran nada & kecepatan dasar)
VOICE_TYPES = {
    "pria": {
        "bariton":  {"label": "Bariton (berat & dalam)",      "pitch": -12, "rate": -6},
        "normal":   {"label": "Normal (natural)",             "pitch": 0,   "rate": 0},
        "tenor":    {"label": "Tenor (ringan & jernih)",      "pitch": 8,   "rate": 2},
        "bapak":    {"label": "Bapak / Dewasa (wibawa)",      "pitch": -7,  "rate": -10},
        "remaja":   {"label": "Remaja Pria (muda)",           "pitch": 12,  "rate": 6},
    },
    "wanita": {
        "alto":     {"label": "Alto (hangat & rendah)",       "pitch": -8,  "rate": -4},
        "normal":   {"label": "Normal (natural)",             "pitch": 0,   "rate": 0},
        "sopran":   {"label": "Sopran (tinggi & jernih)",     "pitch": 10,  "rate": 2},
        "ibu":      {"label": "Ibu / Dewasa (lembut)",        "pitch": -4,  "rate": -10},
        "remaja":   {"label": "Remaja Putri (muda)",          "pitch": 14,  "rate": 6},
    },
}

# Emosi / vibe → penyesuaian prosodi (ditambahkan ke tipe suara)
# pitch dalam Hz, rate & volume dalam persen
EMOTIONS = {
    "netral":    {"label": "😐 Netral",              "pitch": 0,   "rate": 0,   "volume": 0},
    "ceria":     {"label": "😄 Ceria",               "pitch": 15,  "rate": 10,  "volume": 10},
    "sedih":     {"label": "😢 Sedih",               "pitch": -12, "rate": -22, "volume": -15},
    "puitis":    {"label": "🌙 Puitis",              "pitch": -4,  "rate": -18, "volume": -5},
    "semangat":  {"label": "🔥 Semangat",            "pitch": 10,  "rate": 15,  "volume": 15},
    "tenang":    {"label": "🍃 Tenang / Menenangkan", "pitch": -6,  "rate": -12, "volume": -8},
    "serius":    {"label": "🎙️ Serius / Berita",     "pitch": -3,  "rate": -3,  "volume": 5},
    "misterius": {"label": "🕯️ Misterius",           "pitch": -14, "rate": -15, "volume": -10},
}

# ---------------------------------------------------------------------------
# 2. PEMECAH TEKS (agar narasi tanpa batas tetap stabil)
# ---------------------------------------------------------------------------

MAX_CHUNK = 1500  # karakter per potongan (aman untuk layanan TTS)


def normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_text(text: str, max_len: int = MAX_CHUNK) -> list[str]:
    """Pecah teks per paragraf → kalimat → kata, tanpa memotong kalimat di tengah."""
    chunks, current = [], ""

    def push(piece: str):
        nonlocal current
        if len(current) + len(piece) + 1 <= max_len:
            current = f"{current} {piece}".strip() if current else piece
        else:
            if current:
                chunks.append(current)
            current = piece

    for para in text.split("\n"):
        para = para.strip()
        if not para:
            continue
        sentences = re.split(r"(?<=[.!?…;:])\s+", para)
        for s in sentences:
            if len(s) <= max_len:
                push(s)
            else:  # kalimat super panjang → pecah per kata
                words, buf = s.split(" "), ""
                for w in words:
                    if len(buf) + len(w) + 1 > max_len:
                        push(buf)
                        buf = w
                    else:
                        buf = f"{buf} {w}".strip()
                if buf:
                    push(buf)
    if current:
        chunks.append(current)
    return chunks


# ---------------------------------------------------------------------------
# 3. PROSODI
# ---------------------------------------------------------------------------

def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def build_prosody(gender: str, vtype: str, emotion: str, speed: int):
    t = VOICE_TYPES[gender][vtype]
    e = EMOTIONS[emotion]
    pitch = clamp(t["pitch"] + e["pitch"], -40, 40)
    rate = clamp(t["rate"] + e["rate"] + speed, -60, 80)
    volume = clamp(e["volume"], -50, 50)
    return f"{rate:+d}%", f"{pitch:+d}Hz", f"{volume:+d}%"


# ---------------------------------------------------------------------------
# 4. MESIN SINTESIS (bisa diganti untuk pengujian offline)
# ---------------------------------------------------------------------------

async def _edge_synth(text, voice, rate, pitch, volume) -> bytes:
    com = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, volume=volume)
    buf = bytearray()
    async for chunk in com.stream():
        if chunk["type"] == "audio":
            buf.extend(chunk["data"])
    return bytes(buf)


def synthesize_chunk(text, voice, rate, pitch, volume, retries=3) -> bytes:
    last_err = None
    for attempt in range(retries):
        try:
            data = asyncio.run(_edge_synth(text, voice, rate, pitch, volume))
            if data:
                return data
            raise RuntimeError("Audio kosong dari layanan TTS")
        except Exception as err:  # coba lagi agar stabil
            last_err = err
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Gagal membuat suara: {last_err}")


# ---------------------------------------------------------------------------
# 5. PEKERJAAN LATAR BELAKANG (progres untuk teks panjang)
# ---------------------------------------------------------------------------

JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()


def run_job(job_id, chunks, voice, rate, pitch, volume):
    job = JOBS[job_id]
    audio = io.BytesIO()
    try:
        for i, part in enumerate(chunks, 1):
            # Parameter SAMA untuk setiap potongan → karakter suara stabil
            audio.write(synthesize_chunk(part, voice, rate, pitch, volume))
            job["done"] = i
        job["audio"] = audio.getvalue()
        job["status"] = "selesai"
    except Exception as err:
        job["status"] = "gagal"
        job["error"] = str(err)


def cleanup_jobs(max_age=3600):
    now = time.time()
    with JOBS_LOCK:
        for jid in [k for k, v in JOBS.items() if now - v["created"] > max_age]:
            JOBS.pop(jid, None)


# ---------------------------------------------------------------------------
# 6. ROUTES
# ---------------------------------------------------------------------------

@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/options")
def options():
    return jsonify({
        "languages": {k: v["label"] for k, v in LANGUAGES.items()},
        "voice_types": {g: {k: v["label"] for k, v in t.items()} for g, t in VOICE_TYPES.items()},
        "emotions": {k: v["label"] for k, v in EMOTIONS.items()},
    })


@app.post("/api/tts")
def start_tts():
    cleanup_jobs()
    d = request.get_json(force=True, silent=True) or {}
    text = normalize_text(str(d.get("text", "")))
    lang = d.get("language", "id-ID")
    gender = d.get("gender", "wanita")
    vtype = d.get("voice_type", "normal")
    emotion = d.get("emotion", "netral")
    try:
        speed = int(d.get("speed", 0))
    except (TypeError, ValueError):
        speed = 0

    if not text:
        return jsonify(error="Narasi masih kosong."), 400
    if lang not in LANGUAGES or gender not in ("pria", "wanita"):
        return jsonify(error="Bahasa atau karakter suara tidak valid."), 400
    if vtype not in VOICE_TYPES[gender]:
        vtype = "normal"
    if emotion not in EMOTIONS:
        emotion = "netral"

    voice = LANGUAGES[lang][gender]
    rate, pitch, volume = build_prosody(gender, vtype, emotion, clamp(speed, -50, 50))
    chunks = split_text(text)

    job_id = uuid.uuid4().hex
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    JOBS[job_id] = {
        "status": "proses", "done": 0, "total": len(chunks), "created": time.time(),
        "filename": f"TTS_{gender}_{vtype}_{emotion}_{stamp}.mp3",
        "audio": None, "error": None,
    }
    threading.Thread(target=run_job, args=(job_id, chunks, voice, rate, pitch, volume),
                     daemon=True).start()
    return jsonify(job_id=job_id, total=len(chunks), chars=len(text))


@app.get("/api/progress/<job_id>")
def progress(job_id):
    job = JOBS.get(job_id) or abort(404)
    return jsonify(status=job["status"], done=job["done"], total=job["total"],
                   error=job["error"], filename=job["filename"])


@app.get("/api/audio/<job_id>")
def audio(job_id):
    job = JOBS.get(job_id)
    if not job or job["status"] != "selesai":
        abort(404)
    as_download = request.args.get("download") == "1"
    return send_file(io.BytesIO(job["audio"]), mimetype="audio/mpeg",
                     as_attachment=as_download, download_name=job["filename"])


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    # host 0.0.0.0 → bisa dibuka dari HP Android di jaringan Wi-Fi yang sama
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
