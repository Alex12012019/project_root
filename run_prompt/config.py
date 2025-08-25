# config.py
import os
import yaml
from pathlib import Path
from dotenv import load_dotenv

# Загружаем переменные окружения (.env)
load_dotenv()

# Путь к config.yaml
CONFIG_PATH = Path(__file__).parent / "config.yaml"

def load_config() -> dict:
    """Читает config.yaml и подставляет значения из переменных окружения"""
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    # Подставляем переменные окружения, если они есть
    config = _replace_env_vars(config)
    return config

def _replace_env_vars(obj):
    """Рекурсивно заменяет строки вида ${VAR} на значения из окружения"""
    if isinstance(obj, dict):
        return {k: _replace_env_vars(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [_replace_env_vars(v) for v in obj]
    elif isinstance(obj, str) and obj.startswith("${") and obj.endswith("}"):
        env_var = obj[2:-1]
        return os.getenv(env_var, "")
    else:
        return obj

# Глобальный объект конфигурации
config = load_config()

# Примеры использования:
if __name__ == "__main__":
    print("DB Host:", config["database"]["host"])
    print("Провайдеры:", list(config["llm"].keys()))
