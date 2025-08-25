# agents/doc_agent.py
import os
from pathlib import Path
from fnmatch import fnmatch
from utils.agent_base import AgentBase
from run_prompt.run_prompt import run_prompt

class DocAgent(AgentBase):
    def __init__(self, strategy: dict):
        super().__init__(name="DocAgent", strategy=strategy)

        # Список исключаемых директорий
        self.ignore_dirs = {
            "__pycache__", ".git", ".idea", ".vscode", "venv",
            "env", "logs", "tmp", "build", "dist", ".mypy_cache",
            "generated_v2", "FixLog", "data", "tests","cache","Template"
        }

        # Список исключаемых файлов (паттерны)
        self.ignore_files = [
            "*.log", "*.tmp", "*.generated.*", "README.generated.md"
        ]

    def _collect_files(self, root_path, extensions=(".py", ".md", ".yaml", ".yml")):
        """Обходит директорию и собирает пути к нужным файлам, игнорируя лишнее."""
        files = []
        root_path = Path(root_path)
        for path in root_path.rglob("*"):
            if path.is_file():
                # Пропускаем файлы по паттернам
                if any(fnmatch(path.name, pat) for pat in self.ignore_files):
                    continue
                # Пропускаем директории по имени
                if any(part in self.ignore_dirs for part in path.parts):
                    continue
                # Фильтруем по расширениям
                if path.suffix.lower() in extensions:
                    files.append(path)
        return files

    def _read_file(self, file_path):
        """Читает файл и возвращает содержимое."""
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                return f.read()
        except Exception as e:
            return f"<Error reading file {file_path}: {e}>"

    def _split_into_chunks(self, text, max_chars=5000):
        """Делит длинный текст на чанки."""
        return [text[i:i + max_chars] for i in range(0, len(text), max_chars)]

    def run(self, context):
        # Получаем путь или список файлов
        target = context.get("path") or context.get("files", [])
        
        if isinstance(target, (str, Path)) and os.path.isdir(target):
            files = self._collect_files(target)
        elif isinstance(target, list):
            files = [Path(f) for f in target if Path(f).exists()]
        else:
            return {"error": "No valid path or file list provided."}

        documentation_parts = []
        for file_path in files:
            content = self._read_file(file_path)
            chunks = self._split_into_chunks(content)

            for idx, chunk in enumerate(chunks, start=1):
                system_message = {
                    "role": "system",
                    "content": "Ты — ассистент, который создает понятную и структурированную документацию по коду."
                }
                user_message = {
                    "role": "user",
                    "content": (
                        f"Проанализируй код из файла {file_path} (часть {idx}/{len(chunks)}):\n"
                        f"{chunk}\n\n"
                        "Сформируй описание функций, классов, модулей и архитектуры проекта."
                    )
                }

                result_text = run_prompt(
                    messages=[system_message, user_message],
                    temperature=0.3
                )
                documentation_parts.append(result_text)

        # Объединяем результаты
        full_documentation = "\n\n".join(documentation_parts)

        # Сохраняем
        output_path = "README.generated.md"
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(full_documentation)

        return {
            "output_file": output_path,
            "content_preview": full_documentation[:500],
            "total_files": len(files)
        }
