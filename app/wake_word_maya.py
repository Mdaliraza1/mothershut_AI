import pvporcupine
import pyaudio
import struct
import sounddevice as sd
import requests
import tempfile
import time
import wave
import os
import sys
import pygame
import numpy as np
import websockets
import json
import asyncio
from pathlib import Path
from dotenv import load_dotenv

# Ensure project root on path so we can import app.helpers when run from app/
_root = Path(__file__).resolve().parent.parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from app.helpers import get_time_based_greeting

load_dotenv()
PICOVOICE_ACCESS_KEY = os.getenv("PICOVOICE_ACCESS_KEY")

BACKEND_URL = "http://127.0.0.1:8000/voice"
TTS_URL = "http://127.0.0.1:8000/tts"
WS_URL = "ws://127.0.0.1:8000/ws"
TABLE_NUMBER = 1
# Set MAYA_LANGUAGE so transcription matches how you speak:
#   banglish / bengali → Bengali speech transcribed in Bengali script (default)
#   hinglish / hindi   → Hindi speech transcribed in Devanagari
SELECTED_LANGUAGE = os.getenv("MAYA_LANGUAGE", "English").strip().lower()  # english, bengali, hindi, hinglish, banglish
SAMPLE_RATE = 16000
# Keepalive: backend (Whisper + GPT + TTS) can take 60–90s; ping_timeout must exceed that.
WS_PING_INTERVAL = 20.0
WS_PING_TIMEOUT = 120.0
WS_CLOSE_TIMEOUT = 10.0
WS_RESPONSE_TIMEOUT = 120.0

# Noise gate and silence detection thresholds (base values, can be auto-tuned)
NOISE_GATE_THRESHOLD = 200  # Adjust based on your environment
SILENCE_THRESHOLD = 150  # Lower threshold for silence detection
SILENCE_DURATION = 1.0  # seconds of silence before stopping
CHUNK_DURATION = 0.1  # 100ms chunks
SLEEP_TIMEOUT = 30.0  # seconds of no speech before going to sleep

pygame.mixer.init()
pygame.mixer.music.set_volume(1.0)  # Full volume for background music

conversation_active = False
mic_muted = False
background_music_volume = 1.0  # Store original volume
current_noise_gate = NOISE_GATE_THRESHOLD
current_silence_threshold = SILENCE_THRESHOLD
last_playback_end = 0.0
PLAYBACK_COOLDOWN = 0.6  # seconds to wait after TTS playback

def log(msg):
    print(f"[CLIENT] {msg}", flush=True)

def is_speech(audio_chunk):
    """Noise gate: check if audio chunk contains speech."""
    volume = np.abs(audio_chunk).mean()
    return volume > current_noise_gate

def is_silence(audio_chunk):
    """Check if audio chunk is silence."""
    volume = np.abs(audio_chunk).mean()
    return volume < current_silence_threshold

def calibrate_noise_floor(sample_chunks=12):
    """Estimate ambient noise and tune thresholds."""
    global current_noise_gate, current_silence_threshold
    chunk_samples = int(SAMPLE_RATE * CHUNK_DURATION)
    volumes = []
    for _ in range(sample_chunks):
        chunk = sd.rec(chunk_samples, SAMPLE_RATE, 1, dtype="int16")
        sd.wait()
        volumes.append(np.abs(chunk).mean())
    if not volumes:
        return
    noise_floor = float(np.median(volumes))
    # Tune thresholds relative to ambient noise but keep minimums
    current_noise_gate = max(NOISE_GATE_THRESHOLD, int(noise_floor * 2.5))
    current_silence_threshold = max(SILENCE_THRESHOLD, int(noise_floor * 1.2))
    log(f"🔧 Calibrated thresholds — noise_gate={current_noise_gate}, silence={current_silence_threshold}")

