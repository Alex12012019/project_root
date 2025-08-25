# run_prompt.py
import hashlib
import json
from datetime import datetime
import yaml
from openai import OpenAI
import httpx
import requests
from sqlalchemy import create_engine, MetaData, Table, select, insert
from configparser import ConfigParser
from pathlib import Path
import time
from sqlalchemy import text
import psycopg2

# Путь к config.yaml
CONFIG_PATH = Path(__file__).parent / "config.yaml"

# ===== Загрузка конфигурации =====
with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    config = yaml.safe_load(f)

# Подключение к PostgreSQL
db_conf = config["database"]
engine = create_engine(
    f"postgresql+psycopg2://{db_conf['user']}:{db_conf['password']}@{db_conf['host']}:{db_conf['port']}/{db_conf['name']}"
)
metadata = MetaData()
prompt_cache = Table("prompt_cache", metadata, autoload_with=engine)

class RunPrompt:
    def __init__(self, provider_name: str, user_id: str = None, agent_id: int = None):
        self.provider_name = provider_name
        self.user_id = user_id
        self.agent_id = agent_id
        self.provider_conf = config["llm"].get(provider_name)

        if not self.provider_conf:
            raise ValueError(f"Провайдер '{provider_name}' не найден в config.yaml")

    def get_cached_response(self, messages):
        """Проверка кэша"""

        query = text("""
                SELECT * FROM get_prompt_cache(:provider, :prompt)
                    """)

        with engine.connect() as conn:
            row = conn.execute(query, {"provider": self.provider_name, "prompt": str(messages)}).mappings().first()
            if row:
                # Универсальный способ в любых версиях SQLAlchemy
                return dict(row._asdict()) if hasattr(row, "_asdict") else dict(row)
            return None

    def save_response(self, prompt: str, response_json: dict, response_raw: str, tokens_used: int = 0, old_answer = ""):
        """Сохранение в кэш"""
        ins = insert(prompt_cache).values(
            provider=self.provider_name,
            prompt=str(prompt),
            response_json=response_json,
            response_raw=response_raw,
            tokens_used=tokens_used,
            user_id=self.user_id,
            agent_id=self.agent_id,
            old_answer = old_answer
        )

        with engine.connect() as conn:
            conn.execute(ins)
            conn.commit()

    def _call_openai(self, messages, temperature = 0.3):
        """Вызов OpenAI API"""
        client = OpenAI(api_key=self.provider_conf["api_key"], base_url=self.provider_conf["base_url"])

        response = client.chat.completions.create(
                        model=self.provider_conf["model_name"],
                        messages=messages,
                        temperature=temperature
                    )
        # Конвертация в dict
        resp_dict = response.model_dump() if hasattr(response, "model_dump") else response.to_dict()
        raw = json.dumps(resp_dict, ensure_ascii=False)
        tokens = resp_dict.get("usage", {}).get("total_tokens", 0)
        return resp_dict, raw, tokens, response.choices[0].message.content.strip()

    def _call_httpx(self, messages):
        """HTTPX-запрос"""
        headers = {
            "Authorization": f"Bearer {self.provider_conf['api_key']}",
            "Content-Type": "application/json"
            }
        data = {
            "model": self.provider_conf["model_name"],
            "messages": messages
        }
        r = httpx.post(self.provider_conf["base_url"], headers=headers, json=data, timeout=180.0)
        resp = r.json()
        return resp, r.text, resp.get("usage", {}).get("total_tokens", 0), r.json()["choices"][0]["message"]["content"].strip()

    def _call_requests(self, prompt: str):
        """Requests-запрос"""
        headers = {
            "Authorization": f"Bearer {self.provider_conf['api_key']}"
                   
                   }
        data = {
            "model": self.provider_conf["model_name"],
            "messages": [{"role": "user", "content": prompt}]
        }
        r = requests.post(self.provider_conf["base_url"], headers=headers, json=data)
        resp = r.json()
        return resp, r.text, resp.get("usage", {}).get("total_tokens", 0)

    def _call_gigachat(self, prompt: str):
        """Пример вызова GigaChat API"""
        headers = {"Authorization": f"Bearer {self.provider_conf['api_key']}"}
        data = {
            "model": self.provider_conf["model_name"],
            "messages": [{"role": "user", "content": prompt}]
        }
        r = requests.post(f"{self.provider_conf['base_url']}/chat/completions", headers=headers, json=data)
        resp = r.json()
        return resp, r.text, resp.get("usage", {}).get("total_tokens", 0)

    def run(self, messages, temperature=0.3, cache_on = True):
        """Проверка кэша → запрос к LLM → сохранение"""
        if isinstance(messages, str):
            messages = [{"role": "user", "content": messages}]

        if cache_on:
            cached = self.get_cached_response(messages)
            if cached:
                return cached

        interface = self.provider_conf["interface"].lower()

        if interface == "openai":
            resp_json, resp_raw, tokens,old_answer = self._call_openai(messages, temperature)
        elif interface == "httpx":
            resp_json, resp_raw, tokens,old_answer = self._call_httpx(messages)
        elif interface == "requests":
            print("Не отлажено !!!")
            resp_json, resp_raw, tokens = self._call_requests(messages)
        elif interface == "gigachat":
            print("Не отлажено !!!")
            resp_json, resp_raw, tokens = self._call_gigachat(messages)
        else:
            raise ValueError(f"Неизвестный интерфейс: {interface}")

        if cache_on:
            self.save_response(messages, resp_json, resp_raw, tokens, old_answer)

        return {
            "response_json": resp_json,
            "response_raw": resp_raw,
            "old_answer": old_answer,
            "tokens_used": tokens,
            "cached": False
        }
    
def run_prompt(messages, temperature=0.3, provider_name="AMD QWEN", cache_on = True):
    start_time = time.time()
    rp = RunPrompt(provider_name=provider_name, user_id="test_user")
    result = rp.run(messages, temperature, cache_on)
    end_time = time.time()
    execution_time = end_time - start_time

    print(f"Время выполнения запроса к LLM: {execution_time:.6f} секунд")
    return result["old_answer"]

def get_pg_connection(raw=False):
    """
    Возвращает подключение к PostgreSQL.
    Если raw=True — через psycopg2 (для вызова функций напрямую).
    Если raw=False — SQLAlchemy engine.
    """
    db_conf = config["database"]

    if raw:
        conn = psycopg2.connect(
            dbname=db_conf["name"],
            user=db_conf["user"],
            password=db_conf["password"],
            host=db_conf["host"],
            port=db_conf["port"]
        )
        return conn
    else:
        engine = create_engine(
            f"postgresql+psycopg2://{db_conf['user']}:{db_conf['password']}@"
            f"{db_conf['host']}:{db_conf['port']}/{db_conf['name']}"
        )
        return engine

if __name__ == "__main__":
    rp = RunPrompt(provider_name="AMD QWEN", user_id="test_user")
    result = rp.run("Напиши короткий тост про PostgreSQL!!!")
    print(result)
