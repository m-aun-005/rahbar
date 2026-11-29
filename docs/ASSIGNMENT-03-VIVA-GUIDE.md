# RAHBAR Assignment 03 — Viva Guide

This guide is based on the actual repository. Use it to explain the design, locate files, demonstrate the pipeline, and answer common TA questions.

## 1. Thirty-second introduction

> RAHBAR is a grounded retrieval-augmented question-answering system for institutional policy documents. Assignment 03 adds the RAGOps lifecycle: corpus verification, quarantine, incremental indexing, version archives, deletion tombstones, module/retrieval/end-to-end evaluation, persistent traces, coverage drift checks, Kubernetes rollouts, and a ConfigMap-controlled release gate. The API is a read-only consumer of ChromaDB; a single Kubernetes Job is the writer. This prevents concurrent vector-store writes from API replicas and makes ingestion repeatable.

The safety principle is **fluency is not factuality**: the model may answer only from retrieved evidence, must cite evidence, and must abstain when the corpus does not contain the answer.

## 2. Architecture to draw

~~~text
Browser/UI -> Ingress -> FastAPI API
                         |-> Redis semantic cache
                         |-> ChromaDB retrieval
                         |-> LLM provider (Ollama/hosted/stub)

Corpus/PVC -> indexer Job (single writer)
              verify -> extract -> clean -> chunk -> embed -> store

ConfigMap -> API and indexer settings
Secret    -> optional hosted-model API key
~~~

Objects:

- 'api' Deployment: serves /api/ask, health, readiness and metrics; it does not write the index.
- 'indexer' Job/CronJob: the normal Chroma writer.
- 'chroma' StatefulSet + PVC: persistent vector store.
- 'redis' Deployment/PVC: semantic cache and invalidation.
- 'api-candidate' Deployment and candidate collection: isolated experiment; it is not automatically promoted.
- Evaluation Jobs: measure the live Service and save JSON results to the RAGOps PVC.

## 3. RAG and AI-engineering concepts

RAG means retrieval-augmented generation. The system embeds the query, retrieves top-k chunks from Chroma, applies version/relevance filters, and gives only selected context to the answer provider. The LLM is not treated as the source of truth.

Controls implemented here:

1. Grounding: generation receives retrieved chunks.
2. Schema-constrained output: the Answer contract is in 'api/app/schemas.py'.
3. Abstention: no/low evidence produces 'answered_from_context: false'.
4. Citation verification: citations must match retrieved source/section/page data.
5. Prompt-injection resistance: hostile text in a document is data, not an instruction.
6. Semantic cache safety: Redis uses a configured similarity threshold and is invalidated after indexing.
7. Provider separation: Ollama, hosted and deterministic stub providers share an interface.
8. Traceability: each query records retrieval, prompt, provider, guardrails, citations and timings.

If asked why a model can answer incorrectly: retrieval and generation are separate failure points. A correct passage must first be retrieved, and a small local model can still phrase an answer badly. The evaluation measures both retrieval and end-to-end answer quality.

## 4. Assignment 03 pipeline

### Verification and updates

'indexer/pipeline/verify.py' checks quality, completeness, recency and uniqueness. Bad files are quarantined; superseded versions are archived; a JSON report is written. Batch B deliberately contains duplicates, a near duplicate, corrupt/truncated content, missing metadata, a newer version and an injection example.

Observed Batch B evidence: 10 seen, 5 verified and 5 quarantined.

### Extraction and cleaning

'extract.py' handles machine-readable PDFs, scanned PDF OCR and HTML. 'clean.py' removes running headers/page noise while preserving clause numbers and section identifiers. HTML tables are preserved so values remain associated with their headings.

### Chunking

'chunk.py' splits by headings, clauses, paragraphs and sentence boundaries. The shipped configuration is 400 tokens with 50-token overlap. Chunk metadata retains document ID, source, section and page.

### Embedding and storage

'embed.py' uses 'nomic-embed-text' (768 dimensions) when Ollama is available and has a deterministic lexical fallback for offline/CI. 'store.py' compares fingerprints and embeds only changed chunks. A repeat run should show 'chunks_to_embed: 0' and 'chunks_embedded: 0'.

### Query runtime

'api/app/services/answer.py' performs cache lookup, retrieval, relevance/abstention handling, provider generation, citation validation and trace writing. '/readyz' checks dependencies and embedding compatibility; '/healthz' checks only process liveness.

### Evaluation and release gate

