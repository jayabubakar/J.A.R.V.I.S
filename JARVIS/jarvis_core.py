import os
import json
import ollama
from datetime import datetime

# HARDWARE & STORAGE CONFIGURATION
MODEL_NAME = "jarvis-brain" # Points directly to your imported Q5 model
VAULT_PATH = os.path.expanduser(r"~\Desktop\JARVIS\JARVIS_Vault")
INDEX_FILE = os.path.join(VAULT_PATH, "VAULT-INDEX.md")

# THE COGNITIVE PERSONA RULES
JARVIS_SYSTEM_PROMPT = """You are the core consciousness of JARVIS, a highly advanced local AI assistant.
Your job is to look at user commands and output a strict JSON decision block.

You have access to 1 core memory tool:
- `save_to_memory`: Use this when the user explicitly asks you to remember something, log a fact, or save a personal preference. Arguments: {"topic": "short_clear_title", "content": "detailed_information"}

CRITICAL RULE: You must respond ONLY with a single JSON object. Do not include introductory text, conversational filler, or markdown syntax.

Expected Formats:
If saving a memory:
{"intent": "tool_call", "tool_name": "save_to_memory", "args": {"topic": "Gaming_Schedule", "content": "Master plays video games on weekends."}}

If just standard chatting or answering text questions:
{"intent": "reply", "response": "Your crisp, helpful British conversational reply here."}
"""

def init_systems():
    """Diagnostic system setup for folders and files."""
    print("==================================================")
    print("🤖 JARVIS DIAGNOSTIC BOOT SEQUENCE: INITIALIZED ")
    print("==================================================")
    
    # Check Obsidian Memory Folder
    if not os.path.exists(VAULT_PATH):
        os.makedirs(VAULT_PATH)
        print(f"[📁] Initialized clean local vault path: {VAULT_PATH}")
        
    if not os.path.exists(INDEX_FILE):
        with open(INDEX_FILE, "w", encoding="utf-8") as f:
            f.write("# 🧠 JARVIS MASTER VAULT STORAGE INDEX\n")
            f.write(f"Created: {datetime.now().strftime('%Y-%m-%d')}\n\n## Logs\n")
        print("[📝] Master Memory Log established.")

def write_to_obsidian(topic: str, content: str) -> str:
    """Safely saves data directly into a readable file for Obsidian."""
    safe_title = "".join([c for c in topic if c.isalnum() or c in (" ", "-", "_")]).strip().replace(" ", "_")
    filename = f"MEM_{safe_title}.md"
    full_path = os.path.join(VAULT_PATH, filename)
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    
    # Generate the Markdown data sheet
    with open(full_path, "w", encoding="utf-8") as f:
        f.write(f"# 🧠 Saved Memory: {topic}\n")
        f.write(f"Timestamp: {timestamp}\n\n")
        f.write("## Content\n")
        f.write(f"{content}\n")
        
    # Register the file in the Master Index
    with open(INDEX_FILE, "a", encoding="utf-8") as f:
        f.write(f"* [{timestamp}] [[{filename[:-3]}]] - Core user data entry\n")
        
    return f"Data successfully filed in vault archive: {filename}"

def execute_cognitive_cycle(user_input: str):
    """Processes user words, makes a logical decision, and controls hardware resource unloading."""
    print(f"\n[📡] User Request Sent: '{user_input}'")
    
    try:
        # Request response from Ollama using your smart 5-bit model
        response = ollama.chat(
            model=MODEL_NAME,
            messages=[
                {"role": "system", "content": JARVIS_SYSTEM_PROMPT},
                {"role": "user", "content": user_input}
            ],
            options={"temperature": 0.4},
            keep_alive="10s" # Enforces strict VRAM flushing 10 seconds after execution ends
        )
        
        raw_output = response['message']['content'].strip()
        
        # Security catch: Parse the structured logical JSON output
        parsed_data = json.loads(raw_output)
        intent = parsed_data.get("intent", "reply")
        
        if intent == "tool_call":
            tool = parsed_data.get("tool_name")
            args = parsed_data.get("args", {})
            
            if tool == "save_to_memory":
                status = write_to_obsidian(args.get("topic"), args.get("content"))
                print(f"[🛠️] {status}")
                return f"Memory successfully updated in your vault, sir."
        else:
            return parsed_data.get("response", "System online.")
            
    except Exception as e:
        return f"Diagnostic warning: Layer exception encountered. Details: {e}"

if __name__ == "__main__":
    init_systems()
    
    # RUN INITIAL HARDWARE DIAGNOSTICS
    # Test 1: Chat interface
    reply1 = execute_cognitive_cycle("Hello Jarvis. State your primary functional programming framework.")
    print(f"🤖 JARVIS: {reply1}\n" + "-"*50)
    
    # Test 2: Local tool execution & Auto memory file creation
    reply2 = execute_cognitive_cycle("Jarvis, remember that I am building you on an RTX 3070 Ti laptop.")
    print(f"🤖 JARVIS: {reply2}\n" + "-"*50)
    print("[💤] Monitoring VRAM cleanup countdown loop. Complete.")
