# strategy_engine.py
from pathlib import Path
import importlib
import yaml
from typing import Dict, Any, Optional


class StrategyRunner:
    def __init__(
        self,
        strategy_file: Path = None,
        spec_file: Path = None,
        final_modules_dir: Path = None,
        base_agent_package: str = "agents"
    ):
        """
        Инициализация StrategyRunner.
        Пути по умолчанию можно переопределить.
        """
        self.strategy_file = strategy_file or Path("config/strategies.yaml")
        self.spec_file = spec_file or Path("config/spec.yaml")
        self.final_modules_dir = final_modules_dir or Path("generated_v2/final_modules")
        self.base_agent_package = base_agent_package

        if not self.strategy_file.exists():
            raise FileNotFoundError(f"Файл стратегий не найден: {self.strategy_file}")
        with open(self.strategy_file, "r", encoding="utf-8") as f:
            raw_config = yaml.safe_load(f)
        self.strategies = raw_config.get("strategies", [])

    def run(
        self,
        strategy_name: str,
        context: Dict[str, Any] = None,
        overrides: Dict[str, Any] = None
    ) -> Any:
        """
        Запуск стратегии. Все модули из pipeline_order проходят через агент.
        """
        strategy = next((s for s in self.strategies if s["name"] == strategy_name), None)
        if not strategy:
            raise ValueError(f"Strategy '{strategy_name}' not found.")

        # Собираем полный context
        full_context = (context or {}).copy()
        if overrides:
            full_context.update(overrides)

        # Метаданные
        full_context["strategy_name"] = strategy_name
        full_context["strategy"] = strategy

        # Путь к spec.yaml
        if "spec_file" not in full_context:
            full_context["spec_file"] = str(self.spec_file)

        # Загружаем pipeline_order
        spec_path = Path(full_context["spec_file"])
        if spec_path.exists():
            try:
                spec_data = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
                full_context["pipeline_modules"] = spec_data.get("pipeline_order", [])
            except Exception as e:
                print(f"⚠️ Не удалось загрузить spec.yaml: {e}")
                full_context["pipeline_modules"] = []
        else:
            full_context["pipeline_modules"] = []
            print(f"⚠️ spec.yaml не найден: {spec_path}")

        # Путь к final_modules
        if "final_modules_dir" not in full_context:
            full_context["final_modules_dir"] = str(self.final_modules_dir)

        # Конфиг стратегии
        strategy_config = strategy.get("config", {})
        for key, value in strategy_config.items():
            if key not in full_context:
                full_context[key] = value

        # Загрузка агента
        agent_path = strategy["agent"]
        try:
            module_path, class_name = agent_path.rsplit(".", 1)
            if "." not in module_path and not module_path.startswith(self.base_agent_package):
                module_path = f"{self.base_agent_package}.{module_path}"
            module = importlib.import_module(module_path)
            AgentClass = getattr(module, class_name)
        except (ImportError, AttributeError) as e:
            raise ImportError(f"Не удалось загрузить агент {agent_path}: {e}")

        agent = AgentClass()
        entry_method_name = strategy.get("entry", "run")
        entry_method = getattr(agent, entry_method_name, None)
        if not callable(entry_method):
            raise AttributeError(f"Метод {entry_method_name} не найден в агенте {AgentClass.__name__}")

        # Запуск по каждому модулю
        results = {}
        for mod in full_context["pipeline_modules"]:
            print(f"🔧 Запуск обработки модуля: {mod}")
            full_context["current_module"] = mod
            try:
                result = entry_method(context=full_context)
                results[mod] = result
            except Exception as e:
                print(f"❌ Ошибка при выполнении модуля '{mod}': {e}")
                results[mod] = {"error": str(e), "success": False}
                print(f"В связи с ошибкой в отадке модуля {mod} дальнейшая отладка невозможна ...")
                break

        # Возвращаем результаты
        return {
            "status": "completed",
            "strategy": strategy_name,
            "modules_processed": len(results),
            "results": results
        }