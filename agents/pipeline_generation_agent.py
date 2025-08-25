# agents/pipeline_generation_agent.py

from pathlib import Path
import os
import shutil
import io
import yaml
from typing import Literal

from agents.module_generation_agent import ModuleGenerationAgent
from utils.agent_base import AgentBase
from utils.utils import safe_write_text

class PipelineGenerationAgent(AgentBase):
    def reset_directory(self, path: Path) -> Literal[True, False]:
        try:
            if path.exists():
                shutil.rmtree(path)
                print(f"Каталог '{path}' успешно удалён.")
            path.mkdir(parents=True, exist_ok=True)
            print(f"Каталог '{path}' создан заново.")
            return True
        except Exception as e:
            print(f"Ошибка при сбросе каталога '{path}': {e}")
            return False

    def load_spec_modules(self, spec_path: Path) -> list:
        with spec_path.open("r", encoding="utf-8") as f:
            spec = yaml.safe_load(f)
        return spec.get("modules", [])

    def run(self, context: dict) -> dict:
        spec_path = Path(context["spec_path"])
        site_tree_path = Path(context["site_tree_path"])
        output_dir = Path(context["output_dir"])
        example_script = Path(context["example_script"])
        final_modules_dir = output_dir / "final_modules"

        self.reset_directory(output_dir)

        modules = [mod["name"] for mod in self.load_spec_modules(spec_path)]
        done_modules = {p.name for p in final_modules_dir.iterdir() if p.is_dir()} if final_modules_dir.exists() else set()

        print(f"📦 Обнаружены отлаженные модули: {sorted(done_modules)}")

        results = []

        for mod in modules:
            if mod in done_modules:
                print(f"⏩ Пропускаем {mod} — уже в final_modules/")
                continue

            print(f"🧠 Генерация логики для модуля: {mod}")
            output_path = output_dir / f"run_{mod}.py"

            if mod == "single_module" and example_script.exists():
                print("📄 Найден готовый модуль single_module — копируем его")
                encoding = io.text_encoding("utf-8")
                with example_script.open(mode='r', encoding=encoding) as f:
                    code = f.read()
                safe_write_text(output_path, code)
                results.append({"module": mod, "copied_from": str(example_script)})
            else:
                agent = ModuleGenerationAgent("module_generate", {})
                mod_context = {
                    "module_name": mod,
                    "spec_path": str(spec_path),
                    "site_tree_path": str(site_tree_path),
                    "output_path": str(output_path)
                }
                result = agent.run(mod_context)
                results.append(result)
                print(f"✅ Сгенерировано: {result['output_file']}")

        print("🏁 Генерация завершена.")
        return {"generated_modules": results}
