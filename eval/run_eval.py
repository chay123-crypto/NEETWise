import csv
import json
import math
import os
import sys
import time

# Ensure repo root is on sys.path when running as `python eval/run_eval.py`
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import backend.chains as chains
import backend.chunk_stats as chunk_stats
from backend.config import EVAL_EMBEDDING, GROQ_API_KEY
from backend.retriever import retrievers_load
from backend.vectorstore import build_or_load
from datasets import Dataset
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_groq import ChatGroq
from ragas import RunConfig, evaluate
from ragas.metrics import AnswerRelevancy, faithfulness

MAX_QUESTIONS = 20
EVAL_MODEL = "openai/gpt-oss-20b"
SHORT_MAX_TOKENS = 220
LONG_MAX_TOKENS = 450
LONG_ANSWER_IDS = {"24", "25"}  # Allow 2 slightly longer multi-step answers


def disable_feedback_and_ddb():
    """Turn off feedback-based reranking and block any DynamoDB access."""

    def no_feedback_rerank(scored):
        out = [(doc, raw, raw) for doc, raw in scored]
        out.sort(key=lambda x: x[2], reverse=True)
        return out

    chains.rerank_with_feedback = no_feedback_rerank
    chunk_stats.rerank_with_feedback = no_feedback_rerank
    chunk_stats._refresh = lambda: None
    chunk_stats.record_votes = lambda *args, **kwargs: None


def get_top_chunks_deterministic(question, retriever, ce):
    """Mirror misconception_detection's chunk selection to record retrieved chunks."""
    retrieved = retriever.invoke(question)
    if not retrieved:
        return []
    pairs = [(question, c.page_content) for c in retrieved]
    scores = ce.predict(pairs)
    ranking = sorted(zip(scores, retrieved), key=lambda x: x[0], reverse=True)[:3]
    if ranking[0][0] < -5:
        return []
    return [c for _, c in ranking]


def format_chunks_for_csv(chunks):
    serialized = []
    for c in chunks:
        src = str(c.metadata.get("source", "")).replace("\\", "/").rsplit("/", 1)[-1]
        page = c.metadata.get("page")
        serialized.append(
            {
                "source": src,
                "page": (page + 1) if isinstance(page, int) else page,
                "text": c.page_content,
            }
        )
    return json.dumps(serialized, ensure_ascii=False)


def is_valid_score(val):
    return val is not None and not (isinstance(val, float) and math.isnan(val))


