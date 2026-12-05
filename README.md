# ResumeIQ — AI-Powered Resume Analyzer

**Tagline:** *Understand Your Resume. Improve Your Opportunities.*

ResumeIQ is an MCA final-year capstone Django web application that parses PDF and DOCX resumes, evaluates resume completeness and quality with a transparent 100-point Resume Health rubric, compares candidate profiles against target job descriptions using keyword coverage and semantic embeddings, provides optional Google Gemini AI feedback, and exports source-preserving improved resumes as PDF and DOCX.

---

## Key Features

- **Modern Enterprise SaaS Workspace**: Responsive sidebar navigation, clear visual hierarchy, loading indicators, and accessible typography across all modules.
- **Document Parsing & OCR Fallback**: Extracts selectable text, two-column reading order (heuristic), Word tables, headers/footers, PDF annotation hyperlinks, and DOCX hyperlink relationships. Supports optional Tesseract OCR for scanned PDFs and handles corrupted, empty, oversized, or password-protected files safely.
- **Explainable 100-Point Resume Health Score**: Evaluates 10 weighted categories (contact info, professional summary, technical skills, experience/training evidence, project quality, education/credentials, measurable impact, profile links, section structure, and readability/length balance) with per-category deduction explanations and tailored recommendations. *This is an internal academic heuristic, not an official score from any commercial ATS vendor.*
- **Job Description Match Analysis**: Combines canonical skill keyword coverage (65%, with alias normalization and false-positive guards for terms like `Go` and `C`) with Sentence Transformer semantic similarity (35%, using lazily cached `all-MiniLM-L6-v2`) and provides a graceful keyword-only fallback if embeddings are unavailable.
- **Resilient Gemini AI Integration**: Uses the `google-genai` SDK (`gemini-3.5-flash-lite` default, configurable via `.env`) with bounded timeouts, per-request client lifecycle cleanup, controlled transient retries, and automatic fallback to rule-based results when Gemini is unavailable.
- **Source-Preserving Resume Improver & Export**: Polishes wording while preserving original contact details, URLs, education, projects, and verified skills (with a local source-preserving fallback if Gemini is offline). Exports clean, ATS-readable **PDF** (ReportLab) and **DOCX** (python-docx) files with clickable email, profile, and repository hyperlinks.
- **Session-Scoped History & Role Library**: Stores completed reports in SQLite scoped by anonymous Django browser session (retaining backward compatibility with `legacy-v1` records), plus a reusable Job Description library and privacy reset controls.
- **REST API Endpoints**: Includes `/api/health/`, `/api/analyze/`, `/api/improve-resume/`, and `/api/history/`.

---

## Technology Stack

- **Backend**: Python 3.12, Django 6.1, Django REST Framework 3.18
- **Frontend**: Django HTML Templates, Custom Responsive CSS, Vanilla JavaScript
- **Database**: SQLite (`db.sqlite3`)
- **Document Parsing & OCR**: PyMuPDF (`pymupdf`), `python-docx`, `pytesseract`, Pillow, Tesseract OCR (optional system dependency)
- **NLP & Semantic Embeddings**: `sentence-transformers` (`all-MiniLM-L6-v2`), `scikit-learn`, NumPy
- **Generative AI**: Google Gen AI SDK (`google-genai`)
- **Document Export**: ReportLab (PDF), `python-docx` (DOCX)
- **Static Files**: WhiteNoise

---

## Windows Setup & Execution Instructions (PowerShell)

1. Open the project folder in VS Code or PowerShell:
   ```powershell
   cd C:\Users\LENOVO\Downloads\AI_Resume_Analyzer_College_Submission
   ```
2. Activate the existing Python virtual environment (or create one if missing):
   ```powershell
   .\venv\Scripts\Activate.ps1
   ```
3. Install dependencies (if setting up fresh):
   ```powershell
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```
4. Verify `.env` configuration (copy from `.env.example` if needed) and set your Google AI Studio key:
   ```dotenv
   GEMINI_API_KEY=your_google_ai_studio_key_here
   GEMINI_MODEL=gemini-3.5-flash-lite
   GEMINI_TIMEOUT_MS=20000
   DJANGO_SECRET_KEY=replace_with_a_long_random_secret
   DJANGO_DEBUG=True
   DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost
   ```
5. Run database migrations, collect static files, and verify system checks:
   ```powershell
   python manage.py migrate
   python manage.py collectstatic --noinput
   python manage.py check
   ```
6. Run the automated test suite:
   ```powershell
   python manage.py test myapp -v 2
   ```
7. Start the development server:
   ```powershell
   python manage.py runserver
   ```
8. Open **http://127.0.0.1:8000/** in your browser.

---

## Application Routes

| Route | Module | Description |
|---|---|---|
| `/` | Overview | Product introduction, feature summary, session metrics, recent analyses, trends |
| `/analyzer/` | Resume Analyzer | Upload PDF/DOCX and run Health Check or Job Match analysis |
| `/job-report/` | Job Match | Detailed skill comparison, keyword/semantic breakdown, and match tips |
| `/health-report/` | Resume Health | 100-point category breakdown, deduction reasons, and recommendations |
| `/improve/` | Resume Improver | Conservative AI/local draft preview and PDF/DOCX export |
| `/parser/` | Resume Parser | Structured view of detected contact info, links, skills, and sections |
| `/history-page/` | Analysis History | Session-scoped report history table |
| `/history/<id>/` | Report Detail | Reopen any saved `v2` or `legacy-v1` analysis report |
| `/job-descriptions/` | Job Library | Save, reuse, and remove target job descriptions |
| `/how-it-works/` | About ResumeIQ | Methodology, workflow steps, and transparent limitations |
| `/settings/` | Privacy & Settings | Inspect session counts and safely clear history or saved jobs |

### REST API Endpoints

- `GET /api/health/` — API status check
- `POST /api/analyze/` — JSON payload (`resume_text`, `analysis_mode`, optional `job_description`, `resume_filename`)
- `POST /api/improve-resume/` — Returns Gemini-improved structured resume JSON
- `GET /api/history/` — Returns analysis records for the current session

---

## Scanned PDF OCR Setup (Optional)

OCR requires both `pytesseract` (in `requirements.txt`) and Tesseract OCR installed on Windows:
1. Install Tesseract OCR to `C:\Program Files\Tesseract-OCR\tesseract.exe` (detected automatically) or set `TESSERACT_CMD` in `.env`.
2. When Tesseract is not installed, selectable-text PDFs and DOCX files work normally, and scanned image-only PDFs display a clear message requesting selectable text or Tesseract OCR.

---

## Project Documentation

See [PROJECT_REPORT.md](PROJECT_REPORT.md) and [PROJECT_REPORT.docx](PROJECT_REPORT.docx) for full MCA capstone documentation covering system architecture, ER diagram, module descriptions, workflow diagrams, testing results, limitations, and demonstration workflow.
"# ResumeIQ" 
