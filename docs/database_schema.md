# Database Schema Documentation (SQLite3)

All connections enforce `PRAGMA foreign_keys = ON;`. All queries use parameterized placeholders (`?`) to prevent SQL injection.

## Entity-Relationship Diagram

```mermaid
erDiagram
    skill_categories ||--o{ subjects : categorizes
    skill_categories ||--o{ research_interests : categorizes
    skill_categories ||--o{ fdps : primary_category
    skill_categories ||--o{ fdp_skill_categories : mapped_to
    faculty ||--o{ faculty_subjects : teaches
    subjects ||--o{ faculty_subjects : taught_by
    faculty ||--o{ faculty_research_interests : pursues
    research_interests ||--o{ faculty_research_interests : pursued_by
    faculty ||--o{ attendance : attends
    fdps ||--o{ attendance : attended_in
    fdps ||--o{ fdp_skill_categories : tagged_with
```

## Tables

1. **`skill_categories`**: Master taxonomy (`id`, `slug` UNIQUE, `name` UNIQUE, `parent_domain`, `description`, `keywords`, `created_at`).
2. **`faculty`**: Faculty profiles (`id`, `faculty_code` UNIQUE, `name`, `email` UNIQUE, `department`, `designation`, `is_synthetic`, `created_at`, `updated_at`).
3. **`subjects`**: Course catalog (`id`, `code` UNIQUE, `name` UNIQUE COLLATE NOCASE, `department`, `category_id` FK -> `skill_categories.id`, `created_at`).
4. **`faculty_subjects`**: Many-to-many link between `faculty` and `subjects` with `UNIQUE(faculty_id, subject_id)` and `ON DELETE CASCADE`.
5. **`research_interests`**: Research topic catalog (`id`, `name` UNIQUE COLLATE NOCASE, `category_id` FK -> `skill_categories.id`, `created_at`).
6. **`faculty_research_interests`**: Many-to-many link between `faculty` and `research_interests` with `UNIQUE(faculty_id, research_interest_id)` and `ON DELETE CASCADE`.
7. **`fdps`**: FDP program catalogue (`id`, `fdp_code` UNIQUE, `title`, `description`, `primary_category_id` FK -> `skill_categories.id`, `organizer`, `start_date`, `end_date`, `duration_hours > 0`, `mode`, `topics`, `is_synthetic`, `created_at`, `updated_at`).
8. **`fdp_skill_categories`**: Weighted mapping (`relevance_weight` in `(0, 1]`) between `fdps` and `skill_categories`, `UNIQUE(fdp_id, category_id)`.
9. **`attendance`**: Recorded training history (`id`, `faculty_id` FK, `fdp_id` FK, `attended_date`, `completion_status`, `certificate_ref`, `notes`, `created_at`) with `UNIQUE(faculty_id, fdp_id)` preventing duplicate attendance entries.
