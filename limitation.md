# ResumeIQ — Evolution & Known Limitations

## Resolved V1 Limitations

- **Name Extraction (V1)**: Previously failed if a resume started with a job title or missed ignore keywords. Resolved via multi-line scoring in `extract_name()` with role-word filtering.
- **Skills Extraction (V1)**: Previously matched `Git` inside `GitHub`, and matched English words like `go` or `Grade C`. Resolved via boundary-aware regexes, context filtering for `C` and `Go`, and `SKILL_ALIASES` normalization.
- **Education Extraction (V1)**: Previously missed full degree names. Resolved via `SECTION_ALIASES` and expanded `DEGREE_PATTERNS` (including MCA, BCA, B.Tech, M.Tech, B.Sc, M.Sc, Diploma, HSC, SSC).
- **Experience Extraction (V1)**: Previously supported only "Experience". Resolved to recognize Internships, Technical Training, Industrial Training, and distinguish pre-career training from formal employment.
- **Over-Generous Scoring (V1/V2)**: Previously awarded ~95/100 to ordinary resumes by counting school percentage marks (`85%`) as quantified achievements and awarding full credit for headings. Resolved with a calibrated 10-category 100-point rubric with deduction reasons.
- **Unreliable AI Integration**: Previously failed with `404 NOT_FOUND` (`gemini-2.5-flash`), `504 DEADLINE_EXCEEDED` (`gemini-3.8-flash`), or client-closed errors. Resolved using `gemini-3.5-flash-lite` default, per-request client lifecycle cleanup, bounded timeouts, controlled transient retries, and automatic rule-based fallback.

## Remaining Limitations to Disclose

- **Heuristic Scoring**: Resume Health is a transparent academic rubric, not an official score from commercial ATS vendors (Workday, Greenhouse, Taleo, etc.).
- **Multi-Column PDF Layouts**: Column reading order is heuristic; heavily graphical resumes with floating text boxes or icons may still extract out of order and should be reviewed in Resume Parser.
- **Tesseract OCR Dependency**: Scanned image-only PDFs require Tesseract OCR installed on the Windows host. Without it, digital PDFs and DOCX files still work normally, and scanned PDFs display a clear error prompt.
- **Skills Dictionary Scope**: Keyword matching covers `SKILLS_DB` and `SKILL_ALIASES`; niche tools outside this list rely on semantic similarity (`all-MiniLM-L6-v2`) and optional Gemini review.
- **External AI Availability**: Gemini features require internet access, a valid `GEMINI_API_KEY`, and quota. Rule-based parsing, scoring, semantic matching, and local source-preserving exports remain available offline.
- **Manual Verification**: Users should always verify extracted dates, contact links, and generated PDF/DOCX drafts before sending job applications.
