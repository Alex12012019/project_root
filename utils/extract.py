import json

def extract_yaml_from_reply(reply: str) -> str:
    start_marker = "```yaml"
    end_marker = "```"

    if start_marker in reply:
        # Обрезаем всё до yaml-блока
        reply = reply.split(start_marker, 1)[1]

    if end_marker in reply:
        # Обрезаем всё после закрывающего маркера
        reply = reply.split(end_marker, 1)[0]

    return reply.strip()

def extract_python_from_reply(reply: str) -> str:
    start_marker = "```python"
    end_marker = "```"

    if reply is None:
        return ""

    if start_marker in reply:
        # Обрезаем всё до yaml-блока
        reply = reply.split(start_marker, 1)[1]

    if end_marker in reply:
        # Обрезаем всё после закрывающего маркера
        reply = reply.split(end_marker, 1)[0]

    return reply.strip()

def extract_yaml_and_pyhon_from_reply(reply: str) -> str:
    """
    Извлекает YAML и Python блоки из текста.
    Поддерживает:
    - ```yaml ... ```
    - ```python ... ```
    - # YAML ... # Python
    Закрытие одного блока — начало другого или ```.
    """
    blocks = {}
    current_block = None
    current_lines = []

    def close_block():
        nonlocal current_block, current_lines
        if current_block and current_lines:
            blocks[current_block] = "\n".join(current_lines).strip()
        current_block = None
        current_lines = []

    for line in reply.splitlines():
        lowered = line.strip().lower()

        if any(lowered.startswith(marker) for marker in ["```yaml", "# yaml"]):
            close_block()
            current_block = "yaml"
            continue
        elif any(lowered.startswith(marker) for marker in ["```python", "# python"]):
            close_block()
            current_block = "python"
            continue
        elif lowered.startswith("```") and current_block:
            close_block()
            continue

        if current_block:
            current_lines.append(line)

    # Финальное закрытие
    close_block()
    return blocks

#### из другого

def extract_json_from_model_response(reply: str) -> dict | None:
    start_marker = "```json"
    end_marker = "```"

    if start_marker in reply:
        reply = reply.split(start_marker, 1)[1]
    if end_marker in reply:
        reply = reply.split(end_marker, 1)[0]

    json_str = reply.strip()

    print(json_str)

    try:
        parsed = json.loads(json_str)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError as e:
        print(f"❌ Ошибка JSON: {e}")
        return None

def extract_dockerfile_from_model_response(reply: str) -> str | None:
    start_marker = "```dockerfile"
    start_marker2 = "```Dockerfile"
    end_marker = "```"

    if start_marker in reply:
        reply = reply.split(start_marker, 1)[1]
    if start_marker2 in reply:
        reply = reply.split(start_marker2, 1)[1]
    if end_marker in reply:
        reply = reply.split(end_marker, 1)[0]

    dockerfile_text = reply.strip()

    # Минимальная валидация
    if "FROM" not in dockerfile_text or "CMD" not in dockerfile_text:
        print("⚠️ Похоже, это не полноценный Dockerfile.")
        return None

    return dockerfile_text

