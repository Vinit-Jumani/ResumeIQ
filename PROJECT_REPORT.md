# ResumeIQ — AI-Powered Resume Analyzer
## MCA Final-Year Capstone Project Documentation

**Application Name:** ResumeIQ  
**Tagline:** *Understand Your Resume. Improve Your Opportunities.*  

---

## 1. Project Overview

**ResumeIQ** is a Django-based web application developed to help students, freshers, and job seekers evaluate the quality of their resumes, extract structured profile details, compare their qualifications against target job descriptions, and generate cleaner, ATS-friendly PDF and DOCX resume drafts.

The system integrates deterministic document parsing (`PyMuPDF`, `python-docx`), optional OCR (`pytesseract`), an explainable 100-point Resume Health heuristic, semantic similarity matching (`SentenceTransformers: all-MiniLM-L6-v2`), and optional generative AI insights (`Google Gemini` via `google-genai`). Crucially, all core rule-based parsing, scoring, semantic matching, and document export features function independently even if external AI APIs are temporarily unavailable.

---

## 2. Problem Statement

Job applicants—particularly fresh graduates and MCA/engineering students—often struggle to understand why their resumes fail to stand out or align poorly with job postings. Common challenges include:
- Missing contact fields, clickable links, or poorly organized sections after exporting resumes from design tools.
- Overly generous or opaque "ATS score" calculators that award high scores simply for keyword repetition or section headings without measuring real evidence or impact.
- Difficulty comparing resume skills against complex job descriptions beyond simple exact-word searches.
- Unreliable or hallucination-prone generative AI tools that fabricate skills, job titles, or metrics not present in the candidate's actual background.

---

## 3. Project Objectives

1. Support reliable text, table, header/footer, and hyperlink extraction from `.pdf` and `.docx` resumes (with optional OCR fallback for scanned PDFs and graceful handling of invalid/corrupted files).
2. Implement a transparent, conservative 100-point **Resume Health** rubric that distinguishes missing information from weak content, avoids rewarding keyword stuffing or grade percentages as project impact, and credits academic projects and practical training fairly.
3. Keep **Resume Health** (resume quality) strictly separate from **Job Match** (alignment with a specific job description).
4. Combine canonical skill matching with cached semantic embeddings (`all-MiniLM-L6-v2`) to estimate Job Match and clearly list matched and missing skills.
5. Integrate Google Gemini reliably with bounded timeouts, transient retries, fallback models, and immediate graceful degradation to rule-based feedback when offline or throttled.
6. Provide a conservative **Resume Improver** that preserves original contact details, URLs, education, projects, and verified skills, with preview and formatted PDF/DOCX export.
7. Maintain anonymous browser-session history in SQLite without requiring user registration, while preserving backward compatibility with earlier `legacy-v1` records.

---

## 4. Existing System vs. Proposed System

| Aspect | Existing Manual / Basic Tools | Proposed System (ResumeIQ) |
|---|---|---|
| **Scoring Transparency** | Opaque single percentage or inflated scores from heading checks | 100-point 10-category rubric with explicit deduction reasons and tailored recommendations |
| **Health vs. Role Match** | Often mixed into one confusing score | Separate Resume Health (quality) and Job Match (role alignment) modules |
| **Job Matching** | Exact string match only | Canonical skill + alias matching (65%) combined with Sentence Transformer semantic similarity (35%) |
| **AI Reliability** | Fails or blocks entire page when API errors/timeouts occur | Bounded timeouts, controlled retries, fallback models, and non-blocking rule-based fallback |
| **Fact Preservation** | LLMs frequently invent skills or omit hyperlinks | Source-of-truth merging restores original contacts, URLs, projects, and blocks unverified skills |
| **Export Quality** | Plain text or broken links | Styled ReportLab PDF and `python-docx` DOCX with clickable email, profile, and repo links |

---

## 5. Functional Requirements

