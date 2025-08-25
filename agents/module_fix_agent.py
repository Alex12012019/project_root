# agents/module_fix_agent.py

import json
import yaml
from pathlib import Path
from utils.agent_base import AgentBase
from utils.utils import run_prompt, is_valid_python
from utils.extract import extract_python_from_reply, extract_json_from_model_response
from logic_generate import analyze_structure


def load_spec_modules(spec_path: str) -> list:
    with open(spec_path, "r", encoding="utf-8") as f:
        spec = yaml.safe_load(f)
    return spec.get("modules", [])


class ModuleFixAgent(AgentBase):
    def run(self, context: dict) -> dict:
        module_name = context["module_name"]
        error_context = context["error_context"]
        spec_path = Path(context["spec_path"])
        input_path = Path(context["input_path"])
        output_path = Path(context["output_path"])

        if not input_path.exists():
            return {"error": f"Файл {input_path} не найден"}

        spec_data = load_spec_modules(spec_path)
        module_info = next((m for m in spec_data if m["name"] == module_name), None)
        if not module_info:
            return {"error": f"Модуль {module_name} не найден в {spec_path}"}

        current_code = input_path.read_text(encoding="utf-8")
        code_structure = analyze_structure(current_code)

        prompt = f"""
Ты — AutoDevAgent. Твоя задача — исправить ошибку в модуле `run_{module_name}.py`, не переписывая весь код.

\U0001f527 КОНТЕКСТ ОШИБКИ:
{error_context}

\U0001f4c4 СТРУКТУРА КОДА:
{code_structure}

📜 КОНТРАКТ МОДУЛЯ:
{yaml.dump({module_name: module_info}, allow_unicode=True, indent=2)}

💡 УКАЗАНИЯ:
- Исправь ТОЛЬКО проблемные участки.
- Верни JSON с ключами — именами файлов, значениями — новым содержимым.
"""

        messages = context.get("history", []) + [{"role": "user", "content": prompt}]
        raw_response = run_prompt(messages, model2=True)

        try:
            files = extract_json_from_model_response(raw_response)
        except Exception:
            print("⚠️ Не удалось извлечь JSON. Пробуем извлечь Python...")
            code = extract_python_from_reply(raw_response)
            if not is_valid_python(code):
                raise ValueError("❌ Ответ содержит некорректный код или JSON")
            files = {output_path.name: code}

        output_path.parent.mkdir(parents=True, exist_ok=True)
        for filename, content in files.items():
            Path(output_path.parent / filename).write_text(content, encoding="utf-8")

        return {"module": module_name, "patched_files": list(files.keys())}
