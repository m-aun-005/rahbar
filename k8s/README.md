# RAGOps Kubernetes runbook

Run these commands from the repository root in your Ubuntu/WSL terminal (the same WSL distribution where you started Minikube). The Assignment 03 demo requires Minikube/Kubernetes; Docker-only runs do not satisfy Part F.

## 1. Prepare the cluster and images

```bash
minikube start --driver=docker --cni=calico --memory=6144 --cpus=4
minikube addons enable metrics-server
minikube addons enable ingress
ollama pull llama3.2:3b
ollama pull nomic-embed-text
docker build -t rahbar-api:dev api
docker build -t rahbar-indexer:dev indexer
docker build -t rahbar-ui:dev ui
minikube image load rahbar-api:dev
minikube image load rahbar-indexer:dev
minikube image load rahbar-ui:dev
kubectl apply -k k8s/base
kubectl wait --for=condition=ready pod -l app=chroma -n rahbar --timeout=180s
kubectl wait --for=condition=ready pod -l app=redis -n rahbar --timeout=90s
```

Keep Ollama listening on the host address used by `OLLAMA_URL` in `k8s/base/configmap.yaml`. If the Minikube VM cannot reach it, set `OLLAMA_HOST=0.0.0.0`, restart Ollama, and update the ConfigMap URL for the host's reachable address.

## 2. Fetch and persist the two document batches

Assignment 02 corpus documents are intentionally not committed. Fetch them locally, then seed the data PVC. `scripts/seed-data.ps1` copies the fetched files, `_index.json`, and Batch B; it leaves the PVC mounted until all copies finish.

```bash
python corpus/fetch.py
bash scripts/seed-data.sh
kubectl get pvc -n rahbar
```

For a repeatable second seed, inspect the existing `/data/corpus` contents first. Failed Batch B files are moved to `/data/corpus/batch_b/quarantine`; verification JSON is written under each corpus root's `reports` directory. Archived versions are kept under `archive/<logical-document-id>/<version>`.

## 3. Part A: verify and index the original corpus

The indexer Job is deliberately applied after the PVC is seeded. It verifies first, then cleans, chunks, embeds only changed chunks, and writes to Chroma. Repeat the Job to capture the unchanged-corpus zero-embedding evidence.

```powershell
kubectl apply -f k8s/base/indexer-job.yaml
kubectl wait --for=condition=complete job/indexer -n rahbar --timeout=30m
kubectl logs job/indexer -n rahbar
kubectl delete job index-report -n rahbar --ignore-not-found
kubectl apply -f k8s/base/index-report-job.yaml
kubectl wait --for=condition=complete job/index-report -n rahbar --timeout=5m
kubectl logs job/index-report -n rahbar
kubectl delete job indexer -n rahbar
kubectl apply -f k8s/base/indexer-job.yaml
kubectl wait --for=condition=complete job/indexer -n rahbar --timeout=30m
kubectl logs job/indexer -n rahbar
```

The second run must report `chunks_to_embed: 0` / `chunks_embedded: 0`. Job logs include the document verification report path. To inspect vector counts grouped by document ID, run `python -m pipeline.index_report` in an indexer container/pod with the same ConfigMap environment.

### Batch B verification and incremental ingest

Batch B is a separate root so the original-corpus run cannot consume or quarantine its planted files before the Part A evidence run. It has two exact duplicates, one near duplicate, a truncated document, missing metadata, a newer version, an injected instruction, and three normal documents.

```powershell
kubectl apply -f k8s/base/ingest-job.yaml
kubectl wait --for=condition=complete job/ingest-batch-b -n rahbar --timeout=30m
kubectl logs job/ingest-batch-b -n rahbar
```

The complete check-by-check report is persisted at `/data/corpus/batch_b/reports/verification-<run>.json`. The Job indexes only verified files. To restore a superseded document, run `python -m pipeline.restore_version --corpus /data/corpus/batch_b --document-id attendance-policy --version 2026-09`, then delete/recreate the ingest Job.

For an explicit deletion proof, the one-off `delete-document-demo-job.yaml` removes the small 2019-20 annual report, queues its tombstone, and archives the source. Capture the vector report before and after the indexer consumes that tombstone; `annual-report-2019-20` must be absent after deletion. Then re-seed the source from `corpus/raw/` and re-index to return the collection to its original state.

