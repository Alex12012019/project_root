import json
from pathlib import Path
import yaml
from utils.agent_base import AgentBase
from utils.utils import is_valid_python
from utils.extract import extract_python_from_reply
from run_prompt.run_prompt import run_prompt

def load_spec_modules(spec_path: str) -> list:
    with open(spec_path, "r", encoding="utf-8") as f:
        spec = yaml.safe_load(f)
    return spec.get("modules", [])


class ModuleGenerationAgent(AgentBase):
    def run(self, context: dict) -> dict:
        module_name = context["module_name"]
        spec_path = Path(context["spec_path"])
        output_path = Path(context["output_path"])

        spec_data = load_spec_modules(spec_path)
        module_info = next((m for m in spec_data if m["name"] == module_name), None)
        if not module_info:
            raise ValueError(f"Модуль {module_name} не найден в {spec_path}")

        prompt = f"""
Ты — AutoDevAgent. Сгенерируй содержимое Python-файла run_{module_name}.py.

\U0001f4cc ЗАДАЧА: реализовать модуль {module_name} на основе:

Описание модуля:
{json.dumps(module_info, indent=2, ensure_ascii=False)}
Контракт:
{json.dumps(spec_data, indent=2, ensure_ascii=False)}
\U0001f4cc ТЕХНИЧЕСКИЕ ТРЕБОВАНИЯ:

- Используй numpy, pandas, torch, cupy при необходимости
- GPU: RTX 4060 8Gb — используй, если возможно
- Логирование: logging, не print()
- Потоковая или батч-обработка (не загружай всё в память)
- Параллелизм: joblib, ThreadPoolExecutor
- Структура: main(), if __name__ == '__main__'
- Код должен быть запускаемым

В конце кода добавь комментарии:
expected_input: '*.json'
expected_output: 'result.csv'
Ответь ТОЛЬКО валидным Python-кодом, без пояснений.
"""

        messages = context.get("history", []) + [{"role": "user", "content": prompt}]
        raw_response = run_prompt(messages)
        code = extract_python_from_reply(raw_response)

        if not is_valid_python(code):
            raise ValueError(f"❌ Синтаксические ошибки в сгенерированном коде для {module_name}")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(code, encoding="utf-8")

        return {"module": module_name, "output_file": str(output_path)}
