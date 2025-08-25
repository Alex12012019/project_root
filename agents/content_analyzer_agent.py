import os
import json
import logging
from typing import Optional, Dict, Any

from utils.agent_base import AgentBase
from run_prompt.run_prompt import run_prompt, get_pg_connection  # get_pg_connection вы перенесли в run_prompt.py

log = logging.getLogger(__name__)


class ContentAnalyzerAgent(AgentBase):
    """
    Только анализ текста:
      - принимает 'text' / 'texts' / 'fetch_result'
      - mode: 'default' (summary), 'competition_summary', 'auto'
      - промпты пытается взять из БД (table: prompts.name -> content, шаблон .format(page_text=...))
      - вызывает LLM через run_prompt(...)
      - сохраняет summary.txt / goal.txt в conversations/<session_id>/
    """

    def __init__(self,
                 mode: str = "auto",
                 auto_detect_competition: bool = True,
                 load_prompts_from_db: bool = True):
        super().__init__()
        self.mode = mode
        self.auto_detect_competition = auto_detect_competition
        self.load_prompts_from_db = load_prompts_from_db

    # -------------- Base API --------------
    def run(self, context):
        """
        context:
          - text: str (один текст)        ИЛИ
          - texts: [str, ...]             ИЛИ
          - fetch_result: { "items": [...], "combined_text": "..." }  # из PageFetcherAgent
          - session_id: "..."
          - user_id, agent_id (опционально, для логов/кэша)
        """
        session_id = context.get("session_id", "default_session")
        user_id = context.get("user_id", "content_analyzer")
        agent_id = context.get("agent_id")

        texts = self._extract_texts_from_context(context)
        results = []

        out_dir = os.path.join("conversations", session_id)
        os.makedirs(out_dir, exist_ok=True)

        for i, text in enumerate(texts, 1):
            m = self._choose_mode(text)
            prompt = self._build_prompt(m, text)

            # LLM
            response = run_prompt(
                messages=[{"role": "user", "content": prompt}],
            )

            # сохранение
            if m == "competition_summary":
                # пробуем распарсить JSON и отформатировать goal.txt
                formatted = self._format_goal_from_json(response)
                fname = "goal.txt" if len(texts) == 1 else f"goal_{i:02d}.txt"
                with open(os.path.join(out_dir, fname), "w", encoding="utf-8") as f:
                    f.write(formatted)
                results.append({"mode": m, "raw": response, "formatted": formatted})
            else:
                fname = "summary.txt" if len(texts) == 1 else f"summary_{i:02d}.txt"
                with open(os.path.join(out_dir, fname), "w", encoding="utf-8") as f:
                    f.write(response)
                results.append({"mode": m, "raw": response})

        if not results:
            return {
                "status": "error",
                "message": "Нет текста для анализа",
                "results": []
            }

        return results if len(results) > 1 else results[0]

    # -------------- Inputs --------------
    def _extract_texts_from_context(self, context) -> list[str]:
        if "text" in context and context["text"]:
            return [context["text"]]
        if "texts" in context and context["texts"]:
            return [t for t in context["texts"] if t]
        fr = context.get("fetch_result")
        if fr and isinstance(fr, dict) and "items" in fr:
            return [it.get("text", "") for it in fr["items"] if it.get("text")]
        if fr and isinstance(fr, dict) and "combined_text" in fr and fr["combined_text"]:
            return [fr["combined_text"]]
        return []

    # -------------- Mode / Prompts --------------
    def _choose_mode(self, text: str) -> str:
        if self.mode in ("default", "competition_summary"):
            return self.mode
        if self.mode == "auto" and self.auto_detect_competition:
            tl = (text or "").lower()
            keys = ["dataset", "submission", "evaluation", "leaderboard", "metric", "competition", "challenge", "train.csv", "test.csv"]
            return "competition_summary" if any(k in tl for k in keys) else "default"
        return "default"

    def _build_prompt(self, mode: str, page_text: str) -> str:
        db_tpl = self._get_prompt_from_db("competition_summary" if mode == "competition_summary" else "summary")
        if db_tpl:
            try:
                return db_tpl.format(page_text=page_text)
            except Exception as e:
                log.warning(f"Prompt format error, fallback to default: {e}")

        if mode == "competition_summary":
            return (
                "Ты — помощник по анализу соревнований по Data Science и машинному обучению.\n"
                "Выдели ключевую информацию и верни строго JSON:\n"
                "{\n"
                '  "goal": "",\n'
                '  "constraints": [],\n'
                '  "datasets": {"train": "", "test": "", "sample_submission": ""},\n'
                '  "evaluation": "",\n'
                '  "deadlines": "",\n'
                '  "notes": ""\n'
                "}\n\n"
                f'Текст страницы:\n""" {page_text} """\n'
            )
        else:
            return (
                "Сделай краткое структурированное резюме веб-страницы. Верни чистый текст без JSON.\n\n"
                f'Текст страницы:\n""" {page_text} """\n'
            )

    def _get_prompt_from_db(self, name: str) -> Optional[str]:
        if not self.load_prompts_from_db:
            return None
        try:
            conn = get_pg_connection(raw=True)
            with conn.cursor() as cur:
                cur.execute("SELECT content FROM prompts WHERE name = %s LIMIT 1;", (name,))
                row = cur.fetchone()
            conn.close()
            return row[0] if row else None
        except Exception as e:
            log.warning(f"DB prompt fetch failed for '{name}': {e}")
            return None

    # -------------- Formatting --------------
    def _format_goal_from_json(self, raw: str) -> str:
        try:
            data = json.loads(raw)
        except Exception as e:
            return f"[Ошибка парсинга JSON: {e}]\n\n{raw}"

        def get(d: Dict[str, Any], k: str, default=""):
            v = d.get(k)
            return v if v is not None else default

        lines = []
        goal = get(data, "goal", "")
        if goal:
            lines.append("GOAL:\n" + goal + "\n")

        constraints = get(data, "constraints", [])
        if constraints:
            lines.append("CONSTRAINTS:")
            for c in constraints:
                lines.append(f"- {c}")
            lines.append("")

        datasets = get(data, "datasets", {})
        if datasets and any(datasets.values()):
            lines.append("DATASETS:")
            if datasets.get("train"): lines.append(f"Train: {datasets['train']}")
            if datasets.get("test"): lines.append(f"Test: {datasets['test']}")
            if datasets.get("sample_submission"): lines.append(f"Sample Submission: {datasets['sample_submission']}")
            lines.append("")

        evaluation = get(data, "evaluation", "")
        if evaluation:
            lines.append("EVALUATION:\n" + evaluation + "\n")

        deadlines = get(data, "deadlines", "")
        if deadlines:
            lines.append("DEADLINES:\n" + deadlines + "\n")

        notes = get(data, "notes", "")
        if notes:
            lines.append("NOTES:\n" + notes + "\n")

        return "\n".join(lines) if lines else raw
