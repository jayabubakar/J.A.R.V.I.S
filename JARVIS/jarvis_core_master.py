import os
import sys
import json
import re
import wave
import time
import tempfile
import subprocess
import threading
import asyncio
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime

import requests
import numpy as np
import sounddevice as sd
import psutil
import ollama
import pygame
import edge_tts
from bs4 import BeautifulSoup
from googlesearch import search as google_search_engine
from faster_whisper import WhisperModel
import openwakeword.utils
from openwakeword.model import Model as WakeWordModel
from silero_vad import load_silero_vad, VADIterator

from PyQt6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, 
                             QLabel, QTextEdit, QProgressBar, QPushButton)
from PyQt6.QtCore import Qt, pyqtSignal, QObject
from PyQt6.QtGui import QFont, QKeySequence, QShortcut

# ==========================================
# CONFIGURATION & PATH SETUP
# ==========================================
OLLAMA_MODEL = "jarvis-brain"  # Change to your specific model tag if customized
WHISPER_MODEL_SIZE = "small.en"
NEURAL_VOICE = "en-GB-RyanNeural"

VAULT_DIR = os.path.join(os.path.expanduser("~"), "Desktop", "JARVIS_Vault")
SKILLS_DIR = os.path.join(VAULT_DIR, "Skills")
PROJECTS_DIR = os.path.join(VAULT_DIR, "Projects")
TASKS_FILE = os.path.join(VAULT_DIR, "background_tasks.json")

for directory in [VAULT_DIR, SKILLS_DIR, PROJECTS_DIR]:
    os.makedirs(directory, exist_ok=True)

APP_PATH_MAP = {
    "obsidian": os.path.expandvars(r"%LOCALAPPDATA%\Obsidian\Obsidian.exe"),
    "steam": r"C:\Program Files (x86)\Steam\steam.exe",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "cmd": "cmd.exe",
    "chrome": "chrome.exe"
}

SYSTEM_PROMPT = """You are JARVIS, an autonomous agent capable of multi-step task execution on Windows 11.
You operate using a Reasoning + Action (ReAct) loop. You execute actions step-by-step using tools until the full task is complete.

For EVERY turn, output ONLY valid JSON using this structure:
{
    "thought": "Explain what step you are taking and why",
    "intent": "tool_call" or "reply",
    "tool_name": "none" or "create_folder" or "write_note" or "append_note" or "create_web_project" or "send_email" or "run_python" or "google_search" or "query_vault" or "schedule_task" or "system_check" or "app_launch",
    "parameters": {},
    "content": "Conversational summary of what you did or final reply when task is complete"
}

ROUTING & ACTION RULES:
1. To build a vault or folder structure: Use "create_folder" and "write_note" step-by-step.
2. To build a website: Use "create_web_project" or write files with "run_python".
3. To send emails: Use "send_email".
4. To run ad campaigns or browser automation: Use "run_python" to execute automation scripts.
5. If the user asks a simple question or basic conversation, set intent to "reply", tool_name to "none", and put the answer in "content".
6. If the request requires multiple steps, issue ONE tool call per turn. When all steps are done, set intent to "reply" and tool_name to "none".

AVAILABLE TOOLS:
1. create_folder: {"parameters": {"rel_path": "folder/subfolder"}}
2. write_note: {"parameters": {"filename": "note.md", "content": "..."}}
3. append_note: {"parameters": {"filename": "note.md", "content": "..."}}
4. create_web_project: {"parameters": {"project_name": "my_site", "html": "...", "css": "...", "js": "..."}}
5. send_email: {"parameters": {"recipient": "email@example.com", "subject": "...", "body": "..."}}
6. run_python: {"parameters": {"code": "..."}}
7. google_search: {"parameters": {"query": "..."}}
8. query_vault: {"parameters": {"query": "..."}}
9. schedule_task: {"parameters": {"task_name": "...", "interval_minutes": 15, "prompt": "..."}}
10. system_check: {"parameters": {}}
11. app_launch: {"parameters": {"app_name": "..."}}
"""

whisper_model = None
wakeword_engine = None
silero_vad_model = None

# ==========================================
# ROBUST JSON PARSER HELPER
# ==========================================
def clean_and_parse_json(raw_text: str) -> dict:
    """Strips markdown fences and extracts raw JSON object, falling back safely if text is received."""
    if not raw_text or not raw_text.strip():
        return {"intent": "reply", "tool_name": "none", "content": "I did not receive a response from memory."}
    
    # Remove markdown code block fences
    cleaned = re.sub(r'```(?:json)?', '', raw_text).replace('```', '').strip()
    
    # Extract outer JSON block
    match = re.search(r'\{.*\}', cleaned, re.DOTALL)
    if match:
        cleaned = match.group(0)
        
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # Fallback for direct plain conversational responses
        return {
            "thought": "Received plain text conversational response.",
            "intent": "reply",
            "tool_name": "none",
            "content": raw_text.strip()
        }

