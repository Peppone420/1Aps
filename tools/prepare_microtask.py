"""Run a consent-gated microtask draft locally; never submits or delivers work."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.agents.microtask_executor import MicrotaskDraftExecutor


def main():
    parser = argparse.ArgumentParser(description="Prepara una bozza AI locale per una micro-commessa approvata.")
    parser.add_argument("task_json", help="File JSON locale con brief e attestazioni di consenso")
    parser.add_argument("--out", default="private_work/drafts", help="Cartella locale privata di output")
    args = parser.parse_args()
    task = json.loads(Path(args.task_json).read_text(encoding="utf-8"))
    result = MicrotaskDraftExecutor().prepare(task, output_dir=args.out)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
