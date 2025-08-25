# contract_checker.py — модернизированный модуль проверки контрактов

import argparse
import glob
import json
from pathlib import Path
import shutil
import sys
from typing import Dict, List, Any, Optional

from utils.utils import get_var, has_module, extract_modules_info
from utils.agent_base import AgentBase  # если используется как агент


# --- Настройки безопасности ---
SAFE_DIRECTORIES = [
    "/home/alex/AutoFix",
    "/home/alex/AutoFix/generated_v2",
]

def is_safe_to_delete(path: Path) -> bool:
    """Проверяет, находится ли путь в доверенной директории."""
    path_str = str(path.resolve())
    return any(path_str.startswith(safe) for safe in SAFE_DIRECTORIES)


# --- Основные функции проверки контрактов ---

def check_module_outputs(spec_path: Path = Path("spec.yaml")) -> Dict[str, Any]:
    """
    Проверяет выходы всех модулей по spec.yaml.
    """
    results = {}
    modules = extract_modules_info(spec_path)

    for mod in modules:
        name = mod["name"]
        output_path = Path(mod["output_path"])
        expected = mod.get("expected_output", "*")

        matched = _find_matching_files(output_path, expected)
        status = "✅ OK" if matched else "❌ MISSING"

        results[name] = {
            "status": status,
            "found": [str(p) for p in matched]
        }

    return results


def check_single_module_output(
    module_name: str,
    spec_path: Path = Path("spec.yaml"),
    work_dir: Path = Path(".")
) -> Dict[str, Any]:
    """
    Проверяет выход одного модуля с учётом входов и ожидаемых выходов.
    """
    if not has_module(module_name):
        return {module_name: {"status": "❌ NOT FOUND", "found": []}}

    input_path = Path(get_var(module_name, "input_path"))
    output_path = Path(get_var(module_name, "output_path"))
    expected = get_var(module_name, "expected_output")

    # Проверка: является ли шаблоном
    has_wildcard = any(c in str(expected) for c in "*?[]")

    if has_wildcard:
        in_files = glob.glob(str(input_path))
        out_files = _find_matching_files(output_path, expected)

        if len(in_files) == 0:
            status = "⚠️ NO INPUT"
        elif len(out_files) == 0:
            status = "❌ MISSING"
        elif len(out_files) != len(in_files):
            status = f"⚠️ COUNT MISMATCH ({len(out_files)} of {len(in_files)})"
        else:
            status = "✅ OK"

        matched = out_files
    else:
        # Один конкретный файл
        target = output_path / expected if output_path.is_dir() else output_path
        if target.exists():
            status = "✅ OK"
            matched = [target]
        else:
            status = "❌ MISSING"
            matched = []

    return {
        module_name: {
            "status": status,
            "found": [str(p) for p in matched]
        }
    }


def clean_module_output(
    module_name: str,
    spec_path: Path = Path("spec.yaml"),
    force: bool = False
) -> Dict[str, Any]:
    """
    Очищает выходы модуля. Безопасное удаление только в доверенных директориях.
    При force=True — удаляет даже вне SAFE_DIRECTORIES (осторожно!).
    """
    if not has_module(module_name):
        return {module_name: {"status": "❌ NOT FOUND", "cleaned": []}}

    output_path = Path(get_var(module_name, "output_path", spec_path))
    expected = get_var(module_name, "expected_output", spec_path, default="*.*")

    cleaned = []
    has_wildcard = any(c in str(expected) for c in "*?[]")

    def try_delete(fp: Path):
        if not fp.exists():
            return
        if not is_safe_to_delete(fp) and not force:
            print(f"⛔️ Запрещено удалять вне доверенных директорий: {fp}")
            return

        try:
            if fp.is_file():
                fp.unlink()
            elif fp.is_dir():
                shutil.rmtree(fp)
            cleaned.append(str(fp))
            print(f"🧹 Удалено: {fp}")
        except Exception as e:
            print(f"⚠️ Ошибка удаления {fp}: {e}")

    # Удаление по expected_output
    if has_wildcard:
        for f in _find_matching_files(output_path, expected):
            try_delete(f)
    else:
        target = output_path / expected if output_path.is_dir() else output_path
        if target.exists():
            try_delete(target)

    # Удаление по output_path (если путь с шаблоном)
    path_str = str(output_path)
    if any(c in path_str for c in "*?[]"):
        for f in glob.glob(path_str):
            try_delete(Path(f))
    else:
        p = Path(path_str)
        if p.exists():
            try_delete(p)

    status = "✅ CLEANED" if cleaned else "❌ NOTHING TO CLEAN"
    return {module_name: {"status": status, "cleaned": cleaned}}


def _find_matching_files(base_path: Path, pattern: str) -> List[Path]:
    """Возвращает список файлов, соответствующих шаблону."""
    base_path = Path(base_path)
    if "*" in str(pattern) or "?" in str(pattern):
        return list(base_path.glob(pattern))
    else:
        target = base_path / pattern if base_path.is_dir() else base_path
        return [target] if target.exists() else []


# --- CLI интерфейс ---
def main():
    parser = argparse.ArgumentParser(description="Проверка и очистка выходов модулей (контракты)")
    parser.add_argument("--module", help="Имя модуля для проверки/очистки")
    parser.add_argument("--clean", action="store_true", help="Очистить выходы")
    parser.add_argument("--spec", default="spec.yaml", help="Путь к spec.yaml (по умолчанию: spec.yaml)")
    parser.add_argument("--force", action="store_true", help="Принудительное удаление (вне SAFE_DIRECTORIES)")

    args = parser.parse_args()
    spec_path = Path(args.spec)

    if not spec_path.exists():
        print(f"❌ Файл спецификации не найден: {spec_path}")
        sys.exit(1)

    if args.module:
        if args.clean:
            res = clean_module_output(args.module, spec_path, force=args.force)
            action = "Cleaning"
            key = "cleaned"
        else:
            res = check_single_module_output(args.module, spec_path)
            action = "Checking"
            key = "found"

        for mod, info in res.items():
            print(f"🔧 {action} {mod}: {info['status']}")
            for f in info[key]:
                print("   └─", f)
    else:
        res = check_module_outputs(spec_path)
        for mod, info in res.items():
            print(f"📦 {mod}: {info['status']}")
            for f in info["found"]:
                print("   └─", f)


# --- Интеграция с AutoDevAgent ---
class ContractCheckerAgent:
    """
    Агент для интеграции в пайплайн AutoDev.
    Используется как часть валидации после выполнения модуля.
    """
    def run(self, context: dict) -> dict:
        module_name = context.get("current_module")
        spec_path = Path(context.get("spec_path", "spec.yaml"))
        action = context.get("contract_action", "check")  # "check", "clean"
        work_dir = Path(context.get("work_dir", "."))

        if action == "clean":
            force = context.get("force", False)
            result = clean_module_output(module_name, spec_path, force=force)
            success = result[module_name]["status"].startswith("✅")
        else:  # check
            result = check_single_module_output(module_name, spec_path, work_dir)
            status = result[module_name]["status"]
            success = status.startswith("✅") or status.startswith("⚠️")

        return {
            "status": "success" if success else "failed",
            "action": action,
            "module": module_name,
            "result": result,
            "timestamp": work_dir.name
        }


if __name__ == "__main__":
    main()