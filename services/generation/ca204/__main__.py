"""Run the synthetic fixture or the explicitly enabled OpenAI smoke check."""

import argparse
import json
import os

from .fixtures import SCENARIOS, FixtureStoryboardPlanner, evidence_fixture, storyboard_fixture
from .openai_planner import OpenAIResponsesClient, OpenAIStoryboardPlanner
from .planner import prepare_evidence, validate_storyboard
from .storyboard import OutputBudget, PlanningError


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fixture", choices=SCENARIOS, default="valid")
    mode.add_argument("--openai-smoke", action="store_true", help="Send only the synthetic evidence to OpenAI.")
    args = parser.parse_args()
    evidence = evidence_fixture(args.fixture)
    question = evidence["question"]
    budget = OutputBudget()
    if args.openai_smoke:
        api_key = os.getenv("OPENAI_API_KEY")
        model = os.getenv("OPENAI_MODEL")
        if not api_key or not model:
            parser.error("Set OPENAI_API_KEY and OPENAI_MODEL to run the OpenAI smoke check.")
        planner = OpenAIStoryboardPlanner(model, OpenAIResponsesClient(api_key))
        result = planner.plan(evidence, question, budget, processing_permitted=True)
    elif args.fixture in ("invalid-scene", "unknown-citation"):
        _, sources = prepare_evidence(evidence, question)
        result = validate_storyboard(storyboard_fixture(next(iter(sources)), args.fixture), evidence, question, budget)
    else:
        result = FixtureStoryboardPlanner().plan(evidence, question, budget)
    print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
    return int(isinstance(result, PlanningError))


if __name__ == "__main__":
    raise SystemExit(main())
