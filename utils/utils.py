import json
import time
from openai import OpenAI
from pathlib import Path
import ast
import yaml
from collections import Counter
import hashlib
import httpx
import tiktoken
import sys
import importlib.util
import os
from run_prompt.run_prompt import run_prompt

# Текущая рабочая директория
PROJECT_DIR = Path.cwd()
print("Начальная директория проекта:", PROJECT_DIR)

TMP_DIR = "/home/alex/tmp"
CONFIG_DIR = PROJECT_DIR / "config"
TEMPLATE_DIR = PROJECT_DIR / "Template"
DOCKERFILE_PATH = PROJECT_DIR / "Template/Dockerfile"
PYTHON_FILE = "pipeline.py"

CACHE_DIR = PROJECT_DIR / "cache"
CACHE_FILE = os.path.join(CACHE_DIR, "llm_cache.jsonl")

# Создаём папку для кэша при загрузке модуля
os.makedirs(CACHE_DIR, exist_ok=True)

def load_cache():
    cache = {}
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                    cache[entry["key"]] = entry["response"]
                except json.JSONDecodeError:
                    continue
    return cache

def save_to_cache(key, response):
    with open(CACHE_FILE, "a", encoding="utf-8") as f:
        json.dump({"key": key, "response": response}, f, ensure_ascii=False)
        f.write("\n")

