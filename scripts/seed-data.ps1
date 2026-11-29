$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$raw = Join-Path $repoRoot 'corpus\raw'
$batch = Join-Path $repoRoot 'corpus\batch_b'

if (-not (Test-Path (Join-Path $raw '_index.json'))) {
    throw "Fetched corpus missing. First run: python corpus/fetch.py"
}
kubectl apply -f (Join-Path $repoRoot 'k8s\seed-data-pod.yaml')
kubectl wait --for=condition=Ready pod/rahbar-data-seed -n rahbar --timeout=120s
kubectl exec -n rahbar rahbar-data-seed -- mkdir -p /data/corpus/batch_b /data/eval/results /data/traces

Get-ChildItem -LiteralPath $raw -File | ForEach-Object {
    kubectl cp $_.FullName "rahbar/rahbar-data-seed:/data/corpus/$($_.Name)"
    if ($LASTEXITCODE -ne 0) { throw "Failed to copy $($_.Name) to the data PVC" }
}
Get-ChildItem -LiteralPath $batch -File | ForEach-Object {
    kubectl cp $_.FullName "rahbar/rahbar-data-seed:/data/corpus/batch_b/$($_.Name)"
    if ($LASTEXITCODE -ne 0) { throw "Failed to copy $($_.Name) to Batch B on the data PVC" }
}
if (Test-Path (Join-Path $repoRoot 'eval\human_labels.jsonl')) {
    kubectl cp (Join-Path $repoRoot 'eval\human_labels.jsonl') 'rahbar/rahbar-data-seed:/data/eval/human_labels.jsonl'
    if ($LASTEXITCODE -ne 0) { throw 'Failed to copy reviewed human faithfulness labels' }
}
kubectl exec -n rahbar rahbar-data-seed -- ls -la /data/corpus
kubectl delete -f (Join-Path $repoRoot 'k8s\seed-data-pod.yaml')
