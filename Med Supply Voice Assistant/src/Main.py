import sounddevice as sd  # type: ignore
from pandas import read_sql_query  # type: ignore
import sqlite3
import pyttsx3  # type: ignore
import groq  # type: ignore
import wave
from dotenv import load_dotenv
import os

# --- CONFIG ---
DURATION = 3  # seconds to record nurse request
SAMPLE_RATE = 16000
PROCEDURES_LIST = []
load_dotenv()
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

# Setup TTS
tts_engine = pyttsx3.init()

# Connect to Groq
client = groq.Client(api_key=GROQ_API_KEY)

# Load supplies DB (from hospital_supplies.xlsx -> preloaded to SQLite)
conn = sqlite3.connect("hospital_supplies.db")
cursor = conn.cursor()

def record_audio(filename="input.wav"):
    print("Recording...")
    audio = sd.rec(int(DURATION * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=1, dtype="int16")
    sd.wait()
    with wave.open(filename, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(audio.tobytes())
    return filename

def transcribe_audio(file_path):
    # Send audio to Groq Whisper
    with open(file_path, "rb") as f:
        transcription = client.audio.transcriptions.create(
            model="whisper-large-v3-turbo",
            file=f
        )
    return transcription.text

def extract_keywords(transcription: str) -> str:
    """Send transcription to Groq LLM to extract supply keyword(s)."""
    prompt = f"""
    You are helping a nurse find supplies.
    Extract only the main medical item(s) from this request: "{transcription}".
    Respond with just the keywords (no extra words, singular form).
    """
    response = client.chat.completions.create(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.0,
        max_tokens=20,
    )
    return response.choices[0].message.content.strip()

def search_supply(query, df):
    """Search for exact or partial matches in supply names and nicknames."""
    results = df[
        df['Supply'].str.contains(query, case=False, na=False) |
        df['Nickname 1'].str.contains(query, case=False, na=False) |
        df['Nickname 2'].str.contains(query, case=False, na=False)
    ]
    return results

def respond(text):
    print(text)
    tts_engine.say(text)
    tts_engine.runAndWait()

# --- MAIN LOOP ---
import time

if __name__ == "__main__":
    start_time = time.time()
    wav_file = record_audio()
    transcription = transcribe_audio(wav_file)
    print(f"{time.time() - start_time:.2f} seconds to transcribe")
    print(f"Nurse said: {transcription}")

    # Extract supply keywords with LLM
    keywords = extract_keywords(transcription)
    print(f"{time.time() - start_time:.2f} seconds to extract keywords: {keywords}")
    start_search_time = time.time()


    # Load supplies DB
    df = read_sql_query("SELECT * FROM supplies", conn)

    results = search_supply(keywords, df)
    if not results.empty:
        # Most likely answer
        best = results.iloc[0]
        respond(f"{best['Supply']}: {best['Location']}")
        print(f"{time.time() - start_search_time:.2f} seconds to search DB")
        # Other possibilities
        if len(results) > 1:
            print("\nOther potential answers:")
            for _, row in results.iloc[1:].iterrows():
                print(f"{row['Supply']}: {row['Location']}")
    else:
        respond("Item not found")
    total_time = time.time() - start_time
