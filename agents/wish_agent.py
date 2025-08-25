# 📁 agents/wish_agent.py
from utils.agent_base import AgentBase
from utils.utils import CONFIG_DIR
import os
import json
from run_prompt.run_prompt import run_prompt

class WishAgent(AgentBase):
    def __init__(self):
        super().__init__()
        self.requirements = [
            "Запрос должен содержать чёткую цель (что именно нужно получить).",
            "Должно быть указано, в каком виде должен быть результат (код, текст, план и т.д.).",
            "Нужно указать ограничения или условия (например, язык программирования, ограничения по времени или ресурсам).",
            "При необходимости — входные данные или контекст задачи.",
            "Если есть примеры желаемого результата — указать их."
        ]

    def validate_request(self, user_request):
        """Валидация запроса через LLM с гарантированным корректным JSON-ответом."""
        validation_prompt = [
            {"role": "system", "content": "Ты помощник, который проверяет, соответствует ли пользовательский запрос требованиям."},
            {"role": "user", "content": (
                f"Требования к запросу:\n{chr(10).join(f'- {r}' for r in self.requirements)}\n\n"
                f"Запрос пользователя:\n{user_request}\n\n"
                "Ответь **только** JSON-объектом с двумя полями: "
                "\"valid\" (true или false) и \"missing\" (список недостающих требований). "
                "Если запрос корректен, верни {\"valid\": true, \"missing\": []}."
            )}
        ]
        try:
            content = run_prompt(validation_prompt, temperature=0)
            if not content.strip():
                # Пустой ответ
                raise ValueError("Пустой ответ от модели")

            try:
                data = json.loads(content)
            except json.JSONDecodeError as e:
                # Ответ есть, но не JSON
                return {
                    "valid": False,
                    "missing": [
                        f"Ответ модели не является корректным JSON: {str(e)}",
                        f"Оригинальный ответ модели: {content.strip()[:300]}..."
                    ]
                }
            # Проверка наличия обязательных полей
            if "valid" not in data or "missing" not in data:
                return {
                    "valid": False,
                    "missing": [
                        "Ответ модели не содержит нужных полей 'valid' и 'missing'.",
                        f"Ответ: {content.strip()[:300]}..."
                    ]
                }
            return data
        except Exception as e:
            return {
                "valid": False,
                "missing": [f"Ошибка при валидации запроса: {str(e)}"]
            }

    def save_goal_txt(self, goal_text: str):
        path = os.path.join(CONFIG_DIR, "goal.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(goal_text)

    def clean_goal_text(self, full_text: str) -> str:
        """
        Извлекает содержимое goal.txt между первыми и последними разделителями "---".
        Убирает любые вводные или завершающие описания.
        """
        # Разбиваем по строкам
        lines = full_text.splitlines()

        # Находим первый индекс строки с '---'
        try:
            start_idx = next(i for i, line in enumerate(lines) if line.strip() == "---")
        except StopIteration:
            start_idx = 0  # Если разделителей нет — возвращаем весь текст

        # Находим последний индекс строки с '---'
        try:
            end_idx = len(lines) - 1 - next(i for i, line in enumerate(reversed(lines)) if line.strip() == "---")
        except StopIteration:
            end_idx = len(lines)  # Если разделителей нет — возвращаем весь текст

        # Выделяем только содержимое между разделителями
        cleaned_lines = lines[start_idx + 1 : end_idx]

        # Возвращаем как строку
        return "\n".join(cleaned_lines).strip()

    def run(self, context):
        user_request = context.get("wish", "").strip()
        if not user_request:
            return {"error": "Пустой запрос. Пожалуйста, сформулируйте, что вы хотите получить."}

        validation_result = self.validate_request(user_request)
        if not validation_result.get("valid", False):
            return {
                "error": "Запрос не соответствует требованиям.",
                "missing": validation_result.get("missing", [])
            }

        # Если запрос прошёл валидацию — начинаем цепочку "от простого к сложному"
        prompts = [
            {"role": "system", "content": "Ты помощник, который помогает развивать простой запрос в более детализированный."},
            {"role": "user", "content": f"Начальный простой запрос:\n{user_request}\n\nСначала сделай его средним по детализации."}
        ]
        medium_request = run_prompt(prompts)

        prompts.append({"role": "assistant", "content": medium_request})
        prompts.append({"role": "user", "content": "Теперь сделай этот запрос максимально сложным и детализированным."})
        complex_request = run_prompt(prompts)

        # Сохраняем цепочку
        save_path = os.path.join(CONFIG_DIR, "wish_history.json")
        history = []
        if os.path.exists(save_path):
            with open(save_path, "r", encoding="utf-8") as f:
                history = json.load(f)

        history.append({
            "simple": user_request,
            "medium": medium_request,
            "complex": complex_request
        })

        with open(save_path, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)

        # после получения complex_request
        cleaned_text = self.clean_goal_text(complex_request)
        self.save_goal_txt(cleaned_text)

        return {
            "simple": user_request,
            "medium": medium_request,
            "complex": complex_request
        }
