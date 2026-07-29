#!/usr/bin/env python3
"""
Offline MCQ Quiz - single attempt per student, with basic anti-cheat measures.

Usage:
    python quiz.py
    python quiz.py --questions questions.json --time-limit 30 --id john_doe

Anti-cheat features:
  - One-shot lock per student ID: once started, that ID can't run the quiz again.
  - Questions AND options are shuffled randomly on every run.
  - No going back to a previous question once answered.
  - Per-question countdown timer (unanswered/time-out = marked wrong).
  - Correct answers are never shown during the quiz, only written to the
    results file at the very end.
  - Every answer is timestamped, so long/unusual gaps show up in the report.
  - If the program is interrupted (Ctrl+C, crash, closed terminal), the
    attempt is still recorded as "INCOMPLETE" in the lock file, so it can't
    just be silently restarted.

This script uses only the Python standard library - no internet/pip needed.
"""

import json
import random
import sys
import os
import threading
import argparse
from datetime import datetime

LOCK_DIR = "quiz_locks"
RESULTS_DIR = "quiz_results"


def input_with_timeout(prompt, timeout):
    """Read input from the user with a countdown timeout (cross-platform)."""
    print(prompt, end="", flush=True)
    result = [None]

    def worker():
        try:
            result[0] = input()
        except EOFError:
            result[0] = None

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    t.join(timeout)

    if t.is_alive():
        print("\n   Time's up!")
        return None
    return result[0]


def load_questions(path):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list) or not data:
        raise ValueError("Question file must be a non-empty JSON list.")
    return data


def clear_screen():
    os.system("cls" if os.name == "nt" else "clear")


def lock_path(student_id):
    return os.path.join(LOCK_DIR, f"{student_id}.lock.json")


def check_and_create_lock(student_id):
    os.makedirs(LOCK_DIR, exist_ok=True)
    path = lock_path(student_id)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            info = json.load(f)
        print("\n This ID has already attempted the quiz.")
        print(f"   Status:  {info.get('status')}")
        print(f"   Started: {info.get('started_at')}")
        print("   The quiz can only be taken once per ID.")
        print("   (An administrator can delete the lock file in "
              f"'{LOCK_DIR}/' to reset this ID.)")
        sys.exit(1)

    with open(path, "w", encoding="utf-8") as f:
        json.dump({
            "student_id": student_id,
            "status": "IN_PROGRESS",
            "started_at": datetime.now().isoformat(timespec="seconds"),
        }, f, indent=2)
    return path


def finalize_lock(path, status):
    with open(path, "r", encoding="utf-8") as f:
        info = json.load(f)
    info["status"] = status
    info["finished_at"] = datetime.now().isoformat(timespec="seconds")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2)


def run_quiz(questions, time_limit):
    """Shuffle, ask each question, return list of per-question records."""
    quiz_questions = [dict(q) for q in questions]
    random.shuffle(quiz_questions)

    records = []
    total = len(quiz_questions)

    for i, q in enumerate(quiz_questions, start=1):
        clear_screen()
        options = list(q["options"])
        random.shuffle(options)
        correct_answer = q["answer"]

        letters = ["A", "B", "C", "D", "E", "F"][:len(options)]

        print(f"Question {i} of {total}   (time limit: {time_limit}s)")
        print("-" * 50)
        print(q["question"])
        print()
        for letter, opt in zip(letters, options):
            print(f"  {letter}) {opt}")
        print()

        asked_at = datetime.now().isoformat(timespec="seconds")
        raw = input_with_timeout(
            f"Your answer ({'/'.join(letters)}): ", time_limit
        )
        answered_at = datetime.now().isoformat(timespec="seconds")

        chosen_text = None
        if raw:
            raw = raw.strip().upper()
            if raw in letters:
                chosen_text = options[letters.index(raw)]

        is_correct = (chosen_text == correct_answer)

        records.append({
            "question": q["question"],
            "options_shown": options,
            "chosen": chosen_text,
            "correct_answer": correct_answer,
            "is_correct": is_correct,
            "asked_at": asked_at,
            "answered_at": answered_at,
        })

    return records


def write_results(student_id, records, out_path):
    score = sum(1 for r in records if r["is_correct"])
    total = len(records)
    pct = round((score / total) * 100, 2) if total else 0

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("OFFLINE MCQ QUIZ - RESULTS\n")
        f.write("=" * 50 + "\n")
        f.write(f"Student ID : {student_id}\n")
        f.write(f"Date       : {datetime.now().isoformat(timespec='seconds')}\n")
        f.write(f"Score      : {score} / {total}  ({pct}%)\n")
        f.write("=" * 50 + "\n\n")

        for i, r in enumerate(records, start=1):
            mark = "CORRECT" if r["is_correct"] else "WRONG"
            f.write(f"Q{i}. {r['question']}\n")
            f.write(f"   Options shown : {r['options_shown']}\n")
            f.write(f"   Your answer   : {r['chosen']}\n")
            f.write(f"   Correct answer: {r['correct_answer']}\n")
            f.write(f"   Result        : {mark}\n")
            f.write(f"   Asked at      : {r['asked_at']}\n")
            f.write(f"   Answered at   : {r['answered_at']}\n\n")

    # also dump a machine-readable JSON version
    json_path = out_path.rsplit(".", 1)[0] + ".json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump({
            "student_id": student_id,
            "date": datetime.now().isoformat(timespec="seconds"),
            "score": score,
            "total": total,
            "percentage": pct,
            "records": records,
        }, f, indent=2)

    return score, total, pct, json_path


def main():
    parser = argparse.ArgumentParser(description="Offline single-attempt MCQ quiz")
    parser.add_argument("--questions", default="questions.json",
                         help="Path to the questions JSON file")
    parser.add_argument("--time-limit", type=int, default=30,
                         help="Seconds allowed per question (default: 30)")
    parser.add_argument("--id", default=None,
                         help="Student ID (skips the name prompt)")
    args = parser.parse_args()

    if not os.path.exists(args.questions):
        print(f"Question file not found: {args.questions}")
        sys.exit(1)

    student_id = args.id or input("Enter your name / student ID: ").strip()
    if not student_id:
        print("A student ID is required.")
        sys.exit(1)
    student_id = student_id.replace(" ", "_")

    lpath = check_and_create_lock(student_id)

    try:
        questions = load_questions(args.questions)
        print(f"\nLoaded {len(questions)} questions. Starting quiz for '{student_id}'...")
        input("Press Enter when you're ready to begin (no going back once started).")

        records = run_quiz(questions, args.time_limit)

        os.makedirs(RESULTS_DIR, exist_ok=True)
        out_path = os.path.join(RESULTS_DIR, f"{student_id}_results.txt")
        score, total, pct, json_path = write_results(student_id, records, out_path)

        finalize_lock(lpath, "COMPLETED")

        clear_screen()
        print("Quiz complete!")
        print(f"Score: {score}/{total} ({pct}%)")
        print(f"Detailed results saved to:\n  {out_path}\n  {json_path}")

    except KeyboardInterrupt:
        finalize_lock(lpath, "INCOMPLETE_INTERRUPTED")
        print("\n\nQuiz interrupted. This attempt is recorded as incomplete "
              "and cannot be retaken with this ID.")
        sys.exit(1)
    except Exception:
        finalize_lock(lpath, "INCOMPLETE_ERROR")
        raise


if __name__ == "__main__":
    main()
