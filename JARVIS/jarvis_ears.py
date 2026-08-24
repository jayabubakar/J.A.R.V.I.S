import os
import json
import ollama
import queue
import sounddevice as sd
import numpy as np

# HARDWARE & MODEL CONFIG
MODEL_NAME = "jarvis-brain"
VAULT_PATH = os.path.expanduser(r"~\Desktop\JARVIS\JARVIS_Vault")

# Global audio buffer queue
audio_queue = queue.Queue()

def audio_callback(indata, frames, time, status):
    """This function is called by Windows every time your microphone gets sound."""
    if status:
        print(f"[⚠️ Microphone Warning]: {status}")
    audio_queue.put(indata.copy())

def capture_voice_command(duration=5, sample_rate=16000):
    """Listens to your microphone for a set amount of seconds."""
    print(f"\n[🎙️] JARVIS is listening... Speak into your laptop mic now! ({duration}s)")
    
    # Start capturing raw audio stream from your hardware
    with sd.InputStream(samplerate=sample_rate, channels=1, callback=audio_callback):
        sd.sleep(duration * 1000)
        
    print("[🛑] Audio recording stopped. Processing baseline frequencies...")
    
    # Gather the audio data from our queue container
    audio_data = []
    while not audio_queue.empty():
        audio_data.append(audio_queue.get())
        
    if len(audio_data) == 0:
        return None
        
    # Standardize data structure for future speech-to-text processing
    recording = np.concatenate(audio_data, axis=0)
    return recording

def query_jarvis_with_voice(simulated_text):
    """Simulates sending a parsed voice command directly to your local Q5 model."""
    print(f"\n[🧠] Feeding voice data to brain matrix: '{simulated_text}'")
    
    # Include your specialized marketing profile context in the prompt!
    marketing_system_prompt = """You are JARVIS. You have been upgraded with the jaredrhod-marketing skills matrix. 
    You are an expert at copywriting, data analytics, and local system management. Keep your answer crisp and conversational."""
    
    try:
        response = ollama.chat(
            model=MODEL_NAME,
            messages=[
                {"role": "system", "content": marketing_system_prompt},
                {"role": "user", "content": simulated_text}
            ],
            keep_alive="10s" # Keeps your laptop completely cold and fast!
        )
        return response['message']['content'].strip()
    except Exception as e:
        return f"System processing error: {e}"

if __name__ == "__main__":
    print("==================================================")
    print("👂 JARVIS AUDIO INFRASTRUCTURE DIAGNOSTIC ONLINE ")
    print("==================================================")
    
    # Test your physical microphone hardware
    recording = capture_voice_command(duration=4)
    
    if recording is not None:
        print("[✅] Hardware Verification Success: Microphone recorded audio frames cleanly.")
        
        # Test a simulated spoken query using your new uploaded skills!
        test_speech = "Jarvis, using your new marketing skills, give me a 1-sentence hook for a tech assistant."
        reply = query_jarvis_with_voice(test_speech)
        
        print("\n=== JARVIS VOICE REPLY ===")
        print(reply)
        print("==========================")
    else:
        print("[❌] Hardware Verification Failed: No audio signal captured from your microphone.")
