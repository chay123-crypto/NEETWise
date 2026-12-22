# 🧬 NeetWise

**A RAG-powered Biology tutor for NEET aspirants — grounded strictly in NCERT textbooks.**

> Ask any Biology question. Get a clear, cited answer. Or type what you *think* you understand — and get corrected.

🚀 **[Live Demo on Hugging Face Spaces](https://huggingface.co/spaces/chay123-crypto/NeetWise)** · 🟢 Monitored via GitHub Actions keep-alive pings every 5 minutes.

---

## What It Does

NeetWise is a domain-specific Q&A chatbot built for students preparing for the NEET biology exam. Unlike general-purpose LLMs that can hallucinate or go off-syllabus, NeetWise answers *only* from NCERT Class 11 and Class 12 Biology textbooks — with source citations.

It has two core modes:

**📖 Ask a Question**
Type any biology question and get a detailed, NCERT-grounded answer with chapter and page citations. Supports English and Hinglish output, and a "Simple mode" for easier explanations.

**🔍 Misconception Checker**
Write what you think you understand about a concept. The app evaluates it against NCERT content and tells you if you're right, wrong, or partially correct — with specific corrections.

---

## Architecture

```
User Query
    │
    ▼
Ensemble Retriever (BM25 + FAISS)
    │  BM25 weight: 0.35  │  FAISS weight: 0.65
    ▼
Cross-Encoder Reranker (ms-marco-MiniLM-L-6-v2)
    │  Top-3 chunks selected
    ▼
LLM (GPT OSS 120B via Groq; high reasoning effort)
    │  Streamed response via SSE
    ▼
Answer + Chapter/Page Citations
    │
    ├── Save answer + source chunk IDs in DynamoDB
    ▼
Student rating (👍 / 👎) → chunk vote totals → feedback-aware reranking
```

The retrieval pipeline uses an ensemble of BM25 (keyword) and FAISS (semantic) retrievers for broad recall, followed by a cross-encoder and feedback-aware reranking to select the most relevant chunks. Student ratings are stored in DynamoDB and associated with the chunks used for the answer. Chunk vote totals can then influence later retrieval rankings.

An out-of-domain guard is also in place — if the best reranker score is below a threshold, the app declines to answer rather than hallucinate.

---

## Tech Stack

| Component | Technology |
|---|---|
| LLM | GPT OSS 120B (via Groq API, high reasoning effort) |
| Embeddings | `sentence-transformers/all-MiniLM-L6-v2` |
| Vector Store | FAISS |
| Keyword Retriever | BM25 (LangChain) |
| Reranker | `cross-encoder/ms-marco-MiniLM-L-6-v2` |
| Feedback storage | Amazon DynamoDB (answer feedback and chunk vote totals) |
| Framework | Flask + LangChain |
| Frontend | HTML (Jinja2) + Tailwind CSS v4 + TypeScript |
| Deployment | Hugging Face Spaces (Docker) |
| Streaming | Server-Sent Events (SSE) |
| Monitoring | GitHub Actions keep-alive cron & UptimeRobot (5-min interval) |

---

## Knowledge Base

Covers all NCERT Biology chapters for Classes 11 and 12:

**Class 11** — The Living World, Biological Classification, Plant Kingdom, Animal Kingdom, Cell Biology, Biomolecules, Cell Division, Photosynthesis, Respiration, Neural & Chemical Coordination, and more (19 chapters).

**Class 12** — Reproduction, Genetics & Inheritance, Molecular Biology, Evolution, Human Health, Biotechnology, Ecology, Biodiversity (13 chapters).

---

## Features

- **Streaming responses** — tokens appear as they're generated, no waiting for the full answer
- **Source citations** — every answer cites the NCERT chapter and page number
- **Hinglish support** — answers in a Hindi-English mix for students more comfortable in that register (no Devanagari script)
- **Simple mode** — explains concepts using everyday analogies, suited for beginners
- **Misconception detection** — evaluates student understanding and gives targeted corrections
- **Answer feedback** — students can rate an answer with 👍 or 👎; duplicate ratings for the same answer are rejected
- **Feedback-aware retrieval** — answer ratings update per-chunk vote totals, which are used to rerank chunks in later answers
- **Out-of-domain rejection** — refuses to answer non-biology or off-NCERT questions

---

## Answer Feedback Loop (DynamoDB)

The feedback loop uses two DynamoDB tables in the same AWS region:

| Table | Default name | Partition key | Purpose |
|---|---|---|---|
| Answer feedback | `neetwise_feedback` | `message_id` (String) | Stores each answer, citations, associated chunk IDs, and the student's rating |
| Chunk statistics | `neetwise_chunk_stats` | `chunk_id` (String) | Stores aggregate `ups` and `downs` for each source chunk |

The answer feedback table also needs a global secondary index named `rating-index`, with `rating_key` (String) as its partition key and `feedback_at` (String) as its sort key. The table definitions are provided in [`ddb_tables/feedback_tables.json`](./ddb_tables/feedback_tables.json) and [`ddb_tables/chunk_table.json`](./ddb_tables/chunk_table.json).

Create the tables with the AWS CLI, using credentials for an AWS account that is allowed to create DynamoDB tables:

```powershell
aws dynamodb create-table --cli-input-json file://ddb_tables/feedback_tables.json --region ap-south-1
aws dynamodb create-table --cli-input-json file://ddb_tables/chunk_table.json --region ap-south-1
```

Wait until both tables are `ACTIVE` before starting the app. In the AWS Console, select **Asia Pacific (Mumbai) / `ap-south-1`** and open **DynamoDB → Tables** to see them.

Configure the app's `.env` file:

```env
GROQ_API_KEY=your_groq_api_key
AWS_REGION=ap-south-1
DDB_TABLE=neetwise_feedback
DDB_CHUNK_TABLE=neetwise_chunk_stats
```

Configure AWS credentials using an AWS CLI profile (`aws configure`) or the environment/role credentials appropriate to your deployment. The app's AWS identity needs DynamoDB permissions to `PutItem` and `UpdateItem` on the answer feedback table, `UpdateItem` and `Scan` on the chunk statistics table, and `Query` on the answer feedback table's `rating-index`. Do not put AWS access keys in source control.

After an answer is generated, its source chunk IDs are saved with the answer. A student can submit one rating per answer; the first rating updates each associated chunk's `ups` or `downs` counter. During retrieval, feedback is refreshed from DynamoDB every 10 minutes and only affects ranking after a chunk has at least three votes. New chunks have no stats item until they receive a vote.

```text
adjusted_score = cross_encoder_score - FB_WEIGHT × (downs - ups) / (total_votes + 5)
```

`FB_WEIGHT` defaults to `1.0`; the `+5` smooths small vote counts.

> The table JSON files define table creation only. They do not create tables automatically when the Flask app starts.

---

## Running Locally

```bash
git clone https://huggingface.co/spaces/chay123-crypto/NeetWise
cd NeetWise
pip install -r requirements.txt
```

Add your NCERT PDF files to:
```
datasets/kebo1dd/   ← Class 11 PDFs (kebo101.pdf ... kebo119.pdf)
datasets/lebo1dd/   ← Class 12 PDFs (lebo101.pdf ... lebo113.pdf)
```

Then run:
```bash
python app.py
```

The app will be available at `http://localhost:7860`.

> **Note:** On first run, the vectorstore is built from the PDFs and saved to `data/index/` (with cached documents in `data/all_docs.pkl`). Subsequent runs load it directly.

If you edit the frontend script in `static/main.ts`, recompile it to `static/main.js` with:
```bash
npm install
npx tsc
```

---

## Project Structure

```
NeetWise/
├── app.py                   # Flask routes, SSE streaming
├── backend/
│   ├── __init__.py
│   ├── chains.py            # RAG chains, misconception detection, citation logic
│   ├── retriever.py         # BM25 + FAISS ensemble, cross-encoder setup
│   ├── vectorstore.py       # FAISS index build/load
│   ├── loaders.py           # PDF loading and chunking
│   ├── config.py            # Models, paths, chapter map
│   ├── evaluation.py        # Retrieval evaluation utilities (RAGAS)
│   ├── db_logger.py         # DynamoDB answer logging and feedback storage
│   └── chunk_stats.py       # Chunk vote totals and feedback-based reranking
├── data/
│   ├── all_docs.pkl         # Cached NCERT document store
│   └── index/               # Saved FAISS index (generated on first run)
├── ddb_tables/              # DynamoDB table creation definitions
├── eval/
│   ├── questions.csv        # 20-question NCERT Biology evaluation set
│   ├── results.csv          # Per-question answers, retrieved chunks & RAGAS scores
│   └── run_eval.py          # Standalone RAGAS evaluation script
├── static/
│   ├── main.ts              # Frontend TypeScript source
│   └── main.js              # Compiled JS served by Flask
├── templates/
│   └── index.html           # Responsive Tailwind CSS v4 frontend
├── .github/workflows/       # Scheduled keep-alive ping workflow
├── Dockerfile               # Container config for deployment
├── package.json             # TypeScript dev dependency
├── tsconfig.json            # TypeScript compiler config
└── requirements.txt         # Python dependencies
```

---

## Evaluation

The RAG pipeline was evaluated using [RAGAS](https://docs.ragas.io/) via [`eval/run_eval.py`](./eval/run_eval.py) on **20 NCERT Biology questions** covering 20 chapters across Class 11 and Class 12 ([`eval/questions.csv`](./eval/questions.csv)) with `openai/gpt-oss-20b` (feedback reranking disabled, `AnswerRelevancy(strictness=1)`):

| Metric | Score | Scored |
|---|---|---|
| Faithfulness | **0.8197** | 18 / 20 |
| Answer Relevancy | **0.9340** | 20 / 20 |

- **Answer Relevancy (0.9340)** — all 20 answers scored high on relevance to the biology questions asked.
- **Faithfulness (0.8197)** — 18 of 20 answers were scored (`Q4` and `Q11` hit `LLMDidNotFinishException` during judge generation).
- Full per-question answers, retrieved chunks, and scores are recorded in [`eval/results.csv`](./eval/results.csv). (An earlier 6-question benchmark helper also exists in `backend/evaluation.py`.)

---

## Limitations

- Answers are limited to NCERT content — advanced or competitive-level biology beyond the syllabus won't be covered
- The app runs on CPU; reranking adds a small latency per query
- Currently supports English and Hinglish only

---

## Monitoring

Live uptime is monitored via [UptimeRobot](https://uptimerobot.com), which pings the app every 5 minutes and triggers an alert if it goes down — ensuring the demo stays reliably accessible.

---

## Future Improvements

- **React or Next.js frontend** — replace Jinja/HTML templates with a proper component-based UI for better UX and maintainability
- **Multi-subject support** — extend the knowledge base to Physics and Chemistry for full NEET coverage
- **Chat history** — add conversational memory so students can ask follow-up questions in context
- **Quiz mode** — auto-generate MCQs from retrieved chunks to help students self-test
- **Evaluation dashboard** — wire up `backend/evaluation.py` to a visible benchmark tracking retrieval quality (MRR, NDCG) over time
- **Replace pickle store** — migrate `data/all_docs.pkl` to JSON/Parquet to remove the HuggingFace security flag

---

## Author

Built by [chay123-crypto](https://huggingface.co/chay123-crypto)