1. **FR1 — Resume Upload & Validation**: Accept `.pdf` and `.docx` files up to 10 MB; reject empty, oversized, unsupported, password-protected, or corrupted files with clear user messages.
2. **FR2 — Document & Hyperlink Extraction**: Extract selectable text (including heuristic two-column ordering), Word tables, headers/footers, PDF link annotations, and DOCX hyperlink relationships; invoke Tesseract OCR if scanned pages are detected and OCR is available.
3. **FR3 — Profile Parsing**: Extract candidate name, email, phone, location, LinkedIn/GitHub/portfolio links, technical skills (with alias normalization), summary, education, experience/training, projects, certifications, and languages.
4. **FR4 — Resume Health Evaluation**: Compute a 0–100 score across 10 weighted categories with per-category explanations, checklist signals, and specific improvement actions.
5. **FR5 — Job Description Matching**: Accept pasted or saved job descriptions, compute keyword coverage and semantic similarity, and output matched skills, missing skills, and alignment tips.
6. **FR6 — AI Feedback & Improver**: Request concise review insights and structured JSON rewrites from Gemini while guarding against hallucinations and falling back smoothly on failure.
7. **FR7 — Preview & Export**: Preview the structured draft and download formatted PDF and DOCX documents containing clickable links.
8. **FR8 — History & Workspace Management**: Persist reports per browser session in SQLite, reopen historical reports (`v2` and `legacy-v1`), manage saved job descriptions, and clear session data on request.

---

## 6. Non-Functional Requirements

- **Performance**: Lazy-loaded and `@lru_cache` singleton Sentence Transformer model avoids repeated PyTorch/weight initialization per request; Gemini prompts and output tokens are bounded.
- **Reliability & Fault Tolerance**: Rule-based parsing, scoring, semantic matching (keyword-only fallback), and PDF/DOCX exports continue working when external APIs or optional OCR fail.
- **Security & Privacy**: Secrets loaded from `.env` (never hardcoded); uploaded files processed in memory without persisting raw files to disk; HTML outputs escaped (`_format_ai_html`); raw tracebacks never exposed to end users.
- **Usability & Responsiveness**: Clean enterprise SaaS UI with mobile sidebar drawer, clear loading states, and accessible contrast/typography.
- **Maintainability**: Modular separation across parsing (`document_parser.py`), analytics (`analysis.py`), AI (`ai_analysis.py`), export (`resume_generator.py`), web views (`pages.py`), and REST API (`views.py`).

---

## 7. Technology Stack

| Layer | Technologies |
|---|---|
| **Backend Framework** | Python 3.12, Django 6.1, Django REST Framework 3.18 |
| **Frontend UI** | Django Templates (HTML5), Custom CSS3 (responsive grid/flex), Vanilla JavaScript |
| **Database** | SQLite (`db.sqlite3`) via Django ORM |
| **Document Processing** | PyMuPDF (`pymupdf`), `python-docx`, `pytesseract`, Pillow |
| **NLP / ML** | `sentence-transformers` (`all-MiniLM-L6-v2`), `scikit-learn`, NumPy |
| **Generative AI** | Google Gen AI SDK (`google-genai`), configurable `gemini-3.5-flash-lite` |
| **Document Generation** | ReportLab (PDF), `python-docx` (DOCX) |
| **Static Assets & Config** | WhiteNoise, `python-dotenv` |

---

## 8. System Architecture

```mermaid
flowchart TB
    User["User Browser (HTML/CSS/JS)"] --> Django["Django URL Router & Views (pages.py / views.py)"]
    Django --> Parser["Document Parser (document_parser.py)\nPyMuPDF · python-docx · Optional OCR"]
    Parser --> Analyzer["Analysis Engine (analysis.py)\nProfile Extractor · 100-pt Health Heuristic · Skill Matcher"]
    Analyzer --> Embeddings["Semantic Engine\nSentenceTransformer (all-MiniLM-L6-v2, Cached)"]
    Analyzer --> Gemini["AI Service (ai_analysis.py)\nGoogle Gen AI SDK + Retry/Fallback"]
    Django --> DB[("SQLite Database\nResumeAnalysis + Sessions")]
    Django --> Improver["Resume Improver & Exporter (resume_generator.py)\nSource-Preserving Merge · ReportLab PDF · python-docx"]
    Improver --> User
```

---

## 9. Database Design & ER Diagram

