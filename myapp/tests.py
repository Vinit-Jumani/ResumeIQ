import io
import json
import os
import tempfile
from unittest.mock import MagicMock, patch

import pymupdf as fitz
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from docx import Document
from google.genai.errors import ClientError, ServerError
from rest_framework.test import APIClient

from .ai_analysis import _extract_json_object, friendly_ai_error
from .analysis import (
    calculate_ats_breakdown,
    calculate_ats_score,
    calculate_hybrid_score,
    calculate_match_score,
    compare_skills,
    extract_jd_skills,
    extract_resume_profile,
    extract_skills,
    generate_job_match_insights,
)
from .document_parser import MAX_FILE_BYTES, extract_uploaded_resume
from .models import ResumeAnalysis
from .pages import _merge_original_resume_facts
from .resume_generator import generate_resume_docx, generate_resume_pdf


def _make_pdf_bytes(text_lines):
    doc = fitz.open()
    page = doc.new_page()
    y = 70
    for line in text_lines:
        page.insert_text((60, y), line)
        y += 18
    raw = doc.tobytes()
    doc.close()
    return raw


class ResumeParsingTests(TestCase):
    def test_extracts_profile_from_unlabelled_summary_and_variant_headings(self):
        text = """Asha Patel
asha@example.com | +91 9876543210 | Ahmedabad, Gujarat
Profile summary
Python developer building web applications with Django and PostgreSQL.
Technical Training – Python & Django
ABC Institute
Jan 2024 - Jun 2024
Educational Background
Bachelor of Computer Applications
Projects
Inventory web app using Python and Django
Technical Skills
Python, Django, HTML, CSS, Git, Postgres, NodeJS
"""
        profile = extract_resume_profile(text)
        self.assertEqual(profile["name"], "Asha Patel")
        self.assertEqual(profile["email"], "asha@example.com")
        self.assertTrue(profile["phone"])
        self.assertTrue(profile["summary"])
        self.assertTrue(profile["experience"])
        self.assertTrue(profile["education"])
        self.assertIn("Django", profile["skills"])
        self.assertIn("PostgreSQL", profile["skills"])
        self.assertIn("Node.js", profile["skills"])

    def test_preamble_does_not_absorb_skills_section(self):
        text = """Rahul Mehta
rahul@example.com
Technical Skills
Python, Django, MySQL, Docker
Education
MCA
"""
        profile = extract_resume_profile(text)
        self.assertEqual(profile["summary"], [])
        self.assertIn("Python", profile["skills"])
        self.assertIn("MCA", profile["education"])

    def test_professional_training_and_soft_skills_sections_are_separated(self):
        text = """Vinit Jumani
jumanivinit15@gmail.com | +91 9313783429 | Ahmedabad, Gujarat
https://linkedin.com/in/vinit-jumani
https://github.com/Vinit-Jumani
Professional Training
Infolabz IT Services Pvt. Ltd. (Jun 2023 - April 2024)
Worked extensively with Django to develop full-stack applications.
Projects
E-commerce Platform
Built a full-stack e-commerce platform using Django.
Soft Skills
OOP, Data Structures, Problem Solving, Quick Learner
Education
Master of Computer Applications - Gujarat Technological University (2024 - 2026)
"""
        profile = extract_resume_profile(
            text,
            hyperlinks=[
                {"label": "GitHub", "url": "https://github.com/Vinit-Jumani"},
                {"label": "GitHub Repository", "url": "https://github.com/Vinit-Jumani/Django-E-commerce-Project"},
                {"label": "Live Demo", "url": "https://demo.example.com/ecom"},
            ],
        )
        self.assertTrue(profile["experience"])
        self.assertIn("Infolabz IT Services Pvt. Ltd.", " ".join(profile["experience"]))
        self.assertTrue(profile["experience_is_training"])
        self.assertEqual(profile["github"], "https://github.com/Vinit-Jumani")
        self.assertIsNone(profile["website"])
        self.assertNotIn("Problem Solving", " ".join(profile["projects"]))

    def test_skill_extraction_avoids_false_positives_for_go_and_c(self):
        text = "I want to go through the curriculum. Achieved Grade C in seminar."
        skills = extract_skills(text)
        self.assertNotIn("Go", skills)
        self.assertNotIn("C", skills)
        real_skills = extract_skills("Technical Skills: C, C++, Python, Go")
        self.assertIn("C", real_skills)
        self.assertIn("Go", real_skills)

    def test_scanned_pdf_reports_clean_ocr_message_when_unavailable(self):
        doc = fitz.open()
        doc.new_page()  # Blank/image-like page with no selectable text
        raw = doc.tobytes()
        doc.close()
        upload = SimpleUploadedFile("scanned.pdf", raw, content_type="application/pdf")
        with self.assertRaises(ValueError) as ctx:
            extract_uploaded_resume(upload, enable_ocr=False)
        self.assertIn("selectable text", str(ctx.exception))

    def test_pdf_annotation_hyperlink_is_extracted(self):
        document = fitz.open()
        page = document.new_page()
        page.insert_text((60, 70), "Asha Patel\nasha@example.com\nPython Django developer")
        page.insert_text((60, 110), "Portfolio")
        page.insert_link(
            {"kind": fitz.LINK_URI, "from": fitz.Rect(55, 95, 150, 120), "uri": "https://example.com/portfolio"}
        )
        raw = document.tobytes()
        document.close()
        upload = SimpleUploadedFile("resume.pdf", raw, content_type="application/pdf")
        text, links, meta = extract_uploaded_resume(upload, enable_ocr=False)
        self.assertIn("Asha Patel", text)
        self.assertTrue(any(link["url"] == "https://example.com/portfolio" for link in links))

    def test_docx_text_and_table_are_extracted(self):
        document = Document()
        document.add_paragraph("Asha Patel")
        document.add_paragraph("asha@example.com")
        document.add_paragraph("Python Django full stack developer with experience building web applications.")
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Python"
        table.cell(0, 1).text = "Django"
        buffer = io.BytesIO()
        document.save(buffer)
        upload = SimpleUploadedFile(
            "resume.docx",
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        text, links, meta = extract_uploaded_resume(upload)
        self.assertIn("Asha Patel", text)
        self.assertIn("Python | Django", text)

    def test_invalid_and_corrupted_files_raise_clean_value_errors(self):
        with self.assertRaisesRegex(ValueError, "empty"):
            extract_uploaded_resume(SimpleUploadedFile("empty.pdf", b""))

        with self.assertRaisesRegex(ValueError, "PDF or DOCX"):
            extract_uploaded_resume(SimpleUploadedFile("notes.txt", b"hello world" * 10))

        with self.assertRaisesRegex(ValueError, "corrupted"):
            extract_uploaded_resume(SimpleUploadedFile("broken.pdf", b"%PDF-1.4\nnot-valid-pdf"))

        with self.assertRaisesRegex(ValueError, "corrupted"):
            extract_uploaded_resume(SimpleUploadedFile("broken.docx", b"not-a-zip-archive"))

        oversized = SimpleUploadedFile("big.pdf", b"0" * (MAX_FILE_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "10 MB"):
            extract_uploaded_resume(oversized)


class ResumeScoringTests(TestCase):
    def test_ats_score_is_bounded_and_explainable(self):
        profile = extract_resume_profile(
            "Asha Patel\nasha@example.com\n+91 9876543210\nSkills\nPython Django SQL\nEducation\nBCA"
        )
        profile["text_length"] = 1000
        breakdown = calculate_ats_breakdown(profile)
        self.assertEqual(calculate_ats_score(profile), breakdown["score"])
        self.assertGreaterEqual(breakdown["score"], 0)
        self.assertLessEqual(breakdown["score"], 100)
        self.assertTrue(breakdown["categories"])
        self.assertTrue(all("reason" in c for c in breakdown["categories"]))
        self.assertTrue(breakdown["deductions"])
        self.assertTrue(breakdown["recommendations"])

    def test_ordinary_fresher_resume_is_not_over_scored(self):
        ordinary_text = """Asha Patel
asha@example.com | +91 9876543210
Objective
Looking for a software developer role.
Technical Skills
Python, Django, HTML, CSS, MySQL, Git
Training
Python Training, 3 months, 2024
Projects
Library Management System
Built a basic library app.
Education
MCA - 82% (2025)
12th - 85%
"""
        profile = extract_resume_profile(ordinary_text)
        profile["text_length"] = len(ordinary_text)
        breakdown = calculate_ats_breakdown(profile)
        # Academic percentages like 85% must not earn full impact points
        self.assertLess(breakdown["score"], 75)
        self.assertGreater(breakdown["score"], 35)

    def test_strong_resume_scores_higher_than_ordinary(self):
        strong_text = """Asha Patel
asha@example.com | +91 9876543210 | Ahmedabad
https://linkedin.com/in/ashapatel | https://github.com/ashapatel
Professional Summary
Full-stack MCA graduate experienced in Python, Django, REST APIs, PostgreSQL, and Docker with production-oriented academic projects.
Technical Skills
Python, Django, FastAPI, JavaScript, React, PostgreSQL, MySQL, Redis, Docker, Git, GitHub, Linux, Pytest
Work Experience
Software Engineering Intern, TechCorp (Jan 2025 - Jun 2025)
- Built REST API endpoints in Django and reduced query latency by 35%.
- Automated integration testing with Pytest covering 120+ test cases.
Projects
ResumeIQ Analyzer
Technologies: Python, Django, PostgreSQL, Docker
- Designed an analytics dashboard serving 200+ active students with 40% faster report rendering.
- Implemented automated PDF and DOCX export pipelines.
- Repository: https://github.com/ashapatel/resumeiq
Education
Master of Computer Applications (MCA), 2025
Certifications
AWS Certified Cloud Practitioner
"""
        profile = extract_resume_profile(strong_text)
        profile["text_length"] = len(strong_text)
        breakdown = calculate_ats_breakdown(profile)
        self.assertGreaterEqual(breakdown["score"], 82)

    def test_skill_comparison_and_job_insights(self):
        jd = "We need a Python, Django, PostgreSQL, and Docker developer."
        jd_skills = extract_jd_skills(jd)
        matching, missing = compare_skills(["Python", "Django"], jd_skills)
        self.assertEqual(matching, ["Python", "Django"])
        self.assertIn("Docker", missing)
        self.assertIn("PostgreSQL", missing)
        kw = calculate_match_score(matching, jd_skills)
        self.assertEqual(kw, 50.0)
        hybrid = calculate_hybrid_score(kw, 70.0)
        self.assertEqual(hybrid, round(50.0 * 0.65 + 70.0 * 0.35, 2))
        insights = generate_job_match_insights(matching, missing, kw, 70.0, hybrid)
        self.assertIn("summary", insights)
        self.assertTrue(insights["tips"])


class GeminiIntegrationAndImproverTests(TestCase):
    def test_extract_json_object_handles_fences_and_extra_text(self):
        raw = 'Here is the draft:\n```json\n{"name": "Asha Patel", "technical_skills": ["Python"]}\n```'
        parsed = _extract_json_object(raw)
        self.assertEqual(parsed["name"], "Asha Patel")

    def test_friendly_ai_error_maps_errors_safely(self):
        err_404 = ClientError(404, {"error": {"message": "not found"}}, None)
        self.assertIn("model", friendly_ai_error(err_404).lower())
        err_503 = ServerError(503, {"error": {"message": "busy"}}, None)
        self.assertIn("busy", friendly_ai_error(err_503).lower())

    def test_merge_original_resume_facts_blocks_fabricated_skills(self):
        profile = {
            "name": "Asha Patel",
            "email": "asha@example.com",
            "phone": "+91 9876543210",
            "skills": ["Python", "Django"],
            "education": ["MCA"],
            "experience": ["Python Intern"],
            "projects": ["Demo App"],
            "certifications": [],
            "links": [{"label": "GitHub", "url": "https://github.com/asha"}],
            "github": "https://github.com/asha",
        }
        ai_output = {
            "name": "Wrong Name",
            "email": "",
            "technical_skills": ["Python", "Kubernetes", "Rust"],
        }
        merged = _merge_original_resume_facts(ai_output, profile, resume_text="Asha Patel Python Django")
        self.assertEqual(merged["name"], "Asha Patel")
        self.assertEqual(merged["email"], "asha@example.com")
        self.assertEqual(merged["technical_skills"], ["Python"])
        self.assertNotIn("Kubernetes", merged["technical_skills"])

    def test_merge_attaches_project_repos_and_keeps_header_clean(self):
        profile = {
            "name": "Vinit Jumani",
            "email": "vinit@example.com",
            "phone": "+91 9313783429",
            "skills": ["Python", "Django"],
            "education": ["MCA - GTU"],
            "experience": ["Infolabz IT Services"],
            "projects": ["Live Demo | GitHub Repository", "2024 - 2026"],
            "certifications": [],
            "links": [
                {"label": "GitHub", "url": "https://github.com/Vinit-Jumani"},
                {"label": "GitHub Repository", "url": "https://github.com/Vinit-Jumani/AI-Resume-Analyzer"},
                {"label": "Live Demo", "url": "https://demo.example.com"},
            ],
            "github": "https://github.com/Vinit-Jumani",
        }
        ai_output = {
            "experience_training": [
                {"role": "Intern", "company": "Infolabz IT Services", "dates": "Jun 2023 - Apr 2024", "description": ["Built Django apps."]}
            ],
            "projects": [
                {"name": "AI Resume Analyzer", "technologies": ["Django"], "description": ["Evaluated resumes."], "github": "", "demo": ""}
            ],
            "education": [
                {"degree": "MCA", "institution": "GTU", "dates": "2024 - 2026", "grade": "7.80 CGPA"}
            ],
        }
        merged = _merge_original_resume_facts(ai_output, profile, resume_text="Python Django")
        self.assertEqual(len(merged["projects"]), 1)
        self.assertEqual(merged["projects"][0]["github"], "https://github.com/Vinit-Jumani/AI-Resume-Analyzer")
        self.assertEqual(merged["links"], [])
        self.assertIsInstance(merged["experience_training"][0], dict)
        self.assertIsInstance(merged["education"][0], dict)

    def test_tfidf_fallback_similarity_when_local_embeddings_disabled(self):
        from .analysis import calculate_semantic_similarity

        with patch.dict(os.environ, {"USE_LOCAL_EMBEDDINGS": "false"}):
            score = calculate_semantic_similarity(
                "Python Django PostgreSQL developer building REST APIs",
                "Seeking Python Django developer with PostgreSQL and REST APIs",
            )
        self.assertGreater(score, 20.0)
        self.assertLessEqual(score, 100.0)


class ResumeExportTests(TestCase):
    def setUp(self):
        self.content = {
            "name": "Asha Patel",
            "email": "asha@example.com",
            "phone": "+91 9876543210",
            "linkedin": "https://linkedin.com/in/asha",
            "github": "https://github.com/asha",
            "website": "https://asha.example.com",
            "professional_summary": "Python developer.",
            "technical_skills": ["Python", "Django"],
            "experience_training": [
                {
                    "role": "Python Intern",
                    "company": "Infolabz IT Services Pvt. Ltd.",
                    "dates": "Jun 2023 - Apr 2024",
                    "description": ["Built full-stack Django applications."],
                }
            ],
            "projects": [
                {
                    "name": "Demo",
                    "technologies": ["Django"],
                    "description": ["Built a demo app."],
                    "github": "https://github.com/asha/demo",
                }
            ],
            "education": [
                {
                    "degree": "BCA",
                    "institution": "Gujarat University",
                    "dates": "2021 - 2024",
                    "grade": "7.03 CGPA",
                }
            ],
            "certifications": [],
            "languages": ["English"],
        }

    def test_pdf_contains_contact_clickable_links_no_raw_dicts_and_embedded_fonts(self):
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            path = tmp.name
        try:
            generate_resume_pdf(self.content, path)
            size_bytes = os.path.getsize(path)
            with fitz.open(path) as pdf:
                text = "\n".join(page.get_text() for page in pdf)
                links = [link for page in pdf for link in page.get_links()]
            self.assertIn("Asha Patel", text)
            self.assertIn("asha@example.com", text)
            self.assertIn("9876543210", text)
            self.assertIn("Infolabz IT Services Pvt. Ltd.", text)
            self.assertIn("Gujarat University", text)
            self.assertNotIn("{'", text)
            self.assertGreaterEqual(len(links), 4)
            self.assertGreaterEqual(size_bytes, 35000)
        finally:
            os.remove(path)

    def test_docx_contains_contact_and_hyperlinks(self):
        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
            path = tmp.name
        try:
            generate_resume_docx(self.content, path)
            document = Document(path)
            text = "\n".join(p.text for p in document.paragraphs)
            links = [rel.target_ref for rel in document.part.rels.values() if "hyperlink" in rel.reltype]
            self.assertIn("Asha Patel", text)
            self.assertIn("asha@example.com", text)
            self.assertIn("Infolabz IT Services Pvt. Ltd.", text)
            self.assertNotIn("{'", text)
            self.assertGreaterEqual(len(links), 4)
        finally:
            os.remove(path)


class WebWorkflowAndAPITests(TestCase):
    def setUp(self):
        self.client = Client()
        self.api_client = APIClient()

    def test_pages_render_cleanly(self):
        for route in ("/", "/analyzer/", "/how-it-works/", "/history-page/", "/job-descriptions/", "/settings/"):
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 200, f"Failed GET {route}")

    @patch("myapp.pages.analyze_resume_with_ai", side_effect=RuntimeError("Simulated AI outage"))
    def test_analyzer_flow_survives_ai_failure_and_saves_history(self, _mock_ai):
        pdf_bytes = _make_pdf_bytes([
            "Asha Patel",
            "asha@example.com | +91 9876543210",
            "Professional Summary",
            "MCA student building web apps with Python and Django.",
            "Technical Skills",
            "Python, Django, PostgreSQL, Git",
            "Projects",
            "Resume Analyzer",
            "Built a web tool with Django and reduced processing time by 30%.",
            "Education",
            "MCA (2025)",
        ])
        upload = SimpleUploadedFile("asha_resume.pdf", pdf_bytes, content_type="application/pdf")
        resp = self.client.post("/analyzer/", {"resume": upload, "analysis_mode": "health_check"})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Asha Patel")
        self.assertContains(resp, "AI feedback unavailable")
        self.assertEqual(ResumeAnalysis.objects.count(), 1)
        record = ResumeAnalysis.objects.first()

        # Verify history detail, parser, health report, and improve fallback + exports
        self.assertEqual(self.client.get(f"/history/{record.id}/").status_code, 200)
        self.assertEqual(self.client.get("/parser/").status_code, 200)
        self.assertEqual(self.client.get("/health-report/").status_code, 200)

        with patch("myapp.pages.improve_resume_with_ai", side_effect=RuntimeError("AI offline")):
            imp_resp = self.client.post("/improve/")
            self.assertEqual(imp_resp.status_code, 200)
            self.assertContains(imp_resp, "Source-Preserving Local Draft")

        pdf_dl = self.client.post("/download/pdf/")
        self.assertEqual(pdf_dl.status_code, 200)
        self.assertEqual(pdf_dl["Content-Type"], "application/pdf")

        docx_dl = self.client.post("/download/docx/")
        self.assertEqual(docx_dl.status_code, 200)
        self.assertIn("wordprocessingml", docx_dl["Content-Type"])

    @patch("myapp.pages.calculate_semantic_similarity", side_effect=RuntimeError("Model unavailable"))
    @patch("myapp.pages.analyze_resume_with_ai", return_value="### Resume strengths\n- Good Python skills")
    def test_job_match_falls_back_to_keyword_only_when_semantic_fails(self, _mock_ai, _mock_sem):
        pdf_bytes = _make_pdf_bytes([
            "Asha Patel",
            "asha@example.com | +91 9876543210",
            "Technical Skills: Python, Django, SQL",
            "Education: MCA",
        ])
        upload = SimpleUploadedFile("asha_jd.pdf", pdf_bytes, content_type="application/pdf")
        resp = self.client.post(
            "/analyzer/",
            {
                "resume": upload,
                "analysis_mode": "job_match",
                "job_description": "Looking for Python, Django, and Docker engineer.",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Semantic similarity could not be calculated")
        self.assertEqual(self.client.get("/job-report/").status_code, 200)

    def test_health_endpoint(self):
        response = self.api_client.get("/api/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "ok")

    def test_history_endpoint_returns_results(self):
        response = self.api_client.get("/api/history/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("results", response.data)

    def test_analyze_requires_resume_text(self):
        response = self.api_client.post(
            "/api/analyze/", {"resume_text": "", "analysis_mode": "health_check"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_job_match_requires_job_description(self):
        response = self.api_client.post(
            "/api/analyze/",
            {"resume_text": "Python developer", "analysis_mode": "job_match", "job_description": ""},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_history_model_can_store_report(self):
        row = ResumeAnalysis.objects.create(
            analysis_mode="health_check",
            analysis_version="v2",
            ats_score=60,
            matching_skills=["Python"],
            report_data={"data": {"name": "Asha"}},
        )
        self.assertEqual(row.ats_score, 60)
        self.assertEqual(row.report_data["data"]["name"], "Asha")
