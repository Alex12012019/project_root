# agents/goal_to_spec_agent.py

import yaml
import os
from pathlib import Path
from utils.agent_base import AgentBase
from utils.utils import hash_string
from utils.extract import extract_yaml_and_pyhon_from_reply
from run_prompt.run_prompt import run_prompt

class GoalToSpecAgent(AgentBase):
    def detect_goal_type(self, goal_text: str) -> str:
        lowered = goal_text.lower()
        if "модули:" in lowered or "pipeline_order" in lowered:
            return "multi"
        if "выполняет полный пайплайн" in lowered or "единый скрипт" in lowered:
            return "pipeline"
        return "single"

    def generate_dynamic_prompt(self, goal_text: str, goal_type: str) -> str:
        if goal_type == "single":
            return f"""
На основе следующего описания задачи сгенерируй **один Python-скрипт** и **YAML-описание** модуля.

{goal_text}

Требования:
- Python-код должен выполнять всю описанную логику;
- YAML описывает входы/выходы (input_path, output_path и т.д.);
- Без заглушек и недописанных функций;
- Верни результат в формате:
```yaml
# YAML
...

# Python
...
```"""
        elif goal_type == "multi":
            return f"""
На основе следующего описания задачи разбей её на модули. Для каждого:

создай YAML описание (имя, input/output, описание);

кратко опиши его функцию.

{goal_text}

Верни результат в следующем формате:
pipeline_order: [...]
modules:
  - name: ...
    input_path: ...
    output_path: ...
    ..."""
        elif goal_type == "pipeline":
            return f"""
На основе следующего описания задачи сгенерируй единый скрипт пайплайна и YAML описание всей системы.

{goal_text}

Требования:

Код и YAML описывают все этапы обработки;

Не использовать заглушки;

Вернуть результат как YAML и Python в одном ответе.

Не добавляй комментарии (# ...) внутри списков dependencies в YAML."""
        raise ValueError(f"Неизвестный тип задачи: {goal_type}")

    def run(self, context: dict = None) -> dict:
        goal_path = Path(context["goal_path"])
        spec_path = Path(context["spec_output"])
        reply_path = Path(context["reply_output"])
        prompt_cache_path = Path(context["prompt_cache"])
        reply_cache_path = Path(context["reply_cache"])
        example_script_path = Path(context["example_script"])

        if not goal_path.exists():
            return {"error": f"goal.txt not found at {goal_path}"}

        goal = goal_path.read_text(encoding="utf-8").strip()
        goal_type = self.detect_goal_type(goal)
        print(f"🔍 Предполагаемый тип задачи: {goal_type}")

        final_prompt = self.generate_dynamic_prompt(goal, goal_type)
        prompt_hash = hash_string(final_prompt)

        # Кэш
        if prompt_cache_path.exists() and reply_cache_path.exists():
            cached = yaml.safe_load(prompt_cache_path.read_text())
            if cached.get("hash") == prompt_hash:
                print("✅ Используется кэшированный ответ.")
                reply = reply_cache_path.read_text(encoding="utf-8")
            else:
                reply = run_prompt([{"role": "user", "content": final_prompt}])
        else:
            reply = run_prompt([{"role": "user", "content": final_prompt}])

        reply_path.write_text(reply, encoding="utf-8")
        prompt_cache_path.write_text(yaml.dump({"hash": prompt_hash}, allow_unicode=True), encoding="utf-8")
        reply_cache_path.write_text(reply, encoding="utf-8")

        MAX_RETRIES = 3
        retry = 0
        blocks = extract_yaml_and_pyhon_from_reply(reply)
        yaml_text = blocks.get("yaml")
        python_text = blocks.get("python")

        while not yaml_text and retry < MAX_RETRIES:
            print(f"⚠️ YAML не найден. Попытка {retry + 1} перегенерации...")
            reply = run_prompt([{"role": "user", "content": final_prompt}])
            blocks = extract_yaml_and_pyhon_from_reply(reply)
            yaml_text = blocks.get("yaml")
            python_text = blocks.get("python")
            retry += 1

        if not yaml_text:
            return {"error": "yaml_missing"}

        try:
            spec = yaml.safe_load(yaml_text)
        except Exception as e:
            return {"error": "yaml_parse_error", "exception": str(e), "raw_yaml": yaml_text}

        if goal_type == "single" and "modules" not in spec:
            print("🧩 Оборачиваем spec в фиктивный модуль (режим single)")
            single_module = {
                "name": "single_module",
                "input_path": spec.get("input_path", ""),
                "output_path": spec.get("output_path", ""),
                "description": spec.get("description", "Единый модуль single_module")
            }
            spec = {
                "pipeline_order": ["single_module"],
                "modules": [single_module]
            }

        if example_script_path.exists():
            os.remove(example_script_path)

        if goal_type == "single" and python_text:
            try:
                print(f"💾 Сохраняем Python скрипт в {example_script_path}")
                example_script_path.write_text(python_text, encoding="utf-8")
            except UnicodeEncodeError:
                example_script_path.write_text(python_text, encoding="latin1")

        for module in spec.get("modules", []):
            for key in ["input_path", "output_path"]:
                val = module.get(key)
                if not val or str(val).lower() == "null":
                    module.pop(key, None)
                elif not str(val).startswith("${DATA_DIR}"):
                    module[key] = f"${{DATA_DIR}}/{val.lstrip('./')}"

        print("\n📄 Содержимое YAML:\n", yaml.dump(spec, sort_keys=False, allow_unicode=True))
        spec_path.write_text(yaml.dump(spec, sort_keys=False, allow_unicode=True), encoding="utf-8")



        return {
            "goal_type": goal_type,
            "spec_path": str(spec_path),
            "python_saved": goal_type == "single" and bool(python_text),
            "modules": spec.get("modules", [])
        }