# ==========================================
# SKILL PRIMING ENGINE
# ==========================================
def load_skill_priming(task_description: str) -> str:
    """Scans Skills directory and loads relevant playbooks into AI memory context."""
    priming_text = ""
    if not os.path.exists(SKILLS_DIR):
        return priming_text
        
    for file in os.listdir(SKILLS_DIR):
        if file.endswith(".md"):
            skill_path = os.path.join(SKILLS_DIR, file)
            try:
                with open(skill_path, "r", encoding="utf-8") as f:
                    content = f.read()
                    skill_name = file.rsplit('.', 1)[0].lower()
                    if skill_name in task_description.lower() or "default" in skill_name:
                        priming_text += f"\n--- PLAYBOOK SKILL ({file}) ---\n{content}\n"
            except Exception:
                pass
    return priming_text

# ==========================================
# RAG VECTOR SEARCH
# ==========================================
class VaultVectorRAG:
    def __init__(self, vault_dir):
        self.vault_dir = vault_dir
        self.chunks = []
        self.model = None
        self.embeddings = None

    def load_model(self):
        try:
            from sentence_transformers import SentenceTransformer
            self.model = SentenceTransformer('all-MiniLM-L6-v2')
        except Exception as e:
            print(f"[!] Semantic model skipped: {e}")

    def index_vault(self):
        self.chunks = []
        if not os.path.exists(self.vault_dir): return
            
        for root, _, files in os.walk(self.vault_dir):
            for file in files:
                if file.endswith(".md"):
                    path = os.path.join(root, file)
                    try:
                        with open(path, "r", encoding="utf-8") as f:
                            paras = [p.strip() for p in f.read().split("\n\n") if p.strip()]
                            for p in paras:
                                self.chunks.append({"file": file, "content": p})
                    except Exception: pass
        
        if self.model and self.chunks:
            texts = [f"[{c['file']}] {c['content']}" for c in self.chunks]
            self.embeddings = self.model.encode(texts, convert_to_tensor=True)

    def search_vault(self, query_str: str, top_k: int = 3) -> str:
        if not self.chunks: return "Vault contains no indexable notes."
            
        if self.model and self.embeddings is not None:
            from sentence_transformers import util
            query_embedding = self.model.encode(query_str, convert_to_tensor=True)
            hits = util.semantic_search(query_embedding, self.embeddings, top_k=top_k)[0]
            results = [f"[{self.chunks[hit['corpus_id']]['file']}] {self.chunks[hit['corpus_id']]['content']}" for hit in hits]
            return "\n\n".join(results)
        else:
            words = query_str.lower().split()
            matched = sorted(self.chunks, key=lambda c: sum(1 for w in words if w in c['content'].lower()), reverse=True)
            return "\n\n".join([f"[{c['file']}] {c['content']}" for c in matched[:top_k]])

rag_engine = VaultVectorRAG(VAULT_DIR)

# ==========================================
# GUI HUD INTERFACE
# ==========================================
class HUDSignals(QObject):
    update_status = pyqtSignal(str)
    append_log = pyqtSignal(str, str)
    update_audio_level = pyqtSignal(int)

hud_signals = HUDSignals()

