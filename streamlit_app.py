"""
Streamlit UI for the offline single-attempt MCQ quiz.

Run with:
    streamlit run streamlit_app.py

Keep this file in the same folder as quiz.py and questions.json - it reuses
the lock-file, question-loading, and results-writing logic from quiz.py so
both the terminal version and the web version stay consistent and share the
same one-shot-per-ID protection.
"""

import os
import json
import random
import time
from datetime import datetime

import streamlit as st

from quiz import (
    load_questions,
    lock_path,
    finalize_lock,
    write_results,
    LOCK_DIR,
    RESULTS_DIR,
)

QUESTIONS_FILE = "questions.json"
DEFAULT_TIME_LIMIT = 30

st.set_page_config(page_title="Offline MCQ Quiz", page_icon="📝", layout="centered")


# ---------------------------------------------------------------------------
# Lock helpers (web-friendly versions - no sys.exit, just return status)
# ---------------------------------------------------------------------------

def get_lock_status(student_id):
    os.makedirs(LOCK_DIR, exist_ok=True)
    path = lock_path(student_id)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return path, json.load(f)
    return path, None


def create_lock(path, student_id):
    with open(path, "w", encoding="utf-8") as f:
        json.dump({
            "student_id": student_id,
            "status": "IN_PROGRESS",
            "started_at": datetime.now().isoformat(timespec="seconds"),
        }, f, indent=2)


# ---------------------------------------------------------------------------
# Session state initialization
# ---------------------------------------------------------------------------

