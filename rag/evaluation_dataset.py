import json
from pathlib import Path


DATASET_PATH = Path(__file__).resolve().parent / "data" / "evaluation_questions.json"


def load_evaluation_dataset():
    with DATASET_PATH.open(encoding="utf-8") as dataset_file:
        questions = json.load(dataset_file)
    if not isinstance(questions, list):
        raise ValueError("Evaluation dataset must be a JSON list.")

    identifiers = [item.get("id") for item in questions]
    if any(not identifier for identifier in identifiers) or len(set(identifiers)) != len(identifiers):
        raise ValueError("Evaluation question IDs must be present and unique.")
    return questions


evaluation_questions = load_evaluation_dataset()
