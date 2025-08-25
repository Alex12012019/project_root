#from run_prompt.config import config

#db_conf = config["database"]
#print(db_conf["host"], db_conf["user"])
from run_prompt.run_prompt import CONFIG_PATH
print(CONFIG_PATH)

from utils.utils import read_strategies_from_yaml, PROJECT_DIR
from agents.doc_agent import DocAgent
from agents.goal_to_spec_agent import GoalToSpecAgent
from agents.module_generation_agent import ModuleGenerationAgent
from agents.pipeline_generation_agent import PipelineGenerationAgent
from core.strategy_engine import StrategyRunner
from agents.auto_dev_agent import AutoDevAgent
from agents.wish_agent import WishAgent
from agents.page_read_agent import PageReadAgent  
from agents.request_builder_agent import RequestBuilderAgent
from agents.pipeline_agent import PipelineAgent

strategies = read_strategies_from_yaml()

def run_strategy(name):
    strategy = next(s for s in strategies if s['name'] == name)
    agent_class = {
        'DocAgent': DocAgent,
        "GoalToSpecAgent": GoalToSpecAgent,
        "ModuleGenerationAgent": ModuleGenerationAgent,
        "PipelineGenerationAgent": PipelineGenerationAgent,
        # другие агенты
    }[strategy['agent']]
    
    agent = agent_class(strategy)
    context = {"path":  PROJECT_DIR}
    return agent.run(context)

if __name__ == "__main__":
    # временно выелючена генерация документации
    #result = run_strategy("generate_docs")
    #print("Результат:", result)


    # Принудительный режим
    # 1. Суммаризация обычной страницы
    #agent = PageReadAgent(mode="default", provider="AMD QWEN")
    #result = agent.run({"url": "https://habr.com/ru/articles/935390/", "session_id": "test1"})
    #print(result)

    # 2. Анализ соревнования (автоматическое определение режима)
    #agent = PageReadAgent(mode="auto", provider="AMD QWEN")
    #result = agent.run({"url": "https://zindi.africa/competitions/mpeg-g-microbiome-classification-challenge", "session_id": "zindi1"})
    #print(result)

    # 3. Обработка сразу нескольких ссылок
    #agent = PageReadAgent(mode="auto", provider="AMD QWEN")
    #result = agent.run({
    #    "urls": [
    #        "https://zindi.africa/competitions/mpeg-g-microbiome-classification-challenge",
    #        "https://www.kaggle.com/competitions/titanic"
    #    ],
    #    "session_id": "multi_test"
    #})
    #print(result)

#    pipeline = PipelineAgent()

#    result = pipeline.run({
#        "url": "https://zindi.africa/competitions/mpeg-g-microbiome-classification-challenge",
#        "session_id": "zindi_run_01",
#        "user_id": "pipeline_user"
#    })

#    print(result)

#    result = pipeline.run({
#        "urls": "https://www.kaggle.com/competitions/titanic",
#        "session_id": "multi_run_01",
#        "user_id": "pipeline_user"
#    })