def record_audio_with_silence_detection():
    """Record audio with silence detection - stops when user finishes speaking."""
    global mic_muted
    
    # Don't record if microphone is muted (audio is playing)
    if mic_muted:
        return None
    
    # Avoid listening immediately after TTS playback ends
    time_since_playback = time.time() - last_playback_end
    if time_since_playback < PLAYBACK_COOLDOWN:
        time.sleep(PLAYBACK_COOLDOWN - time_since_playback)
    
    frames = []
    silence_count = 0
    max_silence_chunks = int(SILENCE_DURATION / CHUNK_DURATION)
    min_chunks = 8  # Minimum 0.8s recording to allow user to start speaking
    chunk_samples = int(SAMPLE_RATE * CHUNK_DURATION)
    
    log("🎤 Listening...")
    
    while True:
        # Check if mic got muted during recording (audio started playing)
        if mic_muted:
            log("🔇 Recording stopped - audio playback detected")
            return None
        chunk = sd.rec(chunk_samples, SAMPLE_RATE, 1, dtype="int16")
        sd.wait()
        
        if is_speech(chunk):
            frames.append(chunk)
            silence_count = 0
        else:
            if len(frames) >= min_chunks:  # Only count silence after minimum recording
                silence_count += 1
                if silence_count >= max_silence_chunks:
                    log("🔇 Silence detected, stopping recording")
                    break
            else:
                # Still in minimum recording period, add chunk anyway
                frames.append(chunk)
        
        # Safety: max 15 seconds recording (increased from 5s to allow longer phrases)
        if len(frames) > int(15.0 / CHUNK_DURATION):
            log("⏱️ Max recording time reached")
            break
    
    if not frames:
        return None
    
    # Verify that we actually recorded meaningful speech
    # Count how many frames contain speech
    speech_frames = 0
    for frame in frames:
        if is_speech(frame):
            speech_frames += 1
    
    # Require at least 20% of frames to contain speech (to filter out noise/silence)
    speech_ratio = speech_frames / len(frames) if frames else 0
    
    if speech_ratio < 0.2:
        # Not enough speech detected - likely just noise or silence
        log(f"🔇 Insufficient speech detected ({speech_ratio:.1%} speech ratio), skipping recording")
        return None
    
    # Additional check: ensure we have at least some minimum speech duration
    min_speech_chunks = 3  # At least 0.3 seconds of actual speech
    if speech_frames < min_speech_chunks:
        log(f"🔇 Too short speech duration ({speech_frames} chunks), skipping recording")
        return None
    
    audio = np.concatenate(frames)
    
    # Additional validation: check audio file size (very small files are likely just noise)
    audio_bytes = audio.tobytes()
    min_audio_size = 4000  # Minimum ~0.25 seconds at 16kHz mono 16-bit
    if len(audio_bytes) < min_audio_size:
        log(f"🔇 Audio file too small ({len(audio_bytes)} bytes), likely noise, skipping")
        return None
    
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".wav")
    with wave.open(tmp.name, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(audio_bytes)
    
    log(f"✅ Recorded {len(frames)} chunks ({speech_frames} speech, {speech_ratio:.1%} ratio)")
    return tmp.name

def record_audio():
    """Legacy function for backward compatibility."""
    return record_audio_with_silence_detection()

def duck_music(duck=True):
    """Lower or restore background music volume."""
    global background_music_volume
    if duck:
        pygame.mixer.music.set_volume(0.2)  # Lower to 20%
    else:
        pygame.mixer.music.set_volume(background_music_volume)  # Restore

def play_audio(path):
    """Play audio with music ducking."""
    global mic_muted, last_playback_end
    mic_muted = True
    duck_music(True)  # Lower background music
    try:
        pygame.mixer.music.load(path)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            time.sleep(0.05)
        pygame.mixer.music.unload()
    except Exception as e:
        log(f"❌ Audio playback failed: {e}")
    finally:
        duck_music(False)  # Restore background music
        try:
            os.remove(path)
        except OSError:
            pass
        last_playback_end = time.time()
        mic_muted = False

def speak(text):
    r = requests.post(TTS_URL, data={"text": text})
    if r.status_code != 200 or not r.content:
        log(f"❌ TTS request failed: {r.status_code}")
        return
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".wav")
    tmp.write(r.content)
    tmp.close()
    play_audio(tmp.name)


def handle_server_response(data):
    """
    Play the server reply (audio file or TTS) and return whether the session ended.
    Single place for response handling so WebSocket and HTTP paths stay DRY.
    """
    reply_text = (data.get("reply_text") or "").strip()
    if reply_text:
        log(f"💬 Response: {reply_text}")
    if data.get("audio_path"):
        log("🔊 Playing audio response...")
        audio_url = f"http://127.0.0.1:8000{data['audio_path']}"
        r = requests.get(audio_url)
        if r.status_code != 200 or not r.content:
            log(f"❌ Audio download failed: {r.status_code}")
            return data.get("session_end", False)
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".wav")
        tmp.write(r.content)
        tmp.close()
        play_audio(tmp.name)
    elif reply_text:
        log("🔊 Playing audio response...")
        speak(reply_text)
    return data.get("session_end", False)