```bash
kubectl delete job index-report -n rahbar --ignore-not-found
kubectl apply -f k8s/base/index-report-job.yaml
kubectl wait --for=condition=complete job/index-report -n rahbar --timeout=5m
kubectl logs job/index-report -n rahbar

kubectl delete job delete-annual-report-demo -n rahbar --ignore-not-found
kubectl apply -f k8s/base/delete-document-demo-job.yaml
kubectl wait --for=condition=complete job/delete-annual-report-demo -n rahbar --timeout=3m
kubectl logs job/delete-annual-report-demo -n rahbar
kubectl delete job indexer -n rahbar --ignore-not-found
kubectl apply -f k8s/base/indexer-job.yaml
kubectl wait --for=condition=complete job/indexer -n rahbar --timeout=30m
kubectl logs job/indexer -n rahbar

kubectl delete job index-report -n rahbar --ignore-not-found
kubectl apply -f k8s/base/index-report-job.yaml
kubectl wait --for=condition=complete job/index-report -n rahbar --timeout=5m
kubectl logs job/index-report -n rahbar

bash scripts/seed-data.sh
kubectl delete job indexer -n rahbar --ignore-not-found
kubectl apply -f k8s/base/indexer-job.yaml
kubectl wait --for=condition=complete job/indexer -n rahbar --timeout=30m
kubectl logs job/indexer -n rahbar
```

Capture the before and after reports as `A2_delete_before_count.png` and `A2_delete_after_count.png`; capture the re-index restore as `A2_delete_restore.png`.

## 4. Parts B and C: offline suite and release gate

The baseline Job queries the live Service and writes a timestamped suite result to the PVC. After manually reviewing eight answers and saving `eval/human_labels.jsonl`, run `scripts/seed-data.ps1` again so the labels reach the PVC, then rerun the baseline Job. It evaluates at module, retrieval, and end-to-end levels twice, adds a typo-noise pass, and saves per-question answers and trace IDs.

```powershell
kubectl apply -f k8s/base/eval-baseline-job.yaml
kubectl wait --for=condition=complete job/ragops-baseline-eval -n rahbar --timeout=60m
kubectl logs job/ragops-baseline-eval -n rahbar
```

Index the same data into the candidate's independent collection, including Batch B, then run the candidate evaluator. This assignment's isolated C1 change is top-k 5 to 3; candidate and baseline relevance floors and embedding models must match. The threshold file is mounted from `ragops-gate-config`; changing it does not rebuild the image.

```powershell
kubectl apply -f k8s/base/indexer-candidate-job.yaml
kubectl wait --for=condition=complete job/indexer-candidate -n rahbar --timeout=30m
kubectl apply -f k8s/base/ingest-candidate-batch-job.yaml
kubectl wait --for=condition=complete job/ingest-candidate-batch-b -n rahbar --timeout=30m
kubectl logs job/ingest-candidate-batch-b -n rahbar
kubectl rollout status deployment/api-candidate -n rahbar
kubectl apply -f k8s/base/eval-job.yaml
kubectl wait --for=condition=complete job/ragops-eval -n rahbar --timeout=60m
kubectl logs job/ragops-eval -n rahbar
```

To avoid repeating the slow model evaluation just to demonstrate that a ConfigMap threshold controls the gate, run the gate-only Job against the already measured result files. First capture the original gate result from `ragops-eval`. Edit and apply `k8s/base/ragops-gate-config.yaml`, then run:

```powershell
kubectl apply -f k8s/base/ragops-gate-config.yaml
kubectl delete job release-gate-check -n rahbar --ignore-not-found
kubectl apply -f k8s/base/release-gate-check-job.yaml
kubectl wait --for=condition=failed job/release-gate-check -n rahbar --timeout=5m
kubectl logs job/release-gate-check -n rahbar
```

The saved candidate result was rejected by the original 0.02 recall-drop and 0.80 faithfulness thresholds. A gate-only sensitivity demonstration uses `ragops-gate-sensitivity-demo.yaml` (0.04 and 0.49), reruns only `release-gate-check`, and then immediately restores the original ConfigMap. This demonstrates threshold sensitivity only; it does not qualify or promote the real candidate.

```bash
kubectl apply -f k8s/base/ragops-gate-sensitivity-demo.yaml
kubectl delete job release-gate-check -n rahbar --ignore-not-found
kubectl apply -f k8s/base/release-gate-check-job.yaml
kubectl wait --for=condition=complete job/release-gate-check -n rahbar --timeout=5m
kubectl logs job/release-gate-check -n rahbar
kubectl apply -f k8s/base/ragops-gate-config.yaml
```

The prepared candidate changes top-k from 5 to 3, uses the separate `rahbar-candidate` collection, and keeps the baseline relevance floor. Record the actual metrics before calling it a rejection or a release. A candidate that fails the gate must not be rolled into the live Deployment. If you lower a threshold only to demonstrate the gate's pass path, clearly label it as a threshold-sensitivity demonstration and do not claim the candidate meets the original quality bar.

To capture an intentionally weaker candidate and a stronger candidate, change the candidate ConfigMap without rebuilding the image, restart only the candidate Deployment, and rerun the evaluation Job. The measured result is authoritative: if `TOP_K=1` happens to pass, tighten a justified gate threshold for the reject demonstration; if `TOP_K=8` does not pass, inspect its measurements and choose another candidate setting.