'eval/ragops_suite.py' runs module, retrieval and end-to-end evaluations twice, then a typo-noise run. 'eval/release_gate.py' compares baseline and candidate JSON files against thresholds from 'k8s/base/ragops-gate-config.yaml'.

The original gate decision is authoritative. A relaxed threshold-sensitivity pass only proves that the ConfigMap controls the gate; it does not make a rejected candidate production-ready.

## 5. Folder map

### 'api/'

- 'app/main.py': FastAPI application.
- 'app/schemas.py': request, answer and citation contracts.
- 'app/services/answer.py': retrieval → generation → guardrails.
- 'app/retrieval/chroma.py': Chroma retrieval client.
- 'app/providers/llm/': Ollama, hosted, stub and common provider interface.
- 'app/tracing.py': persistent query traces.
- 'app/routes/': '/api/ask', '/healthz', '/readyz', '/metrics'.
- 'api/eval/': evaluation utilities copied into the API image.
- 'tests/': API unit tests.

### 'indexer/'

- 'pipeline/run.py': 'python -m pipeline.run' entry point.
- 'extract.py', 'clean.py', 'chunk.py', 'embed.py', 'store.py': ingestion stages.
- 'verify.py', 'verify_cli.py': verification, quarantine and reports.
- 'delete_document.py': deletion/tombstone request.
- 'restore_version.py': restore archived content.
- 'index_report.py': chunk counts by document.
- 'models.py', 'config.py': data model and environment settings.
- 'Dockerfile', 'Dockerfile.ci': production and CI images.
- 'tests/': indexer tests.

### 'corpus/'

- 'MANIFEST.md', 'sources.yaml': source/provenance records.
- 'fetch.py': download and hash sources.
- 'batch_b/': adversarial Assignment 03 documents.
- 'raw/': private source PDFs/HTML; never commit these files.

### 'eval/'

- 'golden.jsonl': final 33-question set; 28 answerable and 5 must-abstain.
- 'human_labels.jsonl': eight manual answer-faithfulness labels.
- 'check_golden.py': validates count, provenance, pages and review flags.
- 'ragops_suite.py', 'run_eval.py': evaluation harnesses.
- 'release_gate.py', 'ragops-config.json': release decision.
- 'coverage.py', 'live_queries.jsonl', 'golden_expansion.jsonl': coverage drift.
- 'fixtures/': small fictional corpus used by CI E2E.
- 'results/': measured JSON and console outputs; do not hand-edit metrics.

### 'k8s/'

- 'namespace.yaml', 'serviceaccount.yaml', 'configmap.yaml', 'secret.placeholder.yaml': namespace/config/security.
- 'chroma-statefulset.yaml', 'redis-deployment.yaml', PVCs: data services.
- 'indexer-job.yaml', 'reindex-cronjob.yaml': single-writer ingestion.
- 'api-deployment.yaml', 'api-candidate.yaml', 'services.yaml', 'ingress.yaml': API/UI exposure.
- 'eval-*.yaml', 'index-report-job.yaml': evaluation/report Jobs.
- 'delete-document-demo-job.yaml', 'restore-*.yaml': deletion and restore demos.
- 'networkpolicy.yaml', 'hpa.yaml': isolation and scaling.
- 'overlays/dev' and 'overlays/prod': environment-specific Kustomize.
- 'README.md': full Kubernetes runbook.

### 'docs/', 'traces/', evidence and report

- 'docs/PIPELINE.md': detailed ingestion/evaluation design.
- 'docs/ENGINEERING-NOTES.md': architecture decision explanations.
- 'docs/adr/': architecture decision records.
- 'traces/': JSONL traces and reconstruction scripts.
- 'screenshots and evidence/': captured Assignment 03 outputs.
- 'output/pdf/Assignment_03_RAHBAR_Report_FINAL.pdf': final report artifact.

## 6. GitHub concepts

- **Repository:** versioned code, manifests, tests and documentation.
- **Branch:** isolated development line. 'dev' carried Assignment 03; 'main' is the release/submission branch.
- **Commit:** immutable snapshot with author and message.
- **Pull request:** reviewable comparison from a feature/dev branch into 'main'; CI runs on the proposed merge.
- **Merge:** combines reviewed history; it does not itself prove a deployment is healthy.
- **GitHub Actions:** '.github/workflows/ci.yml' runs lint, typing, tests, golden validation, manifest checks, image builds/scans and fixture E2E.
- **Branch protection:** requires successful checks before merge.
- **Personal Access Token:** HTTPS Git credential; workflow-file changes require the 'workflow' scope.

Useful commands:

