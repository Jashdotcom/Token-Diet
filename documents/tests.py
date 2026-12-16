from io import BytesIO
import tempfile
from pathlib import Path
from unittest.mock import patch

from docx import Document as DocxDocument
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from documents.chunking import chunk_text
from documents.models import Chunk, Document
from documents.retrieval import cosine_similarity, retrieve_chunks
from documents.services import extract_text


class DocumentExtractionTests(SimpleTestCase):
    def test_extracts_txt_with_unicode(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "notes.TXT"
            path.write_text("RAG supports café documents.", encoding="utf-8")
            self.assertEqual(extract_text(str(path)), "RAG supports café documents.")

    def test_extracts_docx_paragraphs(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "notes.docx"
            document = DocxDocument()
            document.add_paragraph("First paragraph.")
            document.add_paragraph("")
            document.add_paragraph("Second paragraph.")
            document.save(path)
            self.assertEqual(
                extract_text(str(path)),
                "First paragraph.\nSecond paragraph.",
            )

    @patch("documents.services.PdfReader")
    def test_extracts_nonempty_pdf_pages(self, reader_class):
        page_one = type("Page", (), {"extract_text": lambda self: "Page one"})()
        empty_page = type("Page", (), {"extract_text": lambda self: None})()
        page_two = type("Page", (), {"extract_text": lambda self: "Page two"})()
        reader_class.return_value.pages = [page_one, empty_page, page_two]
        self.assertEqual(extract_text("document.pdf"), "Page one\nPage two")

    def test_empty_txt_returns_empty_string(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "empty.txt"
            path.write_text("", encoding="utf-8")
            self.assertEqual(extract_text(str(path)), "")

    def test_unsupported_type_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsupported file type"):
            extract_text("archive.csv")

    def test_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            extract_text("missing.txt")

    @patch("documents.services.PdfReader", side_effect=ValueError("broken PDF"))
    def test_malformed_pdf_failure_is_reported(self, _reader_class):
        with self.assertRaisesRegex(ValueError, "broken PDF"):
            extract_text("broken.pdf")


class ChunkingTests(SimpleTestCase):
    def test_chunks_are_ordered_and_overlap(self):
        chunks = chunk_text("one two three four five", chunk_size=3, overlap=1)
        self.assertEqual(chunks, ["one two three", "three four five"])

    def test_short_and_empty_documents(self):
        self.assertEqual(chunk_text("tiny text", chunk_size=10, overlap=2), ["tiny text"])
        self.assertEqual(chunk_text("  \n ", chunk_size=10, overlap=2), [])

    def test_large_document_has_no_empty_chunks(self):
        chunks = chunk_text(" ".join(f"w{i}" for i in range(1000)), chunk_size=100, overlap=20)
        self.assertEqual(len(chunks), 13)
        self.assertTrue(all(chunk.strip() for chunk in chunks))
        self.assertTrue(chunks[0].endswith("w99"))
        self.assertTrue(chunks[1].startswith("w80"))

    def test_invalid_chunk_configuration_is_rejected(self):
        for size, overlap in ((0, 0), (10, -1), (10, 10)):
            with self.subTest(size=size, overlap=overlap):
                with self.assertRaises(ValueError):
                    chunk_text("text", chunk_size=size, overlap=overlap)


class RetrievalTests(TestCase):
    def setUp(self):
        self.document = Document.objects.create(
            title="Guide",
            file="documents/guide.txt",
            file_type="txt",
            status="processed",
        )

    @patch("documents.retrieval.generate_embedding", return_value=[1.0, 0.0])
    def test_retrieves_relevant_chunks_in_similarity_order_and_respects_top_k(self, _embedding):
        relevant = Chunk.objects.create(
            document=self.document, content="relevant", chunk_index=0, embedding=[1.0, 0.0]
        )
        Chunk.objects.create(
            document=self.document, content="less relevant", chunk_index=1, embedding=[0.6, 0.8]
        )
        Chunk.objects.create(
            document=self.document, content="unrelated", chunk_index=2, embedding=[0.0, 1.0]
        )
        results = retrieve_chunks("question", top_k=1)
        self.assertEqual([item["chunk"] for item in results], [relevant])
        self.assertAlmostEqual(results[0]["similarity"], 1.0)

    @patch("documents.retrieval.generate_embedding", return_value=[1.0, 0.0])
    def test_empty_database_and_invalid_embeddings(self, _embedding):
        self.assertEqual(retrieve_chunks("question"), [])
        Chunk.objects.create(
            document=self.document, content="invalid", chunk_index=0, embedding=["bad"]
        )
        self.assertEqual(retrieve_chunks("question"), [])

    def test_empty_query_and_invalid_top_k_are_rejected(self):
        with self.assertRaises(ValueError):
            retrieve_chunks(" ")
        with self.assertRaises(ValueError):
            retrieve_chunks("query", top_k=0)

    def test_cosine_similarity_handles_zero_and_mismatched_vectors(self):
        self.assertEqual(cosine_similarity([0, 0], [1, 0]), 0.0)
        self.assertEqual(cosine_similarity([1], [1, 0]), 0.0)


class DocumentDashboardTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.media_directory = tempfile.TemporaryDirectory()
        self.media_settings = override_settings(MEDIA_ROOT=self.media_directory.name)
        self.media_settings.enable()
        self.addCleanup(self.media_settings.disable)
        self.addCleanup(self.media_directory.cleanup)

    def test_dashboard_documents_page_is_available(self):
        response = self.client.get("/documents/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "dashboard/documents.js?v=2")
        self.assertContains(response, "Upload a document")
        self.assertContains(response, "All documents")
        self.assertNotContains(response, "Sign in")
        self.assertNotContains(response, "Login")
        self.assertNotContains(response, "Sign out")
        self.assertNotContains(response, "delete-confirmation")
        self.assertNotContains(response, ">Delete<")

    def test_document_stats_show_failed_as_a_separate_fourth_card(self):
        response = self.client.get("/documents/")
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        stats_start = content.index('<section class="metric-grid document-stats-grid"')
        stats_end = content.index("</section>", stats_start)
        stats_markup = content[stats_start:stats_end]

        self.assertEqual(stats_markup.count('class="metric-card"'), 4)
        label_positions = [
            stats_markup.index(f'class="metric-label">{label}</span>')
            for label in ("Documents", "Indexed chunks", "Processed", "Failed")
        ]
        self.assertEqual(label_positions, sorted(label_positions))
        self.assertContains(response, 'id="failed-count">0</strong>')
        self.assertContains(response, 'id="failed-subtext">Failed to process</small>')
        self.assertNotContains(response, "Processing / failed")
        self.assertNotContains(response, "processing-count")
        self.assertNotContains(response, "uploaded-count")

    def test_dashboard_home_has_no_login_navigation(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "dashboard/app.js?v=7")
        self.assertNotContains(response, "Sign in")
        self.assertNotContains(response, "Login")
        self.assertNotContains(response, "Sign out")

    def test_document_api_lists_stored_status_and_metadata(self):
        document = Document.objects.create(
            title="Guide",
            file="documents/guide.txt",
            file_type="txt",
            status="processing",
        )
        response = self.client.get("/api/document/", HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]["id"], document.pk)
        self.assertEqual(response.data[0]["status"], "processing")
        self.assertEqual(response.data[0]["file_type"], "txt")
        self.assertIn("uploaded_at", response.data[0])

    def test_document_stats_return_current_documents_statuses_and_chunks(self):
        document = Document.objects.create(
            title="Guide",
            file="documents/guide.txt",
            file_type="txt",
            status="processed",
        )
        Chunk.objects.create(
            document=document,
            content="Indexed text",
            chunk_index=0,
        )

        response = self.client.get("/api/document/stats/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["document_count"], 1)
        self.assertEqual(response.data["chunk_count"], 1)
        self.assertEqual(response.data["statuses"]["processed"], 1)
        self.assertEqual(response.data["statuses"]["failed"], 0)

    def test_document_stats_return_zeroes_for_an_empty_library(self):
        response = self.client.get("/api/document/stats/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["document_count"], 0)
        self.assertEqual(response.data["chunk_count"], 0)
        self.assertEqual(
            response.data["statuses"],
            {"uploaded": 0, "processing": 0, "processed": 0, "failed": 0},
        )

    def test_document_api_does_not_expose_delete_method(self):
        response = self.client.delete("/api/document/1/")
        self.assertEqual(response.status_code, 405)

    @patch("documents.views.ingest_document")
    def test_upload_reports_successful_processing_and_keeps_api_response_shape(
        self, ingest
    ):
        def process(document):
            document.status = "processed"
            document.save(update_fields=["status"])

        ingest.side_effect = process
        response = self.client.post(
            "/api/document/",
            {
                "title": "New guide",
                "file_type": "txt",
                "file": SimpleUploadedFile("guide.txt", b"Useful source text."),
            },
            format="multipart",
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], "processed")
        self.assertEqual(Document.objects.get().status, "processed")

    @patch("documents.views.ingest_document")
    def test_upload_processing_failure_is_returned_and_persisted(self, ingest):
        def fail(document):
            document.status = "failed"
            document.save(update_fields=["status"])
            raise ValueError("Invalid source")

        ingest.side_effect = fail
        response = self.client.post(
            "/api/document/",
            {
                "title": "Broken guide",
                "file_type": "txt",
                "file": SimpleUploadedFile("broken.txt", b"Invalid source"),
            },
            format="multipart",
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("Invalid source", response.data["error"])
        self.assertEqual(response.data["document"]["status"], "failed")
        self.assertEqual(Document.objects.get().status, "failed")

    def test_txt_docx_and_pdf_uploads_create_chunks_and_finish_processed(self):
        docx_content = BytesIO()
        docx_document = DocxDocument()
        docx_document.add_paragraph("Annual learning allowance is INR 12,000.")
        docx_document.save(docx_content)

        class PdfPage:
            def extract_text(self):
                return "Annual learning allowance is INR 12,000."

        uploads = [
            SimpleUploadedFile(
                "guide.txt",
                b"Annual learning allowance is INR 12,000.",
                content_type="text/plain",
            ),
            SimpleUploadedFile(
                "guide.docx",
                docx_content.getvalue(),
                content_type=(
                    "application/vnd.openxmlformats-officedocument."
                    "wordprocessingml.document"
                ),
            ),
            SimpleUploadedFile(
                "guide.pdf",
                b"%PDF-1.4 test fixture",
                content_type="application/pdf",
            ),
        ]

        with patch(
            "documents.ingestion.generate_embedding",
            return_value=[1.0, 0.0],
        ), patch("documents.services.PdfReader") as pdf_reader:
            pdf_reader.return_value.pages = [PdfPage()]
            for uploaded_file in uploads:
                with self.subTest(filename=uploaded_file.name):
                    response = self.client.post(
                        "/api/document/",
                        {
                            "title": uploaded_file.name,
                            "file_type": Path(uploaded_file.name).suffix[1:],
                            "file": uploaded_file,
                        },
                        format="multipart",
                        HTTP_ACCEPT="application/json",
                    )
                    self.assertEqual(response.status_code, 201, response.data)
                    self.assertEqual(response.data["status"], "processed")
                    document = Document.objects.get(title=uploaded_file.name)
                    self.assertEqual(document.status, "processed")
                    self.assertEqual(document.chunks.count(), 1)
                    self.assertEqual(
                        document.chunks.get().embedding,
                        [1.0, 0.0],
                    )

    def test_empty_file_is_rejected_and_corrupted_uploads_are_failed(self):
        empty_response = self.client.post(
            "/api/document/",
            {
                "title": "empty.txt",
                "file_type": "txt",
                "file": SimpleUploadedFile("empty.txt", b""),
            },
            format="multipart",
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(empty_response.status_code, 400)
        self.assertIn("empty", str(empty_response.data).lower())
        self.assertFalse(Document.objects.exists())

        uploads = [
            ("blank.txt", b" \n\t", "txt"),
            ("corrupted.docx", b"not a DOCX archive", "docx"),
            ("corrupted.pdf", b"not a PDF", "pdf"),
        ]

        for filename, contents, file_type in uploads:
            with self.subTest(filename=filename):
                pdf_reader_patch = (
                    patch(
                        "documents.services.PdfReader",
                        side_effect=ValueError("Invalid PDF file."),
                    )
                    if file_type == "pdf"
                    else patch("documents.services.PdfReader")
                )
                with pdf_reader_patch:
                    response = self.client.post(
                        "/api/document/",
                        {
                            "title": filename,
                            "file_type": file_type,
                            "file": SimpleUploadedFile(filename, contents),
                        },
                        format="multipart",
                        HTTP_ACCEPT="application/json",
                    )

                self.assertEqual(
                    response.status_code,
                    422,
                    getattr(response, "data", None),
                )
                document = Document.objects.get(title=filename)
                self.assertEqual(document.status, "failed")
                self.assertEqual(document.chunks.count(), 0)
                self.assertTrue(response.data["error"])

    def test_document_upload_endpoint_enforces_csrf(self):
        csrf_client = APIClient(enforce_csrf_checks=True)
        page_response = csrf_client.get("/documents/")
        self.assertEqual(page_response.status_code, 200)
        token = csrf_client.cookies["csrftoken"].value
        upload_data = {
            "title": "CSRF guide",
            "file_type": "txt",
            "file": SimpleUploadedFile("csrf.txt", b"CSRF protected upload."),
        }

        rejected = csrf_client.post(
            "/api/document/",
            upload_data,
            format="multipart",
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(rejected.status_code, 403)

        upload_data["file"] = SimpleUploadedFile(
            "csrf.txt",
            b"CSRF protected upload.",
        )

        def mark_processed(document):
            document.status = "processed"
            document.save(update_fields=["status"])

        with patch("documents.views.ingest_document") as ingest:
            ingest.side_effect = mark_processed
            accepted = csrf_client.post(
                "/api/document/",
                upload_data,
                format="multipart",
                HTTP_ACCEPT="application/json",
                HTTP_X_CSRFTOKEN=token,
            )

        self.assertEqual(accepted.status_code, 201, accepted.content)

    @override_settings(DEBUG=False)
    def test_production_document_endpoint_does_not_render_browsable_html(self):
        response = self.client.get("/api/document/", HTTP_ACCEPT="text/html")
        self.assertEqual(response["Content-Type"], "application/json")
