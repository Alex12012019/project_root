#from run_prompt.config import config

#db_conf = config["database"]
#print(db_conf["host"], db_conf["user"])
from run_prompt.run_prompt import CONFIG_PATH
print(CONFIG_PATH)

from utils.utils import read_strategies_from_yaml, PROJECT_DIR
from agents.doc_agent import DocAgent
from agents.goal_to_spec_agent import GoalToSpecAgent
from agents.module_generation_agent import ModuleGenerationAgent
from agents.pipeline_generation_agent import PipelineGenerationAgent
from core.strategy_engine import StrategyRunner
from agents.auto_dev_agent import AutoDevAgent
from agents.wish_agent import WishAgent
from agents.page_read_agent import PageReadAgent  
from agents.request_builder_agent import RequestBuilderAgent
from agents.pipeline_agent import PipelineAgent

strategies = read_strategies_from_yaml()

def run_strategy(name):
    strategy = next(s for s in strategies if s['name'] == name)
    agent_class = {
        'DocAgent': DocAgent,
        "GoalToSpecAgent": GoalToSpecAgent,
        "ModuleGenerationAgent": ModuleGenerationAgent,
        "PipelineGenerationAgent": PipelineGenerationAgent,
        # другие агенты
    }[strategy['agent']]
    
    agent = agent_class(strategy)
    context = {"path":  PROJECT_DIR}
    return agent.run(context)

if __name__ == "__main__":
    # временно выелючена генерация документации
    #result = run_strategy("generate_docs")
    #print("Результат:", result)

    agent = GoalToSpecAgent("goal_to_spec", strategy={})
    result = agent.run(context = {
        "goal_path": "config/goal.txt",
        "spec_output": "config/spec.yaml",
        "reply_output": "config/full_reply.txt",
        "prompt_cache": "config/cached_prompt.yaml",
        "reply_cache": "config/cached_reply.yaml",
        "example_script": "config/example_single.py"
    })

    print(result)

    context = {
        "spec_path": "config/spec.yaml",
        "site_tree_path": "config/site_tree.json",
        "output_dir": "generated_v2",
        "example_script": "config/example_single.py"
    }

    agent = PipelineGenerationAgent("pipeline_generate", {})
    result = agent.run(context)

    runner = StrategyRunner()
    result = runner.run(
        strategy_name="auto_fix",
        context={
            "goal_path": "config/goal.txt",
            "spec_output": "config/spec.yaml",
            "reply_output": "config/full_reply.txt",
            "prompt_cache": "config/cached_prompt.yaml",
            "reply_cache": "config/cached_reply.yaml",
            "example_script": "config/example_single.py",
            # Эти пути теперь могут отличаться — нет жёсткой привязки
            "spec_file": "config/spec.yaml",  # переопределён
            "final_modules_dir": "output/generated_v2",
            "module_generated_dir": "generated_v2"
        }
    )
    print("🎯 Результат автофикса:", result)