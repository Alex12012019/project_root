import json
import re
from utils.agent_base import AgentBase
from run_prompt.run_prompt import run_prompt

class RequestBuilderAgent(AgentBase):
    def run(self, context):
        """
        context:
          - full_text (str) — полный текст для анализа
          - web_result (dict) — результат от WebSummaryAgent (может содержать 'full_text' или список секций)
          - language (str) — язык анализа (по умолчанию ru)
        """
        # 1. Извлекаем текст для анализа
        full_text = context.get("full_text")
        web_result = context.get("web_result")
        language = context.get("language", "ru")

        if not full_text:
            if web_result:
                # Если в web_result один URL
                if isinstance(web_result, dict) and "sections" in web_result:
                    full_text = "\n\n".join(
                        f"{sec['heading']}\n{sec['content']}" 
                        for sec in web_result.get("sections", [])
                    )
                # Если web_result словарь {url: {...}, url: {...}}
                elif isinstance(web_result, dict):
                    texts = []
                    for _, page_data in web_result.items():
                        if isinstance(page_data, dict) and "sections" in page_data:
                            page_text = "\n\n".join(
                                f"{sec['heading']}\n{sec['content']}"
                                for sec in page_data.get("sections", [])
                            )
                            texts.append(page_text)
                    full_text = "\n\n".join(texts)

        if not full_text or not full_text.strip():
            return {"error": "Нет текста для анализа. Передайте full_text или web_result."}

        # 2. Формируем запрос к LLM для анализа
        system_msg = {
            "role": "system",
            "content": "Ты — аналитик, который извлекает ключевые параметры задачи машинного обучения в формате JSON."
        }
        user_msg = {
            "role": "user",
            "content": (
                f"Проанализируй следующий текст и выдели:\n"
                f"- Чёткую цель (goal)\n"
                f"- Ограничения (constraints) как список\n"
                f"- Формат данных (data_format)\n\n"
                f"Верни результат строго в JSON формате без комментариев.\n\n"
                f"Текст для анализа:\n{full_text}"
            )
        }

        try:
            analysis_raw = run_prompt([system_msg, user_msg], temperature=0.1)
        except Exception as e:
            return {"error": f"Ошибка при вызове LLM: {e}"}

        # 3. Чистим JSON от markdown-обёрток
        try:
            cleaned = re.sub(r"^```[a-zA-Z]*\n", "", analysis_raw.strip())
            cleaned = re.sub(r"\n```$", "", cleaned)
            analysis = json.loads(cleaned)
        except Exception:
            return {"error": f"Не удалось распарсить JSON анализа: {analysis_raw}"}

        # 4. Проверка ключей
        if not all(k in analysis for k in ["goal", "constraints", "data_format"]):
            return {"error": "JSON не содержит все необходимые ключи: goal, constraints, data_format"}

        return analysis
