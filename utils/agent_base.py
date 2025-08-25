# utils/agent_base.py

class AgentBase:
    def __init__(self, name: str = None, strategy: dict = None, **kwargs):
        """
        Инициализация базового агента.
        Параметры `name` и `strategy` опциональны (по умолчанию None).
        `**kwargs` ловит любые дополнительные аргументы от потомков.
        """
        self.name = name
        self.strategy = strategy

    def run(self, context: dict) -> dict:
        raise NotImplementedError("Agent must implement run()")