#    print("--- FETCH (combined) ---")
#    print(result)

    #"https://zindi.africa/competitions/another-competition"

    # 2. Генерируем wish-запрос
    #builder = RequestBuilderAgent()
    #wish_input = builder.run({"full_text": full_text})
    #print(wish_input)

    # 3. Отправляем в WishAgent

    wish_agent = WishAgent()
    result = wish_agent.run({
        "wish": (
            """
**ЗАДАЧА**
Напиши Python-пайплайн, который:

* Загружает данные с URL "https://zindi.africa/competitions/mpeg-g-microbiome-classification-challenge"
* Загружает HTML-содержимое страницы.
* Извлекает основную информацию:

    * заголовок (`<title>`),
    * описание (из `<meta name="description">` или первый абзац текста),
    * сам URL.
  * Форматирует данные в структурированный словарь.
* Выводит результат в виде строки в формате YAML (не сохраняя в файл).

**ВХОДНЫЕ ДАННЫЕ**

**ТРЕБОВАНИЯ**

* Язык: Python.
* Формат вывода: YAML (стандартный модуль `yaml` или `PyYAML`).
* Можешь использовать zindi API
* Нигде не использовать `ruamel.yaml`.
* Обработка каждой ссылки независимо, результаты объединяются в один YAML-документ.
* Информация выводится последовательно, начиная с первой ссылки.
* Использовать библиотеки: `requests`, `BeautifulSoup`, `PyYAML`.
* Обработка возможных ошибок (таймаут, 404, неверный HTML).
* Не требуется сохранение в файл — только вывод строки с YAML.

**ДОПОЛНИТЕЛЬНЫЕ ПРАВИЛА (очень важно!)**

1. Весь код должен быть **устойчивым к отсутствию элементов**.

   * Никогда не обращаться к атрибутам у `None`.
   * Использовать `.get("attr", "")`, `tag.text.strip() if tag else ""`.
2. Перед доступом к элементам списка/словаря всегда проверять, пустые ли они.
3. Любые потенциальные ошибки (`requests`, `BeautifulSoup`, доступ к полям) должны быть обернуты в `try/except`.
4. При ошибке или отсутствии данных возвращать **пустую строку**, но код не должен падать.
5. Не должно быть ошибок типа: `'NoneType' object has no attribute ...'`.
6. Никогда не используй pass (пустые) в функции или классе обработки ошибок
7. Если meta-теги description отсутствуют, извлеки первый абзац (<p>) страницы.
8. Никогда не оставляй description пустым — хотя бы используй fallback на первый абзац.
9. Если страница загружена, но не содержит описания (или <title> слишком общий), попробуй отрендерить её через Playwright (headless Chromium) и только после этого извлекать описание
10. try requests → если мало контента или ошибка → fallback на Playwright

⚠️ Очень важно:
1. Ответ должен быть строго в формате валидного JSON.
2. Не используй markdown-блоки (например, ```json).
3. Не добавляй никаких пояснений, текста до или после.
4. Ответ начинается с { и заканчивается }.
5. Если не можешь сформировать корректный JSON — не возвращай ничего.
6. title не должен возвращаться пустым, если он возвращается пустым - это ошибка чтения страницы

**ПРИМЕР ЖЕЛАЕМОГО РЕЗУЛЬТАТА (вывод в консоль)**

```yaml
competitions:
  - url: "https://zindi.africa/competitions/mpeg-g-microbiome-classification-challenge"
    title: "MPEG-G Microbiome Classification Challenge"
    description: "Classify microbiome samples using MPEG-G compressed genomic data."
```
            """
        ),
    })


    print(result)

    agent = GoalToSpecAgent("goal_to_spec", strategy={})
    result = agent.run(context = {
        "goal_path": "config/goal.txt",
        "spec_output": "config/spec.yaml",
        "reply_output": "config/full_reply.txt",
        "prompt_cache": "config/cached_prompt.yaml",
        "reply_cache": "config/cached_reply.yaml",
        "example_script": "config/example_single.py"
    })

    print(result)

    #agent = ModuleGenerationAgent("module_generate", {})
    #result = agent.run({
    #    "module_name": "scraping_news",
    #    "spec_path": "config/spec.yaml",
    #    "output_path": "generated_v2/run_scraping_news.py"
    #})

    #print(result)    

    context = {
        "spec_path": "config/spec.yaml",
        "site_tree_path": "config/site_tree.json",
        "output_dir": "generated_v2",
        "example_script": "config/example_single.py"
    }

    agent = PipelineGenerationAgent("pipeline_generate", {})
    result = agent.run(context)


    #agent = AutoDevAgent()
    #result = agent.run(context={
    #    "template_dir": "custom/template",
    #    "work_dir": "workspace/fix1",
    #    "fixlog_dir": "logs/fix1",
    #    "max_attempts": 10,
    #    "max_lines_per_file": 300
    #})

    runner = StrategyRunner()
    result = runner.run(
        strategy_name="auto_fix",
        context={
            "goal_path": "config/goal.txt",
            "spec_output": "config/spec.yaml",
            "reply_output": "config/full_reply.txt",
            "prompt_cache": "config/cached_prompt.yaml",
            "reply_cache": "config/cached_reply.yaml",
            "example_script": "config/example_single.py",
            # Эти пути теперь могут отличаться — нет жёсткой привязки
            "spec_file": "config/spec.yaml",  # переопределён
            "final_modules_dir": "output/generated_v2",
            "module_generated_dir": "generated_v2"
        }
    )
    print("🎯 Результат автофикса:", result)