```powershell
kubectl patch configmap rahbar-candidate-config -n rahbar --type merge -p '{"data":{"TOP_K":"1"}}'
kubectl rollout restart deployment/api-candidate -n rahbar
kubectl rollout status deployment/api-candidate -n rahbar
kubectl delete job ragops-eval -n rahbar --ignore-not-found
kubectl apply -f k8s/base/eval-job.yaml
kubectl wait --for=condition=failed job/ragops-eval -n rahbar --timeout=60m
kubectl logs job/ragops-eval -n rahbar
```

Capture that result, then repeat with `TOP_K=8` and wait for `condition=complete`. Copy each result to the workspace before the next run overwrites `candidate-ragops.json`.

## 5. Part D: traces and operational metrics

Each valid API question writes a JSON trace to container stdout and `/data/traces/queries.jsonl` on the PVC. The trace contains the exact prompt (including retry prompt if the provider retried), retrieved passages and versions, filters, model/configuration, guardrail actions, citations, and per-stage timing.

```powershell
kubectl logs deployment/api -n rahbar --since=30m | Select-String '"trace_id"'
kubectl port-forward -n rahbar svc/api 8000:8000
```

In a second terminal, use a trace ID from the log and summarize the persisted time window:

```powershell
python traces/trace.py <trace-id> --log traces/queries.jsonl
python traces/summarize.py --log traces/queries.jsonl --hours 24
```

Retrieve the PVC artifacts to the workspace with `scripts/pull-ragops-data.ps1`. Capture the full trace line and reconstructed prompt for the appendix.

## 6. Parts E and F: coverage, release, and rollback

Coverage runs against the configured embedding model and produces JSON with uncovered queries grouped by topic. Run it before and after adding the six expansion questions.

```powershell
python eval/coverage.py --live eval/live_queries.jsonl --golden eval/golden.jsonl --out eval/results/coverage-before.json
python eval/coverage.py --live eval/live_queries.jsonl --golden eval/golden_after_coverage.jsonl --out eval/results/coverage-after.json
```

Only promote a candidate after it passes the original gate. The measured Qwen candidate in this run was rejected, so do not promote it. To demonstrate Kubernetes rollback mechanics without releasing that candidate, temporarily point the live API at a deliberately empty collection, immediately undo that configuration revision, and verify a fresh trace reports the restored collection and embedding model/version:

```bash
kubectl exec deployment/api -n rahbar -- python -c "import os; print('before:',os.getenv('CHROMA_COLLECTION'),os.getenv('EMBED_MODEL'),os.getenv('EMBED_MODEL_VERSION'))"
kubectl set env deployment/api -n rahbar CHROMA_COLLECTION=rahbar-rollback-demo-empty
kubectl rollout status deployment/api -n rahbar --timeout=5m
kubectl exec deployment/api -n rahbar -- python -c "import os; print('bad revision collection:',os.getenv('CHROMA_COLLECTION'))"
kubectl exec deployment/api -n rahbar -- python -c "import json,urllib.request; data=json.dumps({'question':'When is a student allowed to register for FYP-II?'}).encode(); req=urllib.request.Request('http://127.0.0.1:8000/api/ask',data=data,headers={'Content-Type':'application/json'},method='POST'); print(urllib.request.urlopen(req,timeout=120).read().decode())"
kubectl rollout history deployment/api -n rahbar
kubectl rollout undo deployment/api -n rahbar
kubectl rollout status deployment/api -n rahbar --timeout=5m
kubectl exec deployment/api -n rahbar -- python -c "import os; print('restored:',os.getenv('CHROMA_COLLECTION'),os.getenv('EMBED_MODEL'),os.getenv('EMBED_MODEL_VERSION'))"
kubectl exec deployment/api -n rahbar -- python -c "import json,urllib.request; data=json.dumps({'question':'When is a student allowed to register for FYP-II?'}).encode(); req=urllib.request.Request('http://127.0.0.1:8000/api/ask',data=data,headers={'Content-Type':'application/json'},method='POST'); print(urllib.request.urlopen(req,timeout=120).read().decode())"
kubectl logs deployment/api -n rahbar --since=5m | grep '"trace_id"'
```

Use the second request's trace ID to confirm the post-undo trace has the restored collection and embedding version. Capture the before/after rollout and trace as `F_live_rollback_and_restored_trace.png`. This is a controlled configuration rollback demo, not a release of the gate-rejected Qwen candidate. Resource usage is measured only on the running cluster:

```powershell
kubectl get all,pvc,configmap,cronjob,job -n rahbar
kubectl top pods -n rahbar
kubectl get hpa -n rahbar
kubectl get endpoints -n rahbar
```

Save the JSON results under `eval/results/` and the captured JSONL under `traces/`. Never create results or screenshots by editing measured fields by hand.