async def handle_websocket_conversation():
    """Handle conversation via WebSocket for lower latency."""
    global conversation_active
    
    try:
        async with websockets.connect(
            f"{WS_URL}?table_number={TABLE_NUMBER}",
            ping_interval=WS_PING_INTERVAL,
            ping_timeout=WS_PING_TIMEOUT,
            close_timeout=WS_CLOSE_TIMEOUT,
        ) as ws:
            log("🔌 WebSocket connected")
            last_speech_time = time.time()  # Track when user last spoke
            
            while conversation_active:
                # Record audio with silence detection
                audio_path = record_audio_with_silence_detection()
                
                if not audio_path:
                    # Check if we've been silent too long
                    if time.time() - last_speech_time > SLEEP_TIMEOUT:
                        log("😴 No speech detected for too long, going to sleep")
                        speak("I'll be here if you need anything. Just say 'Hey Maya' when you're ready.")
                        conversation_active = False
                        break
                    continue
                
                # User spoke, update last speech time
                last_speech_time = time.time()
                
                # Send audio file
                with open(audio_path, "rb") as f:
                    audio_data = f.read()
                
                log(f"📤 Sending audio to server ({len(audio_data)} bytes)")
                
                # Send metadata first
                await ws.send(json.dumps({
                    "type": "audio",
                    "table_number": TABLE_NUMBER,
                    "selected_language": SELECTED_LANGUAGE,
                    "size": len(audio_data)
                }))
                
                # Send audio chunks
                chunk_size = 4096
                for i in range(0, len(audio_data), chunk_size):
                    chunk = audio_data[i:i + chunk_size]
                    await ws.send(chunk)
                
                # Signal end of audio
                await ws.send(json.dumps({"type": "audio_end"}))
                
                os.remove(audio_path)
                
                # Wait for response
                try:
                    log("⏳ Waiting for server response...")
                    response = await asyncio.wait_for(ws.recv(), timeout=WS_RESPONSE_TIMEOUT)
                    data = json.loads(response)
                    session_end = handle_server_response(data)
                    await asyncio.sleep(0.5)
                    if session_end:
                        conversation_active = False
                        log("🟢 Maya ready — say 'Hey Maya'")
                        break
                except asyncio.TimeoutError:
                    log("⏱️ Response timeout")
                    break
                except Exception as e:
                    log(f"❌ WebSocket error: {e}")
                    break
                    
    except Exception as e:
        log(f"❌ WebSocket connection failed: {e}, falling back to HTTP")
        return False
    
    return True

def main():
    global conversation_active
    keyword = os.getenv("PICOVOICE_KEYWORD", "hey maya").strip()
    _project_root = Path(__file__).resolve().parent.parent
    keyword_path = os.getenv("PICOVOICE_KEYWORD_PATH") or str(_project_root / "Hey-Maya_en_windows_v4_0_0.ppn")
    if keyword_path and not Path(keyword_path).is_absolute():
        keyword_path = str(_project_root / keyword_path)

    if keyword_path and Path(keyword_path).exists():
        porcupine = pvporcupine.create(
            access_key=PICOVOICE_ACCESS_KEY,
            keyword_paths=[keyword_path]
        )
        wake_word_label = "Hey Maya" if "Hey-Maya" in Path(keyword_path).stem else Path(keyword_path).stem
    else:
        porcupine = pvporcupine.create(
            access_key=PICOVOICE_ACCESS_KEY,
            keywords=[keyword]
        )
        wake_word_label = keyword

    pa = pyaudio.PyAudio()
    stream = pa.open(
        rate=porcupine.sample_rate,
        channels=1,
        format=pyaudio.paInt16,
        input=True,
        frames_per_buffer=porcupine.frame_length
    )

    log(f"🟢 Maya ready — say '{wake_word_label}'")

    while True:
        pcm = stream.read(porcupine.frame_length, exception_on_overflow=False)
        pcm = struct.unpack_from("h" * porcupine.frame_length, pcm)

        if porcupine.process(pcm) >= 0:
            log("Wake word detected")
            conversation_active = True
            calibrate_noise_floor()
            speak(get_time_based_greeting(SELECTED_LANGUAGE))

            # Try WebSocket first, fallback to HTTP
            try:
                asyncio.run(handle_websocket_conversation())
            except Exception as e:
                log(f"WebSocket failed: {e}, using HTTP fallback")
                # Fallback to HTTP
                last_speech_time = time.time()  # Track when user last spoke
                while conversation_active:
                    audio = record_audio_with_silence_detection()
                    if not audio:
                        # Check if we've been silent too long
                        if time.time() - last_speech_time > SLEEP_TIMEOUT:
                            log("😴 No speech detected for too long, going to sleep")
                            speak("I'll be here if you need anything. Just say 'Hey Maya' when you're ready.")
                            conversation_active = False
                            break
                        continue
                    
                    # User spoke, update last speech time
                    last_speech_time = time.time()
                    
                    with open(audio, "rb") as f:
                        audio_data = f.read()
                        log(f"📤 Sending audio to server ({len(audio_data)} bytes)")
                        f.seek(0)  # Reset file pointer
                        r = requests.post(
                            BACKEND_URL,
                            files={"audio": f},
                            data={"table_number": TABLE_NUMBER, "selected_language": SELECTED_LANGUAGE}
                        )

                    os.remove(audio)

                    if r.status_code != 200:
                        log(f"❌ Backend error: {r.status_code}")
                        break

                    data = r.json()
                    session_end = handle_server_response(data)
                    time.sleep(0.5)
                    if session_end:
                        conversation_active = False
                        log("🟢 Maya ready — say 'Hey Maya'")
                        break

if __name__ == "__main__":
    main()
