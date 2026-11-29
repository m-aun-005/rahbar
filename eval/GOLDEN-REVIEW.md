# Golden-set authorship and review

`golden.jsonl` has 25 questions and `golden_expansion.jsonl` has six questions for the coverage follow-up. Each current item is marked `origin: synthetic` and `human_reviewed: false`; no provenance is claimed on behalf of the group. Before submission:

1. Replace at least eight questions with questions written by the group and mark those rows `origin: human`.
2. Review at least eight synthetic questions against the referenced document and set `human_reviewed: true` only after checking the ground-truth document and page.
3. Confirm every answerable item has an exact source and page. Existing Assignment 02 items whose page was not preserved have `page: null` and need page coordinates checked against the fetched source PDFs.
4. Keep at least 15 answerable, five must-abstain, and five hard questions after edits.
5. After the real API run, copy the template to `human_labels.jsonl`, inspect at least eight answers with `traces/trace.py`, and set `faithful` to `true` or `false` with reviewer and notes. Do not score an answer by citation presence alone.

The release gate rejects candidates until at least eight reviewed faithfulness labels are present.
