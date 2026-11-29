$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
kubectl apply -f (Join-Path $repoRoot 'k8s\seed-data-pod.yaml')
kubectl wait --for=condition=Ready pod/rahbar-data-seed -n rahbar --timeout=120s
$outDir = Join-Path $repoRoot 'eval'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
kubectl cp 'rahbar/rahbar-data-seed:/data/eval/results' $outDir
New-Item -ItemType Directory -Force -Path (Join-Path $outDir 'results\verification-reports') | Out-Null
kubectl cp 'rahbar/rahbar-data-seed:/data/corpus/batch_b/reports' (Join-Path $outDir 'results\verification-reports')
kubectl cp 'rahbar/rahbar-data-seed:/data/traces/queries.jsonl' (Join-Path $repoRoot 'traces\queries.jsonl')
kubectl delete -f (Join-Path $repoRoot 'k8s\seed-data-pod.yaml')