~~~bash
git status --short --branch
git log --oneline --decorate -10
git fetch origin
git branch -vv
git diff origin/main...origin/dev --stat
git push origin dev
~~~

Never commit 'corpus/raw/', API keys, '.env', kubeconfig files or generated secrets.

## 7. Docker concepts

- A Dockerfile is an image recipe; an image contains code/dependencies; a container runs an image.
- 'api/Dockerfile', 'indexer/Dockerfile' and 'ui/Dockerfile' build the three services.
- Images run as non-root users where configured and expose health probes.
- 'docker build -t name:tag path' builds an image; 'minikube image load' copies it into Minikube; Kind CI loads local images into its own cluster.
- The CI image contains only 'eval/fixtures'; real PDFs/HTML remain outside Git and are seeded into a PVC.
- Trivy scans images for known vulnerabilities.

## 8. Kubernetes concepts

- **Namespace:** isolates Rahbar resources.
- **Deployment:** maintains long-running replicas and rolling updates.
- **StatefulSet:** stable Chroma identity and persistent storage.
- **Job:** finite task such as indexing or evaluation.
- **CronJob:** scheduled future re-index Jobs.
- **Service:** stable DNS/virtual IP in front of Pods.
- **ConfigMap:** non-secret runtime configuration.
- **Secret:** sensitive API key, never committed.
- **PVC:** storage independent of Pod lifetime.
- **Probes:** liveness restarts; readiness controls traffic; startup allows slow initialization.
- **NetworkPolicy:** default-deny plus explicitly allowed traffic.
- **Kustomize:** composes base manifests and overlays.

Inspection:

~~~bash
minikube status
kubectl get pods,svc,deploy,statefulset,job,pvc -n rahbar
kubectl describe pod <pod> -n rahbar
kubectl logs job/indexer -n rahbar
kubectl rollout status deployment/api -n rahbar --timeout=5m
kubectl get endpoints api -n rahbar -o wide
kubectl top pods -n rahbar
~~~

GitHub Actions uses its own Kind cluster, so local Minikube may remain stopped while CI runs.

## 9. Pre-viva runbook

### Recommended: show saved evidence and CI

1. Open the latest green GitHub Actions run on merged 'main'.
2. Open the merged PR and show changed files and checks.
3. Open 'output/pdf/Assignment_03_RAHBAR_Report_FINAL.pdf'.
4. Keep this guide, 'README.md', 'docs/PIPELINE.md', 'k8s/README.md' and 'eval/GOLDEN-REVIEW.md' available.

### Local smoke test

Run from the repository root in WSL. Do not run long Jobs immediately before the viva unless there is enough memory/time.

~~~bash
minikube start --driver=docker
kubectl get nodes
kubectl get pods -n rahbar
kubectl exec deployment/api -n rahbar -- python -c \\
  "import os; print(os.getenv('CHROMA_COLLECTION'), os.getenv('EMBED_MODEL'), os.getenv('EMBED_MODEL_VERSION'))"
kubectl exec deployment/api -n rahbar -- python -c "import json,urllib.request; d=json.dumps({'question':'When is a student allowed to register for FYP-II?'}).encode(); r=urllib.request.Request('http://127.0.0.1:8000/api/ask',data=d,headers={'Content-Type':'application/json'}); print(urllib.request.urlopen(r,timeout=120).read().decode())"
~~~

Expected concept: FYP-II is allowed only after successful completion of FYP-I, with citations to the academic-rules document.

### Re-index

~~~bash
kubectl delete job indexer -n rahbar --ignore-not-found
kubectl apply -f k8s/base/indexer-job.yaml
kubectl wait --for=condition=complete job/indexer -n rahbar --timeout=30m
kubectl logs job/indexer -n rahbar
~~~

Look for 'verification complete', 'incremental plan', 'incremental update complete', and 'indexer finished'. An unchanged second run should report zero chunks embedded.

### Evaluate

~~~bash
kubectl delete job ragops-baseline-eval -n rahbar --ignore-not-found
kubectl apply -f k8s/base/eval-baseline-job.yaml
kubectl wait --for=condition=complete job/ragops-baseline-eval -n rahbar --timeout=60m
kubectl logs job/ragops-baseline-eval -n rahbar --tail=100

kubectl delete job ragops-eval -n rahbar --ignore-not-found
kubectl apply -f k8s/base/eval-job.yaml
kubectl wait --for=condition=complete job/ragops-eval -n rahbar --timeout=60m
kubectl logs job/ragops-eval -n rahbar --tail=100
~~~

Do not confuse a relaxed-threshold 'RELEASE GATE PASSED' sensitivity demo with the original gate decision.