def make_cache_key(messages, temperature, model2):
    data_str = json.dumps({
        "messages": messages,
        "temperature": temperature,
        "model2": model2
    }, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(data_str.encode("utf-8")).hexdigest()

_CACHE = load_cache()

def rtime(start_time):
    end_time = time.time()
    execution_time = end_time - start_time

    print(f"Время выполнения: {execution_time:.6f} секунд")

def is_valid_python(code: str) -> bool:
    try:
        ast.parse(code)
        return True
    except SyntaxError as e:
        print(f"❌ Синтаксическая ошибка:\n{e}")
        return False

def guess_output_mask(output_path: str) -> str:
    path = Path(output_path)
    if not path.exists():
        return "*"
    if path.is_dir():
        files = list(path.glob("*"))
        if not files:
            return "*"
        suffixes = {f.suffix for f in files}
        return f"*{suffixes.pop()}" if len(suffixes) == 1 else "*"
    return "*" + path.suffix

def detect_file_mask(module_name: str, contract_path=CONFIG_DIR / "spec.yaml") -> str:
    """
    Анализирует содержимое каталога:
    - Если каталог пуст — возвращает ""
    - Если один файл — возвращает его имя
    - Если несколько файлов — возвращает маску: <общий_префикс>*<расширение>
    """

    if not has_module(module_name):
        print(f"❌ Модуль {module_name} не найден в контракте")
        return ""
    
    print(_spec_cache)
    directory = get_var(module_name, "output_path")

    if directory == "":
        return ""
    
    path = Path(directory)
    if not path.exists() or not path.is_dir():
        return ""

    files = [f.name for f in path.iterdir() if f.is_file()]
    if not files:
        return ""

    if len(files) == 1:
        return files[0]

    # Определим наиболее частое расширение
    suffixes = [Path(f).suffix for f in files]
    common_ext, _ = Counter(suffixes).most_common(1)[0]
    candidates = [f for f in files if f.endswith(common_ext)]

    # Найти общий префикс
    prefixes = [f[: -len(common_ext)] for f in candidates]
    if not prefixes:
        return f"*{common_ext}" if common_ext else "*"

    common_prefix = prefixes[0]
    for p in prefixes[1:]:
        while not p.startswith(common_prefix):
            common_prefix = common_prefix[:-1]
            if not common_prefix:
                break

    return f"{common_prefix}*{common_ext}" if common_ext else "*"

def hash_string(text: str) -> str:
    """Возвращает SHA256-хеш строки в 16-ричном представлении"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def count_tokens(text: str, model: str = "gpt-4") -> int:
    """
    Подсчитывает количество токенов в тексте для заданной модели.
    Использует tiktoken, если доступно, иначе делает грубую оценку.
    """
    try:
        enc = tiktoken.encoding_for_model(model)
        return len(enc.encode(text))
    except ImportError:
        print("⚠️  tiktoken не установлен. Используется приблизительный подсчёт токенов.")
        return len(text.split()) * 1.5  # грубая оценка
    except Exception as e:
        print(f"⚠️  Ошибка при подсчёте токенов: {e}")
        return len(text.split()) * 1.5

############################ ВСЯ РАБОТА СО spec.yaml - ЗДЕСЬ !!!!!!!!!!!!!!!!!!!!!!
SPEC_FILE = CONFIG_DIR / "spec.yaml"
# Глобальная переменная
_spec_cache = None

def load_spec() -> dict:
    """Загружает spec.yaml в кэш, если он ещё не загружен."""
    global _spec_cache
    if _spec_cache is None:
        if not SPEC_FILE.exists():
            raise FileNotFoundError(f"❌ Файл не найден: {SPEC_FILE}")
        _spec_cache = yaml.safe_load(SPEC_FILE.read_text(encoding="utf-8"))
    return _spec_cache

def get_module_info(module_name):
    global _spec_cache
    if _spec_cache is None:
        load_spec()
    modules = _spec_cache.get("modules", [])
    return next((m for m in modules if m["name"] == module_name), None)

def extract_modules_info() -> list[dict]:
    """
    Извлекает из spec.yaml список модулей с полями:
    name, input_path, output_path, description.
    """
    modules = _spec_cache.get("modules", [])
    return [
        {
            "name": mod.get("name", ""),
            "input_path": mod.get("input_path", ""),
            "output_path": mod.get("output_path", ""),
            "expected_output": mod.get("expected_output", ""),
            "description": mod.get("description", "")
        }
        for mod in modules
    ]

def has_module(module_name: str) -> bool:
    global _spec_cache
    if _spec_cache is None:
        load_spec()
    try:
        print("_spec_cache type:", type(_spec_cache))
        print("_spec_cache repr:", repr(_spec_cache))
        print("modules value:", repr(_spec_cache.get("modules", [])))
    except Exception as e:
        import traceback
        traceback.print_exc()
    return any(m.get("name", "") == module_name for m in _spec_cache.get("modules", []))

def get_var(module_name: str, var: str) -> str:
    global _spec_cache
    if _spec_cache is None:
        load_spec()
    for module in _spec_cache.get("modules", []):
        if module.get("name", "") == module_name:
            return module.get(var, "")
    return ""

def ensure_paths_from_spec_data(path_prefix: str = TMP_DIR):
    """
    Проверяет и создаёт директории для всех input_path и output_path из переданной спецификации.
    К путям добавляется указанный префикс.
    """
    prefix = Path(path_prefix)

    # Собираем все пути, куда нужно будет обратиться
    paths_to_create = set()

    modules = _spec_cache.get("modules", [])
    for module in modules:
        for key in ["input_path", "output_path"]:
            path_str = module.get(key)
            if not path_str:  # Пропускаем None, пустые строки и т.п.
                continue

            # Преобразуем в Path и добавляем префикс
            relative_path = Path(path_str.strip())
            full_path = prefix / relative_path

            # Если путь содержит расширение — считаем, что это файл → нужна родительская директория
            if relative_path.suffix:  # Есть расширение (.json, .csv и т.д.)
                dir_to_create = full_path.parent
            else:
                dir_to_create = full_path

            paths_to_create.add(dir_to_create)

    # Создаём директории
    for path in sorted(paths_to_create):  # sorted — для предсказуемого порядка
        if not path.exists():
            print(f"Создаю директорию: {path}")
            path.mkdir(parents=True, exist_ok=True)
        elif not path.is_dir():
            raise NotADirectoryError(f"Ожидается директория, но это файл: {path}")

    print("Все необходимые директории проверены и созданы при необходимости.")
###################################################################################

def safe_read_text(file_path):
    try:
        return file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return file_path.read_text(encoding="latin1")


def safe_write_text(file_path, content):
    try:
        file_path.write_text(content, encoding="utf-8")
    except UnicodeEncodeError:
        file_path.write_text(content, encoding="latin1")

#### из другого

def extract_non_std_imports(code: str) -> list[str]:
    """Извлекает внешние (не стандартные) модули из кода."""
    stdlib_modules = set(sys.builtin_module_names)

    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []

    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for n in node.names:
                imports.add(n.name.split('.')[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module.split('.')[0])

    non_std = []
    non_std.append("PyYAML")
    for name in imports:
        if name in stdlib_modules:
            continue
        spec = importlib.util.find_spec(name)
        if spec is None or "site-packages" in (spec.origin or ""):
            non_std.append(name)

    return sorted(set(non_std))


def generate_dockerfile_from_code(python_file_path: Path, output_path: Path = DOCKERFILE_PATH) -> bool:
    ### Подумать про генераци, если необходимо собирать модули из исходников - или отдельная функция???
    if not python_file_path.exists():
        print(f"❌ Файл {python_file_path} не найден.")
        return False

    code = python_file_path.read_text(encoding="utf-8")

    arch_prompt = """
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

4. На выходе выдай только готовый текст Dockerfile, без пояснений.

"""

    messages = [
        {"role": "system", "content": arch_prompt},
        {"role": "user", "content": f"Анализируй файл  и построй Dockerfile\n {code}"}
    ]

    print(messages)

    try:
        content = run_prompt(messages, 0)
    except Exception as e:
        print(f"⚠️ Ошибка вызова модели: {e}")
        content = ""

    print("*******************************************")
    print(content)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    print(f"✅ Dockerfile сохранён в {output_path}")
    return True


def read_template_files(directory=TEMPLATE_DIR, encoding="utf-8"):
    """
    Возвращает список кортежей (имя_файла, содержимое_файла)
    из указанного каталога. По умолчанию — каталог 'Template'.

    :param directory: Путь к каталогу (строка или объект Path)
    :param encoding: Кодировка для чтения файлов (по умолчанию utf-8)
    :return: Список вида [(filename, content), ...]
    """
    dir_path = Path(directory)
    files_content = []

    if not dir_path.exists():
        raise FileNotFoundError(f"Каталог не найден: {directory}")

    if not dir_path.is_dir():
        raise NotADirectoryError(f"Указанный путь не является каталогом: {directory}")

    # Проходим по файлам в каталоге (только файлы, без подкаталогов)
    for item in dir_path.iterdir():
        if item.is_file():
            try:
                content = item.read_text(encoding=encoding)
                files_content.append((item.name, content))
            except Exception as e:
                print(f"Ошибка при чтении файла {item.name}: {e}")
                files_content.append((item.name, None))  # или пропустить: continue

    return files_content

### ***************************** дальше внесено новое для нового проекта *********************

from pathlib import Path
import yaml
from typing import List, Dict, Any

def read_strategies_from_yaml(file_path: str | Path | None = None) -> List[Dict[str, Any]]:
    """
    Читает YAML-файл с описанием стратегий.
    Если путь не указан, используется CONFIG_DIR / 'strategies.yaml'.

    :param file_path: Путь к YAML-файлу (опционально)
    :return: Список стратегий (каждая — словарь)
    """
    # Если путь не передан, используем CONFIG_DIR по умолчанию
    if file_path is None:
        file_path = CONFIG_DIR / "strategies.yaml"
    else:
        file_path = Path(file_path)

    try:
        if not file_path.exists():
            raise FileNotFoundError(f"Файл не найден: {file_path.resolve()}")

        with open(file_path, 'r', encoding='utf-8') as file:
            data = yaml.safe_load(file)

        if not data or 'strategies' not in data:
            raise ValueError("YAML-файл должен содержать ключ 'strategies'")

        strategies = data['strategies']
        if not isinstance(strategies, list):
            raise ValueError("'strategies' должен быть списком")

        return strategies

    except yaml.YAMLError as e:
        raise ValueError(f"Ошибка парсинга YAML: {e}")
    except Exception as e:
        raise RuntimeError(f"Ошибка при чтении файла стратегий: {e}")
    

import os
import shutil
from typing import Union, List

def read_and_clear_directory(dirname: str = "additional") -> Union[str, str]:
    """
    Читает содержимое файлов в указанном каталоге.
    Если каталог пуст — возвращает пустую строку.
    Иначе возвращает строку в формате:
        имя файла
        содержимое
        имя файла
        содержимое
    После чтения удаляет все файлы и подкаталоги в каталоге.

    :param dirname: имя каталога (по умолчанию "additional")
    :return: строка с именами файлов и их содержимым или пустая строка
    """
    # Проверяем, существует ли каталог
    if not os.path.exists(dirname):
        return ""
    
    if not os.path.isdir(dirname):
        raise NotADirectoryError(f"{dirname} is not a directory")

    # Получаем список содержимого каталога
    items = os.listdir(dirname)
    
    if not items:
        return ""  # Каталог пуст

    result_lines = []

    for item in items:
        item_path = os.path.join(dirname, item)
        if os.path.isfile(item_path):
            try:
                with open(item_path, 'r', encoding='utf-8') as f:
                    content = f.read()
            except Exception as e:
                content = f"[Ошибка чтения файла: {e}]"
            result_lines.append(item)
            result_lines.append(content)
        # Подкаталоги тоже будут удалены, но не читаются

    # Очищаем каталог (удаляем всё содержимое)
    for item in items:
        item_path = os.path.join(dirname, item)
        try:
            if os.path.isfile(item_path) or os.path.islink(item_path):
                os.unlink(item_path)
            elif os.path.isdir(item_path):
                shutil.rmtree(item_path)
        except Exception as e:
            print(f"Ошибка при удалении {item_path}: {e}")

    # Возвращаем результат как одну строку с переносами
    return "\n".join(result_lines)