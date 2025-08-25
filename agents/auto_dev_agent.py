# 📁 auto_dev_agent.py — модернизировано: context-driven, без жёстких путей
import subprocess
import os
import json
import time
from pathlib import Path
import re
import shutil
from datetime import datetime
import ast
from utils.utils import generate_dockerfile_from_code, safe_write_text, get_module_info, safe_read_text, read_and_clear_directory
from utils.extract import extract_json_from_model_response, extract_python_from_reply
from utils.agent_base import AgentBase  # Импортируем базовый класс
from core.contract_checker import ContractCheckerAgent
import yaml
from run_prompt.run_prompt import run_prompt


class AutoDevAgent(AgentBase):
    def __init__(self):
        super().__init__()  # Вызов родительского __init__
        self.history = []
        self.arch_history = []
        self.attempts = 0
        self.max_attempts = 20
        self.modified_by_model = False
        self.successful_attempt = None

    def docker_build(self, work_dir: Path):
        try:
            result = subprocess.run(
                ["docker", "compose", "build"],
                cwd=work_dir,
                check=True,
                capture_output=True,
                text=True
            )
            return True, result.stdout
        except subprocess.CalledProcessError as e:
            return False, e.stdout + e.stderr

    def docker_run(self, work_dir: Path):
        try:
            process = subprocess.Popen(
                ["docker", "compose", "run", "--rm", "faiss"],
                cwd=work_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True
            )
            stdout, _ = process.communicate(timeout=300)
            return process.returncode == 0, stdout
        except subprocess.TimeoutExpired:
            process.kill()
            print("Процесс выполнения Docker остановлен через 5 мин - возможное зависание")
            return False, "Timeout after 5 minutes"
        except Exception as e:
            return False, str(e)
    
    def write_files(self, updates, work_dir: Path):
        self.modified_by_model = True
        for filename, content in updates.items():
            try:
                path = work_dir / filename
                path.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(content, list):
                    content = "\n".join(content)
                elif isinstance(content, dict):
                    if "content" in content:
                        content = content["content"]
                    elif len(content) == 1:
                        inner = list(content.values())[0]
                        content = inner.get("content", str(inner))
                    else:
                        content = str(content)
                elif not isinstance(content, str):
                    content = str(content)
                path.write_text(content, encoding="utf-8")
            except Exception as e:
                with open("write_errors.log", "a", encoding="utf-8") as logf:
                    logf.write(f"[{datetime.now()}] write_files error: {filename}\n{e}\n\n")

    def analyze_structure(self, code: str) -> str:
        try:
            tree = ast.parse(code)
            summary = []
            for node in tree.body:
                if isinstance(node, ast.FunctionDef):
                    args = [arg.arg for arg in node.args.args]
                    summary.append(f"- Функция: {node.name}({', '.join(args)})")
                elif isinstance(node, ast.ClassDef):
                    summary.append(f"- Класс: {node.name}")
                    for item in node.body:
                        if isinstance(item, ast.FunctionDef):
                            args = [arg.arg for arg in item.args.args]
                            summary.append(f"  - Метод: {item.name}({', '.join(args)})")
            return "\n".join(summary)
        except Exception as e:
            return f"[анализ недоступен: {e}]"

    def get_dockerfile_copy_sources_with_content(self, work_dir: Path, max_lines: int = 1000):
        dockerfile_path = work_dir / "Dockerfile"
        result = {}
        if not dockerfile_path.exists():
            return result

        for line in dockerfile_path.read_text(encoding="utf-8").splitlines():
            if not line.strip().startswith("COPY"):
                continue
            parts = line.split()
            if len(parts) < 3:
                continue
            src_relative = parts[1]
            src_path = (work_dir / src_relative).resolve()
            if src_path.is_file() and src_path.suffix == ".py":
                lines = src_path.read_text(encoding="utf-8").splitlines()
                if len(lines) > max_lines:
                    print(f"⛔ Файл {src_relative} превышает {max_lines} строк. Прерывание.")
                    raise RuntimeError(f"File {src_path} exceeds {max_lines} lines.")
                result[src_relative] = "\n".join(lines)
            elif src_path.is_dir():
                for py_file in src_path.rglob("*.py"):
                    lines = py_file.read_text(encoding="utf-8").splitlines()
                    if len(lines) > max_lines:
                        print(f"⛔ Файл {py_file} превышает {max_lines} строк. Прерывание.")
                        raise RuntimeError(f"File {src_path} exceeds {max_lines} lines.")
                    rel = py_file.relative_to(work_dir)
                    result[str(rel)] = "\n".join(lines)
        return result

    def send_to_model(self, error_text, work_dir: Path, module_name, spec_file):
        files_info = self.get_dockerfile_copy_sources_with_content(work_dir)
        structure_info = ""
        for fname, content in files_info.items():
            structure_info += f"📄 {fname} — структура:\n" + self.analyze_structure(content) + "\n\n"


        # Читаем spec.yaml для этого модуля
        spec_info = get_module_info(module_name)
        print(spec_info)
        spec_text = ""
        if spec_info:
            spec_text = f"📜 Описание модуля из spec.yaml:\n{yaml.dump(spec_info, allow_unicode=True)}\n\n"

        Dockerfile = safe_read_text(work_dir / "Dockerfile")

        if Dockerfile:
            spec_text += f"📜 Dockerfile:\n{yaml.dump(Dockerfile, allow_unicode=True)}\n\n"

        pipelene = safe_read_text(work_dir / "pipeline.py")

        if pipelene:
            spec_text += f"📜 Программа:\n{yaml.dump(pipelene, allow_unicode=True)}\n\n"

        user_msg = f"{spec_text}🔧 Анализ структуры кода:\n{structure_info}\n\n"
        user_msg += f"🛠️ Ошибка:\n{error_text}\n\n"

        #messages = self.history + [{"role": "user", "content": user_msg}]


        # читаем, если есть дополнительную информацию об ошибках для передачи архитектору
        add_info = read_and_clear_directory("/home/alex/tmp/additional")
        print(add_info)
        if add_info:
            user_msg += f"🛠️ Список дополнительной информации из additional:\n{add_info}\n\n"


        messages = self.arch_history + [
            {"role": "user", "content": user_msg}
        ]

        print(messages)

        try:
            content = run_prompt(messages, temperature=0.7, cache_on = False)
        except Exception as e:
            print(f"⚠️ Ошибка вызова модели: {e}")
            content = ""

        print("************************************************************")
        print(content)

        messages = self.arch_history + [
            {"role": "assistant", "content": user_msg}
        ]



        gen_prompt = """
Ты – Генератор. 
Тебе на вход подаются:
1. Чек-лист от Архитектора (список ошибок, улучшений и приоритетов).
2. Текущий исходный код проекта.

Задача: исправить код согласно чек-листу.

Формат ответа:
- Внеси исправления прямо в код.
- Если нужно что-то добавить (например тесты, документацию, логирование) – добавь.
- Не удаляй существующую рабочую логику без причины.
- В конце добавь краткий список сделанных изменений (чек против пункта архитектора).

Отвечай только исправленным кодом и списком изменений.
"""

        spec_text = ""
        if pipelene:
            spec_text = f"📜 Программа:\n{yaml.dump(pipelene, allow_unicode=True)}\n\n"

        spec_text += f"Вот чек лист от Архитектора для устранения замечаний по программе:\n\n{content}\n "

        user_msg = f"{spec_text}\n\n"

        messages = [
            {"role": "system", "content": gen_prompt},
            {"role": "user", "content": user_msg}
        ]

        try:
            content = run_prompt(messages, temperature=0.3, cache_on = False)
        except Exception as e:
            print(f"⚠️ Ошибка вызова модели: {e}")
            content = ""

        print("************************************************************")
        print(content)

        files_json = None
        try:
            files_json = extract_python_from_reply(content)
        except Exception as e:
            print(f"⚠️ Ошибка разбора JSON: {e}")

        attempt_dir = Path("FixLog") / f"attempt_{self.attempts:02d}"
        attempt_dir.mkdir(parents=True, exist_ok=True)
        with open(attempt_dir / "llm_response.json", "w", encoding="utf-8") as f:
            json.dump({"raw_content": content or "EMPTY", "parsed": files_json}, f, indent=2, ensure_ascii=False)

        return {"pipeline.py": files_json}

    def snapshot_attempt(self, build_log: str, run_log: str, work_dir: Path):
        attempt_dir = Path("FixLog") / f"attempt_{self.attempts:02d}"
        if attempt_dir.exists():
            shutil.rmtree(attempt_dir)
        attempt_dir.mkdir(parents=True)
        (attempt_dir / "build.log").write_text(build_log, encoding="utf-8")
        (attempt_dir / "run.log").write_text(run_log, encoding="utf-8")
        shutil.copytree(work_dir, attempt_dir / "workspace")

    def write_result(self, status: str, error_msg: str = None):
        result_file = Path("FixLog") / "result.json"
        result_file.parent.mkdir(parents=True, exist_ok=True)
        result = {
            "status": status,
            "total_attempts": self.attempts,
            "successful_attempt": self.successful_attempt,
            "template_updated": bool(self.successful_attempt is not None),
            "error": error_msg,
            "timestamp": datetime.now().isoformat()
        }
        result_file.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    def are_both_files_non_empty(self, python_file_path):
            if not python_file_path.exists():
                print(f"❌ Файл {python_file_path} не найден.")
                return False

            code = python_file_path.read_text(encoding="utf-8")
            
            arch_prompt = """
                Ты - опытный программист на Python
            """
            messages = [
                {"role": "system", "content": arch_prompt},
                {"role": "user", "content": f"Определи имя файла и путь к нему который получается в результате работы программы, ответ выведи одной строкой:\n {code}"}
            ]

            print(messages)


            try:
                content = run_prompt(messages, 0)
            except Exception as e:
                print(f"⚠️ Ошибка вызова модели: {e}")
                content = ""

            print("*******************************************")
            print(content)
            check_file = Path("/home/alex/tmp") / content[2:]
            print(check_file)

            data = check_file.read_text(encoding="utf-8")

            arch_prompt = """
                Ты - опытный программист на Python
            """
            messages = [
                {"role": "system", "content": arch_prompt},
                {"role": "user", "content": f"У тебя есть содержимое файла, который формируется программой, вот его содержимое:\n{content}\n{data}]\n\n.  Определи есть ли там необходимые двнные, ответ дай одним значением без комментариев: True - все хорошо, False - иначе\n Вот сама программа\n{code}"}
            ]

            print(messages)


            try:
                content = run_prompt(messages, 0)
            except Exception as e:
                print(f"⚠️ Ошибка вызова модели: {e}")
                content = ""

            print("*******************************************")
            print(content)
            res = content == "True"
            print(res)

            return res

    def docker_error_analyze(self, error_text, work_dir: Path ):
        # добавляем анализ лога на имеющиеся ошибки докера - бывает не хватает связанных библиотек
        # 1. Этап проверка на необходимость корректировки Dockerfile
        # 2. Если необходимо - генерация нового Dockerfile

        spec_text = ""

        Dockerfile = safe_read_text(work_dir / "Dockerfile")

        if Dockerfile:
            spec_text += f"📜 Dockerfile:\n{yaml.dump(Dockerfile, allow_unicode=True)}\n\n"

        pipelene = safe_read_text(work_dir / "pipeline.py")

        if pipelene:
            spec_text += f"📜 Программа:\n{yaml.dump(pipelene, allow_unicode=True)}\n\n"

        user_msg = f"{spec_text}\n\n"
        user_msg += f"🛠️ Ошибка:\n{error_text}\n\n"

        check_prompt = """
Ты выступаешь как генератор Dockerfile. 
Тебе передают исходный Python-файл и список неизменных частей будущего Dockerfile.

Твоя задача:
1. Проанализировать переданный Python-файл: определить, какие внешние зависимости нужны (через import, requirements.txt, setup.cfg, pyproject.toml, если есть), проверь отсутствие ошибок в логах (например требование установки Chrome/Chromium или что-то подобное) содержит ли он синтаксические ошибки.
2. Учти ошибки и предупреждения, которые будут приложены ниже - в них могут содержаться не учтенные тобой модули, требующие установки
3. На выходе выдай, без пояснений:
- только 0, если есть синтаксические ошибки в файле
- только 1, если есть дополнительные зависимости, которые не учтены в текущем Dockerfile и нет ошибок в Python-файле. 
- в ином случае - 2.
"""

        messages = [
            {"role": "system", "content": check_prompt},
            {"role": "user", "content": user_msg}
        ]

        try:
            content = run_prompt(messages, temperature=0)
        except Exception as e:
            print(f"⚠️ Ошибка вызова модели: {e}")
            content = ""

        print("************************************************************")
        print(content)

        if content != '1':
            return content

        check_prompt = """
Ты выступаешь как генератор Dockerfile. 
Тебе передают исходный Python-файл и список неизменных частей будущего Dockerfile.

Твоя задача:
1. Проанализировать переданный Python-файл: определить, какие внешние зависимости нужны (через import, requirements.txt, setup.cfg, pyproject.toml, если есть).
2. Использовать фиксированные базовые инструкции, которые нельзя менять:
   - FROM docker.io/nvidia/cuda:12.4.1-runtime-ubuntu22.04
   - RUN apt-get update && apt-get install -y \\
       python3 python3-pip build-essential wget git \\
       && apt-get clean
   - WORKDIR /app
   - RUN pip3 install --upgrade pip
   - COPY pipeline.py .
   - CMD ["python3", "/app/pipeline.py"]

3. Между шагом обновления pip и COPY добавь установку всех необходимых Python-библиотек:
   - Если есть файл requirements.txt → скопировать его и установить через `pip install -r requirements.txt`.
   - Если requirements.txt нет, то сформируй команду `pip install <packages>` из импортов.
   - Избегай дублирования стандартных библиотек Python.

4. Учти ошибки и предупреждения, которые будут приложены ниже - в них могут содержаться не учтенные тобой модули, требующие установки
5. На выходе выдай только готовый текст Dockerfile, без пояснений.
"""

        messages = [
            {"role": "system", "content": check_prompt},
            {"role": "user", "content": user_msg}
        ]

        try:
            content = run_prompt(messages, temperature=0)
        except Exception as e:
            print(f"⚠️ Ошибка вызова модели: {e}")
            content = ""

        print("************************************************************")
        print(content)

        Dockerfile = Path(Dockerfile)
        Dockerfile.parent.mkdir(parents=True, exist_ok=True)
        Dockerfile.write_text(content, encoding="utf-8")
        print(f"✅ Dockerfile сохранён в Dockerfile")
        return '1'


    def run(self, context: dict = None) -> dict:
        if context is None:
            context = {}

        print(context)

        # Извлекаем пути и параметры из context
        template_dir = Path(context.get("template_dir", "Template"))
        fixlog_dir = Path(context.get("fixlog_dir", "FixLog"))
        max_attempts = context.get("max_attempts", 20)
        max_lines_per_file = context.get("max_lines_per_file", 1000)
        module_generated_dir = Path(context.get("module_generated_dir", "generated_v2"))
        current_module = context.get("current_module", "None")
        spec_file = context.get("spec_file", "config/spec.yaml")

        # Инициализация
        print("🚀 AutoFix начат")
        if fixlog_dir.exists():
            print("🧹 Очистка старых логов в FixLog/")
            shutil.rmtree(fixlog_dir)
        fixlog_dir.mkdir(parents=True, exist_ok=True)

        # чистим Template
        if template_dir.exists():
            print("🧹 Очистка старого Template")
            shutil.rmtree(template_dir)
        template_dir.mkdir(parents=True, exist_ok=True)

        # копируем в него пайплайн
        print(f"Копируем {current_module} в Template под именем pipeline.py")
        # Исходный путь к файлу
        source_file = f'{module_generated_dir}/run_{current_module}.py'
        # Путь назначения нового файла
        destination_file = f'{template_dir}/pipeline.py'

        try:
            # Копируем исходный файл в новый
            shutil.copy(source_file, destination_file)
            print(f'Файл успешно скопирован из {source_file} в {destination_file}')
        except FileNotFoundError as e:
            print('Ошибка:', str(e))

        # формируем docker-compose.yaml
        print("формируем docker-compose.yaml")
        dc = """
services:
  faiss:
    build: .
    image: autofix-module
    working_dir: /workspace
    volumes:
      - /home/alex/tmp:/workspace
    environment:
      - DATA_DIR=/workspace
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: 1
              capabilities: [gpu]
        """
        safe_write_text(Path(f'{template_dir}/docker-compose.yaml'), dc)

        print("Отладка")
        self.attempts = 0
        x = read_and_clear_directory("/home/alex/tmp/additional")
        print(x)

        arch_prompt = """
Ты – Архитектор. 
Тебе на вход подаются материалы проекта: пайплайн, исходный код, логи, конфигурации и другая техническая информация.

Задача: провести строгий аудит и выдать структурированный чек-лист, который станет ТЗ для следующего этапа (Генератора).

Формат ответа:
1. **Ошибки** – список конкретных ошибок и их местоположение.
2. **Предупреждения** – потенциальные проблемы, риски и анти-паттерны.
3. **Оптимизации** – что можно улучшить для производительности, читаемости, безопасности.
4. **Пропущенные части** – чего не хватает (например, тестов, логирования, документации).
5. **Приоритеты** – расставь по важности: High / Medium / Low.

Выводи только чек-лист без исправленного кода.
        """

        self.arch_history += [
            {"role": "system", "content": arch_prompt}
        ]

        make_docker = True

        while self.attempts < max_attempts:

            if make_docker:
                # формируем dockerfile - каждую попытку новый - изменяется pipeline
                print("Формируем Dockerfile")
                generate_dockerfile_from_code(Path(destination_file), Path(f"{template_dir}/Dockerfile"))

            make_docker = True
            self.attempts += 1
            print(f"\n🚀 Попытка #{self.attempts}")

            success, build_log = self.docker_build(template_dir)
            run_log = ""
            if success:
                print("✅ Сборка успешна. Запуск...")
                success, run_log = self.docker_run(template_dir)
            else:
                print(build_log)

            self.snapshot_attempt(build_log, run_log, template_dir)
            
            if success:
                print("✅ Скрипт выполнен успешно. Проверка контракта ...")
                ################ нужно сделать проверку выполнения контракта - успешное выполнение не значит формирование результата
                ################ а без него отладка следующего модуля бессмысленна - нет исходных данных !!!
                checker = ContractCheckerAgent()
                result = checker.run({
                    "current_module": current_module,
                    "contract_action": "check",
                    "spec_path": spec_file
                })
                if result["status"] == "failed":
                    print("❌ Контракт не выполнен — нельзя продолжать")
                    print("❌ Ошибка. Отправка в модель...")
                    print("Лог:")
                    print(run_log)
                    updates = self.send_to_model(run_log, template_dir, current_module, spec_file)
                    if not updates:
                        print("⛔ Не удалось получить фиксы")
                        self.write_result("error", "empty or invalid response from model")
                        return {"status": "error", "reason": "model_no_response"}

                    self.write_files(updates, template_dir)
                else:
                    if self.are_both_files_non_empty(template_dir/"pipeline.py"):
                        print("✅ Скрипт выполнен. Сохраняю шаблон...")
                        self.successful_attempt = self.attempts
                        self.write_result("ok")
                        return {"status": "success", "attempt": self.attempts}
                    else:
                        print("дополнительные проверки выходного файла не пройдены")
                        updates = self.send_to_model(run_log + "\n\nДанных в выходном файле нет или они не верны.\n", template_dir, current_module, spec_file)
                        if not updates:
                            print("⛔ Не удалось получить фиксы")
                            self.write_result("error", "empty or invalid response from model")
                            return {"status": "error", "reason": "model_no_response"}

                        self.write_files(updates, template_dir)
            else:
                print("❌ Ошибка. Отправка в модель...")
                print("Лог:")
                print(run_log)
                # добавляем анализ лога на имеющиеся ошибки докера - бывает не хватает связанных библиотек
                check_docker_error = self.docker_error_analyze(run_log, template_dir)
                print(check_docker_error)
                if check_docker_error == 1:
                    print(check_docker_error)
                    make_docker = False
                else:
                    updates = self.send_to_model(run_log, template_dir, current_module, spec_file)
                    if not updates:
                        print("⛔ Не удалось получить фиксы")
                        self.write_result("error", "empty or invalid response from model")
                        return {"status": "error", "reason": "model_no_response"}

                    self.write_files(updates, template_dir)

        print("❌ Достигнут лимит попыток")
        self.write_result("incomplete", "max attempts reached")
        return {"status": "incomplete", "attempts": self.attempts}