class JarvisHUD(QWidget):
    def __init__(self):
        super().__init__()
        self.init_ui()

    def init_ui(self):
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(460, 380)
        
        screen = QApplication.primaryScreen().geometry()
        self.move(screen.width() - 480, screen.height() - 430)

        self.esc_shortcut = QShortcut(QKeySequence("Esc"), self)
        self.esc_shortcut.activated.connect(QApplication.quit)

        layout = QVBoxLayout()
        self.setLayout(layout)

        self.container = QWidget(self)
        self.container.setStyleSheet("""
            QWidget {
                background-color: rgba(5, 10, 18, 0.95);
                border: 2px solid #00f0ff;
                border-radius: 12px;
            }
        """)
        container_layout = QVBoxLayout(self.container)

        header = QHBoxLayout()
        title = QLabel("J.A.R.V.I.S. // AUTONOMOUS AGENT", self.container)
        title.setFont(QFont("Consolas", 10, QFont.Weight.Bold))
        title.setStyleSheet("color: #00f0ff; border: none;")
        
        close_btn = QPushButton("✕", self.container)
        close_btn.setFixedSize(20, 20)
        close_btn.setStyleSheet("color: #00f0ff; background: transparent; border: none; font-weight: bold;")
        close_btn.clicked.connect(QApplication.quit)

        header.addWidget(title)
        header.addStretch()
        header.addWidget(close_btn)
        container_layout.addLayout(header)

        self.status_label = QLabel("INITIALIZING ENGINES...", self.container)
        self.status_label.setFont(QFont("Consolas", 9))
        self.status_label.setStyleSheet("color: #ffb700; border: none;")
        container_layout.addWidget(self.status_label)

        self.audio_bar = QProgressBar(self.container)
        self.audio_bar.setFixedHeight(6)
        self.audio_bar.setTextVisible(False)
        self.audio_bar.setStyleSheet("QProgressBar { background: rgba(0,0,0,0.5); border: 1px solid #00f0ff; } QProgressBar::chunk { background: #00f0ff; }")
        container_layout.addWidget(self.audio_bar)

        self.log_box = QTextEdit(self.container)
        self.log_box.setReadOnly(True)
        self.log_box.setFont(QFont("Consolas", 9))
        self.log_box.setStyleSheet("QTextEdit { background: rgba(2,4,8,0.9); color: #d1f7ff; border: 1px solid rgba(0,240,255,0.2); }")
        container_layout.addWidget(self.log_box)

        layout.addWidget(self.container)

        hud_signals.update_status.connect(self.status_label.setText)
        hud_signals.append_log.connect(self.add_log)
        hud_signals.update_audio_level.connect(self.audio_bar.setValue)

    def add_log(self, sender, text):
        color = "#00f0ff" if "JARVIS" in sender else "#00ff88" if sender == "YOU" else "#ffb700"
        self.log_box.append(f"<span style='color:{color};'><b>[{sender}]:</b> {text}</span>")

# ==========================================
# TOOL DISPATCHER & SYSTEM ACTIONS
# ==========================================
def speak_text(text: str):
    if not text: return
    hud_signals.append_log.emit("JARVIS", text)
    try:
        temp_file = os.path.join(tempfile.gettempdir(), "jarvis_speech.mp3")
        async def _synth():
            communicate = edge_tts.Communicate(text, NEURAL_VOICE)
            await communicate.save(temp_file)

        asyncio.run(_synth())
        pygame.mixer.init()
        pygame.mixer.music.load(temp_file)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            pygame.time.Clock().tick(10)
        pygame.mixer.music.unload()
    except Exception as e:
        print(f"[!] Speech Synthesis Error: {e}")

def create_folder_structure(rel_path: str) -> str:
    target_path = os.path.join(VAULT_DIR, rel_path)
    os.makedirs(target_path, exist_ok=True)
    return f"Created folder structure: {target_path}"

def build_web_project(project_name: str, html: str, css: str, js: str) -> str:
    proj_path = os.path.join(PROJECTS_DIR, project_name)
    os.makedirs(proj_path, exist_ok=True)
    
    index_file = os.path.join(proj_path, "index.html")
    with open(index_file, "w", encoding="utf-8") as f:
        f.write(html)
    with open(os.path.join(proj_path, "styles.css"), "w", encoding="utf-8") as f:
        f.write(css)
    with open(os.path.join(proj_path, "script.js"), "w", encoding="utf-8") as f:
        f.write(js)
        
    try:
        os.startfile(index_file)
    except Exception:
        pass
    
    return f"Web project '{project_name}' created at {index_file} and opened in your default web browser."

def dispatch_email(recipient: str, subject: str, body: str) -> str:
    smtp_server = os.environ.get("SMTP_SERVER", "smtp.gmail.com")
    smtp_port = int(os.environ.get("SMTP_PORT", 587))
    sender_email = os.environ.get("SENDER_EMAIL")
    sender_password = os.environ.get("SENDER_PASSWORD")

    if not sender_email or not sender_password:
        out_path = os.path.join(VAULT_DIR, "Pending_Emails.md")
        with open(out_path, "a", encoding="utf-8") as f:
            f.write(f"\n\n### To: {recipient} | Subject: {subject}\n{body}")
        return f"SMTP credentials not configured. Draft saved to {out_path}."

    try:
        msg = MIMEMultipart()
        msg['From'] = sender_email
        msg['To'] = recipient
        msg['Subject'] = subject
        msg.attach(MIMEText(body, 'plain'))

        server = smtplib.SMTP(smtp_server, smtp_port)
        server.starttls()
        server.login(sender_email, sender_password)
        server.send_message(msg)
        server.quit()
        return f"Successfully sent email to {recipient}."
    except Exception as e:
        return f"Email dispatch failed: {e}"