## 10. Traces, metrics and rollback

~~~bash
python3 traces/trace.py q01 --log traces/queries.jsonl
python3 traces/summarize.py --log traces/queries.jsonl --hours 24
kubectl port-forward svc/api -n rahbar 18000:8000
curl -fsS http://127.0.0.1:18000/metrics
~~~

A trace contains query ID, provider/model, collection, retrieved chunks, prompt/answer, citations, guardrail actions and timings. A citation alone does not prove faithfulness; the reviewer checks that the answer is supported.

Rollback demonstration: temporarily set the live Deployment to an empty collection, observe the bad revision, run 'kubectl rollout undo deployment/api', wait for rollout, then verify the restored collection/model and a fresh grounded answer. This demonstrates operational rollback, not promotion of a rejected candidate.

## 11. Golden set and human review

'eval/check_golden.py' validates the final 33-question set. The final shape is 28 answerable and 5 must-abstain questions, with hard questions and page-level provenance.

'human_reviewed' means the ground-truth source/page was checked. 'human_labels.jsonl' means an actual generated answer was checked for faithfulness. The release gate requires at least eight of the latter. A citation alone is not enough.

~~~bash
python3 eval/check_golden.py
~~~

Expected:

~~~text
GOLDEN SET READY
~~~

## 12. Likely viva questions

**Why is indexing a Job?** API replicas are readers. A single writer prevents Chroma write races, avoids re-embedding on every restart and separates a long task from readiness probes.

**Why a PVC?** Chroma data, Redis data, reports and traces survive Pod replacement.

**What happens when a document changes?** Verification records version/content, fingerprints identify changed chunks, only changed chunks are embedded, and stale cache entries are invalidated.

**How are duplicates handled?** Exact SHA-256 comes first; near duplicates require embedding cosine and shared word-shingle thresholds.

**What is a tombstone?** A persistent deletion request consumed by indexing; it removes vectors while preserving an audit event.

**What is top-k?** The number of highest-scoring chunks passed to generation. The candidate experiment changes it in a separate ConfigMap/collection.

**What is recall@5?** The fraction of expected relevant source/section pairs in the first five retrieved chunks.

**Why can a fluent answer still fail?** The gate also measures retrieval, faithfulness, citation validity, abstention correctness and latency.

**Why use the stub provider?** It is deterministic and offline for CI plumbing; it is not a substitute for real-model quality.

**What does the injection test prove?** A malicious sentence inside a document remains data and cannot override system instructions.

**How do you recover a bad deployment?** Inspect rollout history, undo the Deployment revision, wait for rollout, verify endpoints and run a fresh query/trace.

**Docker versus Kubernetes?** Docker packages/runs images; Kubernetes schedules containers and manages networking, storage, probes, replicas and Jobs.

## 13. Evidence index

| Topic | Evidence |
|---|---|
| Batch B verification | 'eval/results/batch-b-initial-verification.json', 'screenshots and evidence/a1_batchb verification.txt' |
| Idempotent indexing | 'eval/results/deletion-indexer.txt', 'screenshots and evidence/A2_idempotent_reindex.png' |
| Deletion/restore | 'eval/results/deletion-before.txt', 'deletion-demo.txt', 'deletion-after.txt', 'deletion-restore-indexreport.txt' |
| Evaluation | 'eval/results/baseline-ragops.json', 'candidate-ragops.json' and console screenshots |
| Gate rejection | 'eval/results/gate-original-reject.txt' |
| Sensitivity demonstration | 'eval/results/gate-threshold-sensitivity-pass.txt' |
| Traces/injection | 'traces/d4-injection-guardrail.jsonl', 'traces/q01-trace.txt' through 'q08-trace.txt' |
| Rollback | 'eval/results/live-rollback-transcript.txt', 'screenshots and evidence/F_live_rollback_and_restored_trace.txt' |
| Metrics/resources | 'eval/results/metrics-port-forward.txt', namespace-resource evidence |
| CI/images | '.github/workflows/ci.yml', Dockerfiles and the GitHub Actions run |

## 14. Honesty checklist

- Say “measured” only for values in saved results/traces.
- The original gate decision is authoritative; a relaxed-threshold pass is only a sensitivity demo.
- Do not claim a rejected candidate was promoted.
- Do not claim source PDFs/HTML are in Git; they are intentionally seeded outside Git.
- Keep the final report and evidence folder available even if generated artifacts are not committed.
- If asked to rerun a long Job, show the saved result first and run it only with enough memory/time.