The primary persistent entity is `ResumeAnalysis` (`myapp_resumeanalysis`), linked logically to Django's built-in session table (`django_session`) via `browser_session_key`.

```mermaid
erDiagram
    DJANGO_SESSION ||--o{ RESUME_ANALYSIS : "scopes via browser_session_key"
    RESUME_ANALYSIS {
        bigint id PK
        datetime created_at
        varchar browser_session_key "Indexed anonymous session key"
        varchar analysis_version "v2 or legacy-v1"
        varchar analysis_mode "health_check or job_match"
        varchar resume_filename
        varchar candidate_name
        smallint ats_score "0 to 100 Resume Health score"
        json score_breakdown "10-category scores, reasons, recommendations"
        json report_data "Extracted profile, checklist, insights, AI text"
        float keyword_score
        float semantic_score
        float overall_match_score
        json matching_skills
        json missing_skills
    }
```

**Data Protection Design:** Uploaded resume binaries and full raw text are **not** stored in the database; only structured report summaries and scores are persisted. Existing `legacy-v1` records remain readable via fallback rendering in `history_detail`.

---

## 10. Module Descriptions

1. **`myapp/document_parser.py`**: Validates file size/extension, extracts PDF text blocks using a heuristic two-column sorter, extracts PDF link annotations, reads DOCX paragraphs/tables/headers/footers/relationships, handles corrupted or password-protected files safely, and runs optional Tesseract OCR on image-only pages.
2. **`myapp/analysis.py`**: Extracts personal details, URLs, section blocks, and canonical skills (with alias mapping and false-positive filtering for `Go` and `C`). Calculates the 10-category 100-point Resume Health breakdown with deduction reasons and tailored recommendations, plus Job Match keyword coverage, lazily cached `all-MiniLM-L6-v2` cosine similarity, hybrid weighting, and alignment tips.
3. **`myapp/ai_analysis.py`**: Manages per-request `google.genai.Client` lifecycle, reads `GEMINI_MODEL` and `GEMINI_TIMEOUT_MS` from `.env`, retries transient 503/504/network errors cleanly, skips permanent 401/403/404 retries, validates JSON responses, and maps errors to safe user messages via `friendly_ai_error`.
4. **`myapp/resume_generator.py`**: Builds styled, ATS-readable PDFs (ReportLab) and DOCX files (`python-docx`) with centered contact headers, clickable `mailto:`/`https://` links, bulleted experience/projects, and page numbers.
5. **`myapp/pages.py` & `myapp/views.py`**: Serve the web UI and DRF REST API, manage session-scoped history and saved job descriptions, format AI markdown safely into HTML, enforce source-preserving merging in `_merge_original_resume_facts`, and handle PDF/DOCX file downloads.

---

## 11. Workflow Diagram

```mermaid
flowchart LR
    A["1. Upload PDF/DOCX"] --> B["2. Validate & Extract Text/Links"]
    B --> C{"Valid Readable Text?"}
    C -- No --> D["Show Clear User Error Message"]
    C -- Yes --> E["3. Parse Profile & Compute 100-pt Health"]
    E --> F{"Job Match Mode?"}
    F -- Yes --> G["4. Skill Match + Cached Semantic Similarity"]
    F -- No --> H["Skip Job Match"]
    G --> I["5. Optional Gemini Review (with Fallback)"]
    H --> I
    I --> J["6. Save Report to Session History & Render Results"]
    J --> K["7. Resume Improver Preview & PDF/DOCX Export"]
```

---

## 12. Implementation Details

- **Why Scoring Was Recalibrated**: Earlier versions awarded high scores (~95/100) to ordinary resumes by matching percentage marks (e.g., `85%` in 12th grade) as quantified achievements and giving full credit for section headings. The updated rubric scopes date/verb/impact checks to Experience/Projects/Achievements, separates training from full-time employment fairly for MCA freshers, and deducts points transparently when measurable project/work outcomes or details are missing.
- **Why Gemini Was Stabilized**: Tests against the configured key showed `gemini-2.5-flash` returning `404 NOT_FOUND` (deprecated for the key) and `gemini-3.8-flash` experiencing `504 DEADLINE_EXCEEDED` / `503 UNAVAILABLE`. Setting `gemini-3.5-flash-lite` as the default (responding in ~1–2 seconds), adding controlled transient retries, always closing `genai.Client` per request, and guaranteeing rule-based fallback resolved the outages.
- **Why Local Model Caching Matters**: Using `local_files_only=True` before falling back to HuggingFace download prevents repeated ~20-second network validation checks when `all-MiniLM-L6-v2` is already cached locally.