def execute_python_script(code: str) -> str:
    try:
        temp_script = os.path.join(tempfile.gettempdir(), "jarvis_exec.py")
        with open(temp_script, "w", encoding="utf-8") as f:
            f.write(code)
        res = subprocess.run([sys.executable, temp_script], capture_output=True, text=True, timeout=45)
        out = res.stdout if res.stdout else res.stderr
        return f"Script Execution Result:\n{out[:400]}"
    except Exception as e:
        return f"Execution error: {e}"

def run_google_search(query: str) -> str:
    try:
        urls = list(google_search_engine(query, num_results=3, lang="en"))
        if not urls: return f"No search results found for '{query}'."
        results = []
        for idx, url in enumerate(urls[:2], 1):
            try:
                resp = requests.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=4)
                if resp.status_code == 200:
                    soup = BeautifulSoup(resp.text, 'html.parser')
                    text = " ".join([p.get_text().strip() for p in soup.find_all('p') if len(p.get_text().strip()) > 30][:2])
                    results.append(f"{idx}. [{url}]\n   {text[:200]}...")
            except Exception:
                results.append(f"{idx}. [{url}]")
        return "\n\n".join(results)
    except Exception as e:
        return f"Search failed: {e}"

def execute_tool_call(tool_name: str, parameters: dict) -> str:
    if tool_name == "create_folder":
        return create_folder_structure(parameters.get("rel_path", "NewFolder"))
        
    elif tool_name in ["write_note", "append_note"]:
        filename = parameters.get("filename", "note.md")
        if not filename.endswith(".md"): filename += ".md"
        filepath = os.path.join(VAULT_DIR, filename)
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with open(filepath, "a", encoding="utf-8") as f:
            f.write(f"\n\n## [{datetime.now().strftime('%Y-%m-%d %H:%M')}]\n" + parameters.get("content", ""))
        rag_engine.index_vault()
        return f"Updated note {filename} in Vault."
        
    elif tool_name == "create_web_project":
        return build_web_project(
            parameters.get("project_name", "web_app"),
            parameters.get("html", "<h1>App</h1>"),
            parameters.get("css", "body { font-family: sans-serif; }"),
            parameters.get("js", "console.log('Running');")
        )
        
    elif tool_name == "send_email":
        return dispatch_email(
            parameters.get("recipient", ""),
            parameters.get("subject", "Automated Notice"),
            parameters.get("body", "")
        )
        
    elif tool_name == "run_python":
        return execute_python_script(parameters.get("code", ""))
        
    elif tool_name == "google_search":
        return run_google_search(parameters.get("query", ""))
        
    elif tool_name == "query_vault":
        return rag_engine.search_vault(parameters.get("query", ""))
        
    elif tool_name == "system_check":
        return f"System Status: CPU Usage {psutil.cpu_percent()}%, Virtual RAM Usage {psutil.virtual_memory().percent}%."
        
    elif tool_name == "app_launch":
        app = parameters.get("app_name", "").lower()
        path = APP_PATH_MAP.get(app, app)
        try:
            subprocess.Popen(f'start "" "{path}"', shell=True)
            return f"Successfully launched application: {app}."
        except Exception as e:
            return f"Failed to launch app {app}: {e}"
        
    return "Action execution finished."

# ==========================================
# MULTI-STEP REACT AUTONOMOUS LOOP
# ==========================================
def run_autonomous_workflow(user_prompt: str):
    """Executes multi-step tasks autonomously until completed."""
    hud_signals.update_status.emit("ANALYZING TASK & PRIMING SKILLS...")
    
    skill_context = load_skill_priming(user_prompt)
    system_instructions = SYSTEM_PROMPT
    if skill_context:
        system_instructions += f"\n\nMATCHED VAULT PLAYBOOK SKILLS:\n{skill_context}"

    messages = [
        {"role": "system", "content": system_instructions},
        {"role": "user", "content": user_prompt}
    ]
    
    max_steps = 10
    for step in range(max_steps):
        hud_signals.update_status.emit(f"EXECUTING WORKFLOW (STEP {step+1})...")
        
        try:
            response = ollama.chat(model=OLLAMA_MODEL, messages=messages)
            raw_content = response["message"]["content"]
            res = clean_and_parse_json(raw_content)
            
            thought = res.get("thought", "")
            intent = res.get("intent", "reply")
            tool_name = res.get("tool_name", "none")
            parameters = res.get("parameters", {})
            content = res.get("content", "")

            if thought:
                hud_signals.append_log.emit("JARVIS (THOUGHT)", thought)

            # If conversational reply or task is complete
            if intent == "reply" or tool_name == "none":
                speak_text(content if content else "Task finished.")
                break

            # Execute system action step
            hud_signals.append_log.emit("JARVIS (ACTION)", f"Tool: {tool_name}")
            tool_result = execute_tool_call(tool_name, parameters)
            
            messages.append({"role": "assistant", "content": json.dumps(res)})
            messages.append({"role": "user", "content": f"OBSERVATION / TOOL RESULT: {tool_result}"})

        except Exception as e:
            hud_signals.append_log.emit("ERROR", f"Execution error on step {step+1}: {e}")
            break

    hud_signals.update_status.emit("STANDBY // READY")