def init_state():
    defaults = {
        "stage": "login",       # login -> quiz -> done
        "student_id": "",
        "lock_path": None,
        "quiz_questions": [],   # shuffled questions, each with shuffled options
        "q_index": 0,
        "records": [],
        "q_start_time": None,
        "time_limit": DEFAULT_TIME_LIMIT,
        "selected_option": None,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


init_state()


def prepare_quiz(time_limit):
    questions = load_questions(QUESTIONS_FILE)
    shuffled = []
    for q in questions:
        opts = list(q["options"])
        random.shuffle(opts)
        shuffled.append({
            "question": q["question"],
            "options": opts,
            "answer": q["answer"],
        })
    random.shuffle(shuffled)
    st.session_state.quiz_questions = shuffled
    st.session_state.time_limit = time_limit
    st.session_state.q_index = 0
    st.session_state.records = []
    st.session_state.q_start_time = time.time()


# ---------------------------------------------------------------------------
# Stage: LOGIN
# ---------------------------------------------------------------------------

def render_login():
    st.title("📝 Offline MCQ Quiz")
    st.caption("Single attempt per ID. Once you start, you can't restart or go back.")

    if not os.path.exists(QUESTIONS_FILE):
        st.error(f"Question file '{QUESTIONS_FILE}' not found in this folder.")
        return

    student_id = st.text_input("Enter your name / student ID").strip()
    time_limit = st.number_input(
        "Time limit per question (seconds)", min_value=5, max_value=300,
        value=DEFAULT_TIME_LIMIT, step=5,
    )

    if st.button("Start Quiz", type="primary", disabled=not student_id):
        clean_id = student_id.replace(" ", "_")
        path, info = get_lock_status(clean_id)

        if info is not None:
            st.error(
                f"This ID already attempted the quiz.\n\n"
                f"- Status: **{info.get('status')}**\n"
                f"- Started: {info.get('started_at')}\n\n"
                "The quiz can only be taken once per ID. An administrator "
                f"can delete the lock file in `{LOCK_DIR}/` to reset it."
            )
            return

        create_lock(path, clean_id)
        st.session_state.student_id = clean_id
        st.session_state.lock_path = path
        prepare_quiz(int(time_limit))
        st.session_state.stage = "quiz"
        st.rerun()


# ---------------------------------------------------------------------------
# Stage: QUIZ
# ---------------------------------------------------------------------------

def submit_answer(chosen_text, correct_answer, q, timed_out=False):
    now = time.time()
    st.session_state.records.append({
        "question": q["question"],
        "options_shown": q["options"],
        "chosen": chosen_text,
        "correct_answer": correct_answer,
        "is_correct": (chosen_text == correct_answer),
        "asked_at": datetime.fromtimestamp(st.session_state.q_start_time).isoformat(timespec="seconds"),
        "answered_at": datetime.fromtimestamp(now).isoformat(timespec="seconds"),
    })
    st.session_state.q_index += 1
    st.session_state.q_start_time = time.time()
    st.session_state.selected_option = None

    if st.session_state.q_index >= len(st.session_state.quiz_questions):
        finish_quiz()
        st.session_state.stage = "done"


def finish_quiz():
    os.makedirs(RESULTS_DIR, exist_ok=True)
    out_path = os.path.join(RESULTS_DIR, f"{st.session_state.student_id}_results.txt")
    score, total, pct, json_path = write_results(
        st.session_state.student_id, st.session_state.records, out_path
    )
    finalize_lock(st.session_state.lock_path, "COMPLETED")
    st.session_state.score = score
    st.session_state.total = total
    st.session_state.pct = pct
    st.session_state.out_path = out_path
    st.session_state.json_path = json_path

#there ui bug with loading the questions
def render_quiz():
    questions = st.session_state.quiz_questions
    idx = st.session_state.q_index
    total = len(questions)
    q = questions[idx]

    elapsed = time.time() - st.session_state.q_start_time
    remaining = max(0, st.session_state.time_limit - elapsed)

    st.progress(idx / total, text=f"Question {idx + 1} of {total}")
    timer_slot = st.empty()
    timer_slot.metric("Time remaining", f"{int(remaining)}s")

    st.subheader(q["question"])

    choice = st.radio(
        "Choose one:", q["options"], index=None, key=f"radio_{idx}"
    )

    col1, col2 = st.columns([1, 1])
    submit_clicked = col1.button("Submit Answer", type="primary", disabled=(remaining <= 0))
    col2.caption("You cannot go back to a previous question once submitted.")

    if remaining <= 0:
        st.warning("Time's up for this question - moving on.")
        submit_answer(None, q["answer"], q, timed_out=True)
        st.rerun()

    if submit_clicked:
        submit_answer(choice, q["answer"], q)
        st.rerun()

    # Auto-refresh once per second so the countdown actually ticks down
    time.sleep(1)
    st.rerun()


# ---------------------------------------------------------------------------
# Stage: DONE
# ---------------------------------------------------------------------------

def render_done():
    st.title("✅ Quiz Complete")
    st.metric("Score", f"{st.session_state.score} / {st.session_state.total}",
               f"{st.session_state.pct}%")

    st.success(f"Results saved to `{st.session_state.out_path}` and "
               f"`{st.session_state.json_path}`")

    with open(st.session_state.out_path, "r", encoding="utf-8") as f:
        txt_data = f.read()
    with open(st.session_state.json_path, "r", encoding="utf-8") as f:
        json_data = f.read()

    st.download_button("⬇️ Download results (.txt)", txt_data,
                        file_name=os.path.basename(st.session_state.out_path))
    st.download_button("⬇️ Download results (.json)", json_data,
                        file_name=os.path.basename(st.session_state.json_path))

    with st.expander("Review your answers"):
        for i, r in enumerate(st.session_state.records, start=1):
            icon = "✅" if r["is_correct"] else "❌"
            st.markdown(f"**{icon} Q{i}. {r['question']}**")
            st.write(f"Your answer: {r['chosen']}  |  Correct answer: {r['correct_answer']}")

    st.info("This ID has now completed the quiz and cannot take it again "
            "(the lock file prevents a retake).")


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

if st.session_state.stage == "login":
    render_login()
elif st.session_state.stage == "quiz":
    render_quiz()
elif st.session_state.stage == "done":
    render_done()