def main():
    disable_feedback_and_ddb()

    questions_path = os.path.join(ROOT_DIR, "eval", "questions.csv")
    results_path = os.path.join(ROOT_DIR, "eval", "results.csv")

    with open(questions_path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))[:MAX_QUESTIONS]

    print(f"Loaded {len(rows)} questions from {questions_path}")
    print(f"Model: {EVAL_MODEL} (no batching)")
    print(
        f"Token caps: short={SHORT_MAX_TOKENS} (2-3 lines target), "
        f"long={LONG_MAX_TOKENS} (Q{', Q'.join(sorted(LONG_ANSWER_IDS))})"
    )
    print("Loading vectorstore, LLMs, and retrievers...", flush=True)

    _, vectorstore, all_docs = build_or_load()
    ce, retriever = retrievers_load(all_docs, vectorstore)

    llm_short = ChatGroq(
        model=EVAL_MODEL,
        groq_api_key=GROQ_API_KEY,
        temperature=0.3,
        max_tokens=SHORT_MAX_TOKENS,
        reasoning_effort="low",
    )
    llm_long = ChatGroq(
        model=EVAL_MODEL,
        groq_api_key=GROQ_API_KEY,
        temperature=0.3,
        max_tokens=LONG_MAX_TOKENS,
        reasoning_effort="low",
    )
    evaluator_llm = ChatGroq(
        model=EVAL_MODEL,
        temperature=0,
        groq_api_key=GROQ_API_KEY,
    )
    evaluator_embeddings = HuggingFaceEmbeddings(
        model_name=EVAL_EMBEDDING,
        model_kwargs={"device": "cpu"},
    )
    # Groq rejects n > 1, so AnswerRelevancy must use strictness=1.
    answer_relevancy_metric = AnswerRelevancy(strictness=1)
    run_cfg = RunConfig(max_workers=1, max_retries=2, timeout=180)

    records = []
    score_indices = []
    ds_questions, ds_answers, ds_contexts, ds_ground_truths = [], [], [], []
    failures = []
    in_scope_total = 0
    off_topic_total = 0
    off_topic_passed = 0

    print("\n--- Generating answers for 30 questions ---", flush=True)
    for idx, row in enumerate(rows, 1):
        qid = row["id"]
        question = row["question"]
        mode = row["mode"].strip().lower()
        lang = row["language"].strip() or "English"
        answer_mode = row["answer_mode"].strip() or "Normal"
        in_scope = row["in_scope"].strip().lower() == "true"

        llm = llm_long if qid in LONG_ANSWER_IDS else llm_short
        answer = ""
        chunks = []
        error_msg = ""

        try:
            if mode == "misconception":
                stream = chains.misconception_detection(question, retriever, ce, llm)
                answer = "".join(
                    tok.content if hasattr(tok, "content") else str(tok)
                    for tok in stream
                ).strip()
                chunks = get_top_chunks_deterministic(question, retriever, ce)
            else:
                stream, chunks = chains.ask_ncert(
                    question, retriever, ce, llm, lang=lang, answer_mode=answer_mode
                )
                answer = "".join(str(tok) for tok in stream).strip()
        except Exception as e:
            error_msg = f"generation_error: {type(e).__name__}: {e}"
            failures.append((qid, error_msg))
            print(f"[{idx}/{len(rows)}] Q{qid} ERROR: {error_msg}", flush=True)

        guard_passed = ""
        if not in_scope:
            off_topic_total += 1
            blocked = (
                not error_msg
                and len(chunks) == 0
                and "not available in ncert" in answer.lower()
            )
            guard_passed = str(blocked)
            if blocked:
                off_topic_passed += 1
            print(f"[{idx}/{len(rows)}] Q{qid} (off-topic) guard_passed={blocked}", flush=True)
        else:
            in_scope_total += 1
            if not error_msg:
                if not answer or not chunks:
                    error_msg = "empty_answer_or_blocked_by_guard"
                    failures.append((qid, error_msg))
                    print(f"[{idx}/{len(rows)}] Q{qid} skipped: {error_msg}", flush=True)
                else:
                    score_indices.append(len(records))
                    ds_questions.append(question)
                    ds_answers.append(answer)
                    ds_contexts.append([c.page_content for c in chunks])
                    ds_ground_truths.append(row["reference_answer"])
                    tag = "long" if qid in LONG_ANSWER_IDS else "short"
                    print(
                        f"[{idx}/{len(rows)}] Q{qid} ({tag}) generated ({len(answer)} chars, {len(chunks)} chunks)",
                        flush=True,
                    )

        records.append(
            {
                "id": qid,
                "chapter": row["chapter"],
                "type": row["type"],
                "mode": mode,
                "language": lang,
                "answer_mode": answer_mode,
                "in_scope": row["in_scope"],
                "question": question,
                "reference_answer": row["reference_answer"],
                "answer": answer,
                "retrieved_chunks": format_chunks_for_csv(chunks),
                "guard_passed": guard_passed,
                "faithfulness": "",
                "answer_relevancy": "",
                "error": error_msg,
            }
        )
        time.sleep(1.0)

    faithfulness_scores = []
    relevancy_scores = []

    if score_indices:
        print(
            f"\n--- Scoring {len(score_indices)} in-scope questions with RAGAS ({EVAL_MODEL}) ---",
            flush=True,
        )
        try:
            ds = Dataset.from_dict(
                {
                    "question": ds_questions,
                    "answer": ds_answers,
                    "contexts": ds_contexts,
                    "ground_truth": ds_ground_truths,
                }
            )
            eval_res = evaluate(
                ds,
                metrics=[faithfulness, answer_relevancy_metric],
                llm=evaluator_llm,
                embeddings=evaluator_embeddings,
                run_config=run_cfg,
                raise_exceptions=False,
                show_progress=False,
            )
            df = eval_res.to_pandas()

            for pos, rec_idx in enumerate(score_indices):
                rec = records[rec_idx]
                qid = rec["id"]
                f_raw = float(df["faithfulness"].iloc[pos])
                r_raw = float(df["answer_relevancy"].iloc[pos])

                if is_valid_score(f_raw):
                    rec["faithfulness"] = f"{f_raw:.4f}"
                    faithfulness_scores.append(f_raw)
                else:
                    failures.append((qid, "faithfulness_nan"))

                if is_valid_score(r_raw):
                    rec["answer_relevancy"] = f"{r_raw:.4f}"
                    relevancy_scores.append(r_raw)
                else:
                    failures.append((qid, "answer_relevancy_nan"))

                if not is_valid_score(f_raw) or not is_valid_score(r_raw):
                    rec["error"] = "ragas_returned_nan"

                print(
                    f"  Q{qid}: faithfulness={rec['faithfulness'] or 'NaN'}, "
                    f"answer_relevancy={rec['answer_relevancy'] or 'NaN'}",
                    flush=True,
                )
        except Exception as e:
            err = f"ragas_error: {type(e).__name__}: {e}"
            print(f"ERROR during RAGAS: {err}", flush=True)
            for rec_idx in score_indices:
                records[rec_idx]["error"] = err
                failures.append((records[rec_idx]["id"], err))

    fieldnames = [
        "id",
        "chapter",
        "type",
        "mode",
        "language",
        "answer_mode",
        "in_scope",
        "question",
        "reference_answer",
        "answer",
        "retrieved_chunks",
        "guard_passed",
        "faithfulness",
        "answer_relevancy",
        "error",
    ]
    with open(results_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)

    print(f"\n=== EVALUATION SUMMARY (gpt-oss-20b, {len(rows)} questions) ===")
    print(f"Total questions: {len(rows)}")
    print(f"In-scope questions: {in_scope_total}")
    print(f"Faithfulness scored: {len(faithfulness_scores)} / {in_scope_total}")
    if faithfulness_scores:
        print(
            f"Mean Faithfulness: {sum(faithfulness_scores) / len(faithfulness_scores):.4f}"
        )
    print(f"Answer Relevancy scored: {len(relevancy_scores)} / {in_scope_total}")
    if relevancy_scores:
        print(
            f"Mean Answer Relevancy: {sum(relevancy_scores) / len(relevancy_scores):.4f}"
        )
    if off_topic_total:
        print(f"Off-topic guard passed: {off_topic_passed} / {off_topic_total}")
    print(f"Failures / NaNs: {len(failures)}")
    for qid, msg in failures:
        print(f"  Q{qid}: {msg}")
    print(f"Saved results to {results_path}")


if __name__ == "__main__":
    main()