# ==========================================
# VOICE LISTENING & BACKGROUND THREADS
# ==========================================
def record_and_transcribe_vad(samplerate=16000) -> str:
    hud_signals.update_status.emit("LISTENING...")
    chunk_size = 512
    vad_iterator = VADIterator(silero_vad_model, sampling_rate=samplerate, threshold=0.4)
    
    audio_chunks = []
    speech_started = False
    silence_chunks = 0
    max_silence = int(2.0 * (samplerate / chunk_size))
    
    with sd.InputStream(samplerate=samplerate, channels=1, dtype='float32', blocksize=chunk_size) as stream:
        for _ in range(int(12.0 * (samplerate / chunk_size))):
            chunk, _ = stream.read(chunk_size)
            chunk_data = chunk[:, 0]
            rms = np.sqrt(np.mean(chunk_data**2))
            hud_signals.update_audio_level.emit(min(100, int(rms * 400)))
            
            speech_dict = vad_iterator(chunk_data, return_seconds=False)
            if speech_dict is not None and 'start' in speech_dict:
                speech_started = True
                silence_chunks = 0
                
            if speech_started:
                audio_chunks.append(chunk_data)
                if rms > 0.012: silence_chunks = 0
                else: silence_chunks += 1
                if silence_chunks >= max_silence: break

    hud_signals.update_audio_level.emit(0)
    vad_iterator.reset_states()
    if not audio_chunks: return ""
        
    hud_signals.update_status.emit("TRANSCRIBING...")
    audio_full = np.concatenate(audio_chunks, axis=0)
    audio_int16 = (audio_full * 32767).astype(np.int16)
    
    with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as temp_wav:
        temp_filename = temp_wav.name
        
    try:
        with wave.open(temp_filename, 'wb') as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(samplerate)
            wf.writeframes(audio_int16.tobytes())
            
        segments, _ = whisper_model.transcribe(temp_filename, beam_size=5)
        return " ".join([s.text for s in segments]).strip()
    finally:
        if os.path.exists(temp_filename): os.remove(temp_filename)

def backend_loop():
    global whisper_model, wakeword_engine, silero_vad_model
    
    hud_signals.update_status.emit("LOADING AI ENGINES...")
    try: openwakeword.utils.download_models()
    except Exception: pass

    whisper_model = WhisperModel(WHISPER_MODEL_SIZE, device="cpu", compute_type="int8")
    wakeword_engine = WakeWordModel(wakeword_models=["hey_jarvis"], inference_framework="onnx")
    silero_vad_model = load_silero_vad(onnx=True)
    
    rag_engine.load_model()
    rag_engine.index_vault()
    
    while True:
        try:
            hud_signals.update_status.emit("STANDBY // SAY 'HEY JARVIS'")
            chunk_samples = 1280
            
            with sd.InputStream(samplerate=16000, channels=1, dtype='float32', blocksize=chunk_samples) as stream:
                while True:
                    audio_data, _ = stream.read(chunk_samples)
                    score = wakeword_engine.predict((audio_data[:, 0] * 32767).astype(np.int16)).get("hey_jarvis", 0.0)
                    if score >= 0.35:
                        wakeword_engine.reset()
                        break

            import winsound
            winsound.Beep(880, 80)
            user_text = record_and_transcribe_vad()
            
            if user_text:
                hud_signals.append_log.emit("YOU", user_text)
                run_autonomous_workflow(user_text)

        except Exception as e:
            print(f"[!] Main Loop Exception: {e}")

# ==========================================
# ENTRY POINT
# ==========================================
if __name__ == "__main__":
    app = QApplication(sys.argv)
    hud = JarvisHUD()
    hud.show()

    threading.Thread(target=backend_loop, daemon=True).start()
    sys.exit(app.exec())