# Faculty–FDP Relevance Annotation Guide (MLOps Stage 2)

## Why Manual Annotation Is Required
At Stage 2 kickoff, `data/skill_gap_fdp.db` contains **0 real faculty**, **0 real FDPs**, and **0 real attendance logs** (only the 10 predefined `skill_categories`, 18 `subjects`, and 19 `research_interests` are populated).

Per Stage 2 data-integrity rules:
- Missing FDP attendance (`attendance` absent) **must NEVER be treated as a negative label (`0`)**. Unattended FDPs are often the highest-value *recommendations* rather than irrelevant items.
- Synthetic demo profiles (`seed.py`) must **not** be misrepresented as real institutional ground truth.

## Target File Location
Copy `faculty_fdp_annotations_template.csv` to `faculty_fdp_annotations.csv` in this folder and add verified domain-expert judgments.

## Column Schema
| Column | Allowed Values / Format | Notes |
| :--- | :--- | :--- |
| `pair_id` | Unique string (e.g. `ANN-0001`) | Unique identifier for each judged pair. |
| `query_group_id` | Stable group ID (e.g. `fac-014`) | Used for leak-free group splitting (`train` vs `val` never share a `query_group_id`). |
| `faculty_id` | Anonymized faculty reference (NO email/phone/name PII) | Keep free of personal names or contact details. |
| `faculty_query_text` | Department, subjects, research areas, qualifications, skills | Matches runtime `_build_retrieval_query()` format. |
| `fdp_id` | Catalogue `fdp_code` or integer `fdp_id` | Target FDP identifier. |
| `fdp_document_text` | Title, categories, topics, description, organizer, mode | Matches runtime `build_fdp_document()` format. |
| `relevance_label` | `2` (Strong / Primary match), `1` (Secondary / Adjacent useful), `0` (Confirmed irrelevant) | Integer `{0, 1, 2}`. Only explicit expert-verified irrelevance gets `0`. |
| `label_source` | `human_expert_review`, `confirmed_faculty_feedback`, `curriculum_committee` | Rejects `"missing_attendance"` automatically. |
| `reviewer_initials` | Reviewer initials (e.g. `AK`) | Accountability for audit. |
| `reviewed_at` | `YYYY-MM-DD` | Review date. |
| `notes` | Short justification | E.g., `"Wrong domain: embedded firmware vs NLP faculty"`. |

## Minimum Coverage Target Before Production Fine-Tuning
- **At least 30 distinct faculty profiles** (`query_group_id` groups) so `train` (`~75%`) and `val` (`~25%`) cover unseen queries without leakage.
- **At least 25 real FDP documents** across all **10 `skill_categories`**.
- **At least 150–300 verified pairs**, balanced across `2` (direct), `1` (adjacent), and `0` (explicitly confirmed irrelevant / hard negative).