---

## 13. Testing Documentation

Testing is automated in `myapp/tests.py` using Django's `TestCase` and DRF's `APIClient` (`24` unit and integration tests), supplemented by live verification checks:
- **Document Parsing Tests**: Selectable PDF extraction, PDF hyperlink annotations, DOCX paragraph/table extraction, empty/unsupported/oversized/corrupted PDF & DOCX error handling, and scanned PDF handling when OCR is disabled.
- **Profile & Scoring Tests**: Unlabelled summary preamble isolation (ensuring Skills sections are not absorbed), `Go`/`C` false-positive avoidance, canonical skill aliases (`Postgres`, `NodeJS`), bounded 0–100 scoring, ordinary fresher vs. strong resume differentiation, and Job Match calculations.
- **AI & Improver Tests**: JSON extraction from fenced output, safe error mapping (`404`, `503`), prevention of fabricated skills in `_merge_original_resume_facts`, end-to-end `/analyzer/` survival during mocked AI/semantic failures, and `/improve/` local fallback.
- **Export & API Tests**: Valid PDF and DOCX generation verifying visible contact info and >=4 clickable hyperlinks, plus `/api/health/`, `/api/analyze/`, `/api/history/`, and web route status checks.

---

## 14. Limitations

1. **Heuristic Scoring Disclaimer**: Resume Health is an educational project rubric, not an official score from commercial ATS platforms (Workday, Greenhouse, Taleo, etc.).
2. **Dictionary Scope**: Keyword skill matching is bounded by `SKILLS_DB` and `SKILL_ALIASES`; niche domain tools outside the dictionary rely on semantic similarity and AI review.
3. **Complex PDF Layouts**: Heavily designed multi-column resumes with text boxes, graphics, or icons may still extract lines out of reading order.
4. **Optional OCR Environment Dependency**: Scanned image-only PDFs require Tesseract OCR installed on the host OS; when absent, ResumeIQ cleanly notifies the user instead of crashing.
5. **External AI Dependency**: Gemini insights require internet access, a valid `GEMINI_API_KEY`, and available API quota; otherwise ResumeIQ falls back to rule-based analysis and local drafts.

---

## 15. Future Enhancements

- User authentication and cloud database persistence (PostgreSQL) for cross-device history.
- Editable in-browser form fields in the Resume Improver before PDF/DOCX export.
- Expanded industry-specific skill taxonomies (Cybersecurity, Cloud Architecture, SAP, QA).
- Multiple customizable PDF/DOCX visual templates.
- Batch resume ranking for recruiters comparing multiple candidates against one job description.

---

## 16. Demonstration Workflow (For Viva / Presentation)

1. **Open Overview (`/`)**: Present ResumeIQ's purpose, tagline, and clear separation between Resume Health, Job Match, and AI feedback.
2. **Upload & Health Check (`/analyzer/`)**: Upload a sample PDF/DOCX in Resume Health Check mode; demonstrate the 10-category breakdown, deduction reasons, and tailored recommendations.
3. **Job Match (`/analyzer/?mode=job_match`)**: Upload a resume alongside a Software Engineer / Python Developer job description (or load from `/job-descriptions/`); show matched skills, missing skills, keyword vs. semantic scores, and Gemini Career Insights.
4. **Resume Parser (`/parser/`)**: Show extracted contact info, clickable hyperlinks, skills, and sections.
5. **Resume Improver & Export (`/improve/`)**: Generate an improved draft, point out that original contact details/URLs/projects are preserved without hallucinated skills, and download both **PDF** and **DOCX** to inspect formatting and clickable links.
6. **Analysis History (`/history-page/`)**: Reopen a previously saved report and show Privacy & Settings (`/settings/`).
