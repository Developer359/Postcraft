import json
import os
import time
from pathlib import Path
from dotenv import load_dotenv
from google import genai
from google.genai import types

BASE_DIR = Path(__file__).resolve().parent
RULES_DIR = BASE_DIR / "Rules"
STATE_FILE = BASE_DIR / "ai-agent.json"
ENV_FILE = BASE_DIR.parent.parent / ".env"

load_dotenv(ENV_FILE)

MODEL_ID = "gemini-3.5-flash-lite"
MAX_RETRIES = 2

STEPS = [
    ("research", "Research-Rule.md"),
    ("topic", "Topic-Rule.md"),
    ("prompt", "Prompt-Rule.md"),
]


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    return {
        "research": None,
        "topic": None,
        "prompt": None,
        "errors": {},
    }


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def clean_json_text(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def build_input_for_step(step_key: str, state: dict, feedback: str | None) -> str:
    payload = {}
    if step_key == "topic":
        payload["research"] = state.get("research")
    elif step_key == "prompt":
        payload["research"] = state.get("research")
        payload["selected_topic"] = (state.get("topic") or {}).get("selected_topic")

    parts = []
    if payload:
        parts.append("INPUT JSON:\n" + json.dumps(payload, indent=2, ensure_ascii=False))
    if feedback:
        parts.append(f"FEEDBACK:\n{feedback}")
    return "\n\n".join(parts)


def run_step(client: genai.Client, step_key: str, rule_file: str, state: dict) -> dict:
    rule_text = (RULES_DIR / rule_file).read_text(encoding="utf-8")
    feedback = None

    for attempt in range(MAX_RETRIES + 1):
        user_content = build_input_for_step(step_key, state, feedback)
        try:
            response = client.models.generate_content(
                model=MODEL_ID,
                contents=user_content or "Run step.",
                config=types.GenerateContentConfig(
                    system_instruction=rule_text,
                    response_mime_type="application/json",
                ),
            )
            parsed = json.loads(clean_json_text(response.text or ""))
            if not isinstance(parsed, dict):
                raise ValueError("Model output was not a JSON object.")
            state.setdefault("errors", {}).pop(step_key, None)
            return parsed
        except Exception as exc:
            err_msg = str(exc)
            state.setdefault("errors", {})[step_key] = err_msg
            feedback = f"Previous attempt failed with: {err_msg}. Return ONLY valid JSON matching the rule."
            if attempt < MAX_RETRIES:
                time.sleep(2 * (attempt + 1))

    raise RuntimeError(f"Step '{step_key}' failed after {MAX_RETRIES + 1} attempts.")


def main() -> None:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not found in .env")

    client = genai.Client(api_key=api_key)
    state = load_state()

    for step_key, rule_file in STEPS:
        print(f"[Running] {step_key} ({rule_file})...")
        result = run_step(client, step_key, rule_file, state)
        state[step_key] = result
        save_state(state)
        print(f"[Saved] {step_key} -> {STATE_FILE.name}")


if __name__ == "__main__":
    main()
