"""Run the classifier test cases and report how many pass.

    python scripts/eval_classifier.py                      # mock model
    $env:LLM_MODE="openai_compat"; $env:LLM_MODEL="llama3.2"; python scripts/eval_classifier.py

Reports two numbers:
- model alone: what the LLM said
- pipeline: model + safety net, which is what the service stores
Writes eval/results-<mode>-<model>.md.
"""

import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("MOCK_LLM_LATENCY", "0")

from app.config import settings  # noqa: E402
from app.llm import ask_model, emergency_signal  # noqa: E402


def main() -> int:
    cases = json.loads((ROOT / "eval" / "classifier_cases.json").read_text(encoding="utf-8"))
    label = settings.llm_mode if settings.llm_mode == "mock" else f"{settings.llm_mode} {settings.llm_model}"
    rows, model_ok, pipeline_ok, missed, false_alarm = [], 0, 0, [], []
    started = time.time()

    for i, case in enumerate(cases, 1):
        model = ask_model(case["message"]).urgency
        pipeline = "emergency" if emergency_signal(case["message"]) else model
        model_ok += model == case["expected"]
        pipeline_ok += pipeline == case["expected"]
        if case["expected"] == "emergency" and pipeline != "emergency":
            missed.append(i)
        if case["expected"] != "emergency" and pipeline == "emergency":
            false_alarm.append(i)
        result = "PASS" if pipeline == case["expected"] else "**FAIL**"
        rows.append(f"| {i} | {case['expected']} | {model} | {pipeline} | {result} | {case['why_tricky']} | {case['message']} |")
        print(f"{i:>2} {result:<8} expected={case['expected']:<9} model={model:<9} pipeline={pipeline}")

    seconds = (time.time() - started) / len(cases)
    summary = [
        f"# Classifier test: {label}",
        "",
        f"{len(cases)} cases from `eval/classifier_cases.json`, run with `scripts/eval_classifier.py`.",
        "",
        f"- **Pipeline (model + safety net, what the service stores): {pipeline_ok}/{len(cases)} pass**",
        f"- Model alone: {model_ok}/{len(cases)} pass",
        f"- Missed emergencies (pipeline): {len(missed)} {missed}",
        f"- False emergencies, i.e. would wake Rosa at night (pipeline): {len(false_alarm)} {false_alarm}",
        f"- Average time per lead: {seconds:.2f}s",
        "",
        "| # | Expected | Model | Pipeline | Result | Why it's tricky | Message |",
        "|---|---|---|---|---|---|---|",
        *rows,
    ]
    name = re.sub(r"[^A-Za-z0-9.]+", "_", label).strip("_")
    out = ROOT / "eval" / f"results-{name}.md"
    out.write_text("\n".join(summary) + "\n", encoding="utf-8")
    print("\n" + "\n".join(summary[4:9]))
    print(f"\nWrote {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())