#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
raw_dir="$repo_root/corpus/raw"
batch_dir="$repo_root/corpus/batch_b"
seed_manifest="$repo_root/k8s/seed-data-pod.yaml"
namespace="rahbar"
pod="rahbar-data-seed"

if [[ ! -f "$raw_dir/_index.json" ]]; then
  echo "Fetched corpus missing; run: python corpus/fetch.py" >&2
  exit 1
fi

kubectl apply -f "$seed_manifest"
kubectl wait --for=condition=Ready "pod/$pod" -n "$namespace" --timeout=120s
cleanup() { kubectl delete -f "$seed_manifest" --ignore-not-found >/dev/null 2>&1 || true; }
trap cleanup EXIT
kubectl exec -n "$namespace" "$pod" -- mkdir -p /data/corpus/batch_b /data/eval/results /data/traces

while IFS= read -r -d '' file; do
  kubectl cp "$file" "$namespace/$pod:/data/corpus/$(basename "$file")"
done < <(find "$raw_dir" -maxdepth 1 -type f -print0)

while IFS= read -r -d '' file; do
  kubectl cp "$file" "$namespace/$pod:/data/corpus/batch_b/$(basename "$file")"
done < <(find "$batch_dir" -maxdepth 1 -type f -print0)

if [[ -f "$repo_root/eval/human_labels.jsonl" ]]; then
  kubectl cp "$repo_root/eval/human_labels.jsonl" "$namespace/$pod:/data/eval/human_labels.jsonl"
fi

kubectl exec -n "$namespace" "$pod" -- ls -la /data/corpus
echo "Corpus, Batch B, and optional human labels copied to the persistent volume."
