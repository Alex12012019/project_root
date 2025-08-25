import logging
from utils.agent_base import AgentBase
from agents.page_fetcher_agent import UniversalPageFetcher
from agents.content_analyzer_agent import ContentAnalyzerAgent
from run_prompt.run_prompt import run_prompt

log = logging.getLogger(__name__)

def extract_main_content(text: str) -> str:
    lines = text.strip().split('\n')
    cleaned = []
    
    # Ключевые слова, характерные для контента
    keep_keywords = [
        "classify", "microbiome", "challenge", "dataset", "MPEG-G",
        "metagenomic", "body site", "federated learning", "model",
        "submission", "prize", "leaderboard", "evaluation", "rules"
    ]
    
    # Удаляем явный мусор
    noise = {
        "Zindi", "Compete", "Jobs", "Learn", "Chat", "Leaderboard", "More",
        "Partners", "Meet the team", "Press", "Case studies", "Join", "Start",
        "Sign up here -->", "Webinars", "Here, have a cookie!",
        "Customise cookie preferences", "Reject cookies", "Accept all cookies",
        "Privacy Policy", "Terms of Use", "Status", "© Zindi"
    }
    
    for line in lines:
        line = line.strip()
        if not line or line in noise:
            continue
        if len(line) < 5 and not any(kw in line.lower() for kw in keep_keywords):
            continue
        if any(kw in line.lower() for kw in keep_keywords):
            cleaned.append(line)
        elif len(cleaned) > 0:  # после первого релевантного блока — можно оставить и общие абзацы
            cleaned.append(line)
    
    return '\n'.join(cleaned)

def clean_with_llm(raw_text: str, llm_client, max_tokens: int = 1000) -> str:
    prompt = f"""
Ты — эксперт по анализу веб-страниц. Твоя задача — извлечь **только основное содержимое** страницы, убрав весь "мусор".

Удали:
- Элементы навигации (например: Home, About, Login, Compete, Jobs).
- Кнопки, призывы к действию (например: Join, Sign up, Accept cookies).
- Повторяющиеся заголовки, футеры, копирайты.
- Технические сообщения (например: "You need to enable JavaScript").

Оставь:
- Описание задачи или соревнования.
- Детали задания, данные, формат ввода/вывода.
- Призы, дедлайны, правила участия.
- Оценка, ограничения ресурсов.
- Информацию о спонсорах, если она релевантна.

Верни **только очищенный текст**, без пояснений.

Вот текст страницы:

{raw_text[:30000]}  # обрезаем, если слишком длинный
""".strip()

    try:
        response = run_prompt(prompt)
        return response.strip()
    except Exception as e:
        print(f"[LLM Clean] Failed: {e}")
        return raw_text  # fallback
    
class PipelineAgent(AgentBase):
    """
    Оркестратор: объединяет PageFetcherAgent и ContentAnalyzerAgent.
    """

    def __init__(self,
                 use_selenium=True,
                 min_words=80,
                 selenium_wait=20,
                 analyzer_mode="auto",
                 load_prompts_from_db=True):
        super().__init__()
        self.fetcher = UniversalPageFetcher()
        self.analyzer = ContentAnalyzerAgent(
            mode=analyzer_mode,
            load_prompts_from_db=load_prompts_from_db
        )

    def run(self, context):
        """
        context:
          - url / urls
          - session_id
          - user_id / agent_id (для логов/кэша)
          - analyzer_mode (опционально перезаписать)
        return:
          {
            "fetch_result": {...},
            "analysis": {...}
          }
        """
        session_id = context.get("session_id", "default_session")

        # загрузка страниц
        fetch_result = self.fetcher.run(context)

        content = extract_main_content(fetch_result["content"])
        print(content)

        if fetch_result.get("status") != "ok":
            return {"status": "error", "message": fetch_result.get("message", "Ошибка загрузки")}
            
        text = content.strip()
        if not text:
            return {"status": "error", "message": "Нет текста для анализа"}

        analysis = self.analyzer.run({"text": text, "mode": context.get("mode", "competition_summary")})
        return analysis
