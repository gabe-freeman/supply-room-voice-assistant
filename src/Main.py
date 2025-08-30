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
PROCEDURES_LIST = {
    "Injection":["Needle", "Syringe 5 mL"], 
    "IV":["IV Start Kit", "IV Catheter 20G", "IV Tubing Primary", "IV Tubing Secondary", "IV Fluid NS 1L", "IV Pump Set"], 
    "Catheterization":["Catheter 14F", "Lubricant"], 
    "Suturing":["Suture 3-0 Nylon", "Scissors (Mayo)", "Hemostat (Curved)"]
}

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
    import json
    prompt = f"""
        You are helping a nurse find supplies.
        Extract only the main medical item(s) from this request: "{transcription}".
        If the nurse is referring to a procedure from this list, respond the procedure's exact name (according to the list) and ensure procedure is returned true: {list(PROCEDURES_LIST.keys())}.
        If the nurse is referring to a single item, respond with the SINGLE most important word (no extra words, singular form).

        Your response must be a JSON object in this exact format (no explanation, no markdown, no extra text):
        {{
            "item": <string>,
            "procedure": <true or false>
        }}
        """
    response = client.chat.completions.create(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.0,
        max_tokens=50,
    )
    content = response.choices[0].message.content.strip()
    # Try to parse the response as JSON
    try:
        result = json.loads(content)
    except json.JSONDecodeError:
        # Try to extract JSON from the response if extra text is present
        import re
        match = re.search(r'\{.*\}', content, re.DOTALL)
        if match:
            result = json.loads(match.group(0))
        else:
            raise ValueError(f"Could not parse JSON from LLM response: {content}")
    return result

def search_supply(query, df):
    """Search for exact or partial matches in supply names and nicknames."""
    # First, check for exact match (case-insensitive)
    exact = df[
        (df['Supply'].str.lower() == query.lower()) |
        (df['Nickname 1'].str.lower() == query.lower()) |
        (df['Nickname 2'].str.lower() == query.lower())
    ]
    if not exact.empty:
        return exact
    # Otherwise, fall back to partial match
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

def select_best_match(transcription, options):
    """Ask Groq LLM to select the best match from a list of options given the original transcription."""
    import json
    prompt = f"""
        You are helping a nurse find supplies. Here is the nurse's request: \"{transcription}\".
        Here is a list of possible items: {json.dumps(options)}
        Select the single most likely item from the list that matches the nurse's intent. Respond with only the exact string of the best item (no extra words, no explanation, no markdown)."""
    response = client.chat.completions.create(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.0,
        max_tokens=20,
    )
    return response.choices[0].message.content.strip()
    

# --- MAIN LOOP ---
import time

if __name__ == "__main__":
    start_time = time.time()
    wav_file = record_audio()
    transcription = transcribe_audio(wav_file)
    print(f"{time.time() - start_time:.2f} seconds to transcribe")
    print(f"Nurse said: {transcription}")

    # Extract supply keywords with LLM
    keywords_obj = extract_keywords(transcription)
    print(f"{time.time() - start_time:.2f} seconds to extract keywords: {keywords_obj}")
    start_search_time = time.time()

    # Load supplies DB
    df = read_sql_query("SELECT * FROM supplies", conn)

    if keywords_obj.get("procedure", False):
        # If it's a procedure, get all items for that procedure
        procedure_name = keywords_obj.get("item", "")
        items = PROCEDURES_LIST.get(procedure_name, [])
        if not items:
            respond(f"No supply list found for procedure: {procedure_name}")
        else:
            for item in items:
                results = search_supply(item, df)
                if not results.empty:
                    best = results.iloc[0]
                    respond(f"{best['Supply']}: {best['Location']}")
                else:
                    respond(f"{item}: Not found in database")
            print(f"{time.time() - start_search_time:.2f} seconds to search all procedure items")
    else:
        # Single item search, but let Groq pick the best from possible matches
        item = keywords_obj.get("item", "")
        results = search_supply(item, df)
        if not results.empty:
            # Build a list of possible answer strings
            options = [row['Supply'] for _, row in results.iterrows()]
            if len(options) == 1:
                best_name = options[0]
            else:
                best_name = select_best_match(transcription, options)
            # Find the row for the best_name
            best_row = results[results['Supply'] == best_name].iloc[0] if best_name in results['Supply'].values else results.iloc[0]
            respond(f"{best_row['Supply']}: {best_row['Location']}")
            print(f"{time.time() - start_search_time:.2f} seconds to search DB")
            if len(results) > 1:
                print("\nOther potential answers:")
                for _, row in results.iloc[1:].iterrows():
                    print(f"{row['Supply']}: {row['Location']}")
        else:
            respond("Item not found")
    total_time = time.time() - start_time
