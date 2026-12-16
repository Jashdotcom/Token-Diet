import tempfile
import tempfile
from pathlib import Path
from unittest.mock import patch

from docx import Document as DocxDocument
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from documents.chunking import chunk_text
from documents.models import Chunk, Document
from documents.retrieval import cosine_similarity, retrieve_chunks
from documents.services import extract_text
from rag.models import BenchmarkResult, BenchmarkRun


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
        self.assertContains(response, "Upload a document")
        self.assertContains(response, "All documents")
        self.assertContains(response, 'href="/login/?next=/documents/"')

    def test_dashboard_login_authenticates_non_staff_users(self):
        user = get_user_model().objects.create_user(
            username="regular",
            password="test-password",
        )
        self.assertFalse(user.is_staff)

        page = self.client.get("/login/?next=/documents/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'name="csrfmiddlewaretoken"')
        self.assertContains(page, 'name="username"')
        response = self.client.post(
            "/login/",
            {
                "username": "regular",
                "password": "test-password",
                "next": "/documents/",
            },
        )

        self.assertRedirects(response, "/documents/")
        self.assertTrue(self.client.get("/documents/").wsgi_request.user.is_authenticated)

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

    def _save_document_file(self, title, filename, content):
        document = Document(
            title=title,
            file_type="txt",
            status="processed",
        )
        document.file.save(
            filename,
            SimpleUploadedFile(filename, content),
            save=True,
        )
        return document

    def test_delete_requires_authentication_and_returns_not_found_for_missing_id(self):
        document = self._save_document_file("Guide", "guide.txt", b"Keep me")
        user_model = get_user_model()
        regular_user = user_model.objects.create_user(
            username="regular",
            password="test-password",
        )

        self.assertEqual(
            self.client.delete(f"/api/document/{document.pk}/").status_code,
            403,
        )
        self.client.force_authenticate(user=regular_user)
        self.assertEqual(
            self.client.delete("/api/document/999999/").status_code,
            404,
        )
        self.assertTrue(Document.objects.filter(pk=document.pk).exists())
        self.assertTrue(document.file.storage.exists(document.file.name))

    def test_authenticated_non_staff_user_can_delete_only_the_selected_document(self):
        target = self._save_document_file("Target", "target.txt", b"Delete me")
        unrelated = self._save_document_file("Unrelated", "unrelated.txt", b"Keep me")
        target_chunk = Chunk.objects.create(
            document=target,
            content="Target chunk",
            chunk_index=0,
        )
        unrelated_chunk = Chunk.objects.create(
            document=unrelated,
            content="Unrelated chunk",
            chunk_index=0,
        )
        user = get_user_model().objects.create_user(
            username="regular",
            password="test-password",
        )
        self.assertFalse(user.is_staff)
        self.client.force_authenticate(user=user)

        response = self.client.delete(f"/api/document/{target.pk}/")

        self.assertEqual(response.status_code, 204)
        self.assertFalse(Document.objects.filter(pk=target.pk).exists())
        self.assertFalse(Chunk.objects.filter(pk=target_chunk.pk).exists())
        self.assertFalse(target.file.storage.exists(target.file.name))
        self.assertTrue(Document.objects.filter(pk=unrelated.pk).exists())
        self.assertTrue(Chunk.objects.filter(pk=unrelated_chunk.pk).exists())
        self.assertTrue(unrelated.file.storage.exists(unrelated.file.name))

    def test_staff_deletion_removes_target_file_and_chunks_but_preserves_history(self):
        target = self._save_document_file("Target", "target.txt", b"Delete me")
        unrelated = self._save_document_file("Unrelated", "unrelated.txt", b"Keep me")
        target_chunk = Chunk.objects.create(
            document=target,
            content="Target chunk",
            chunk_index=0,
        )
        unrelated_chunk = Chunk.objects.create(
            document=unrelated,
            content="Unrelated chunk",
            chunk_index=0,
        )
        run = BenchmarkRun.objects.create(summary={"question_count": 1})
        result = BenchmarkResult.objects.create(
            run=run,
            question_id="rag-001",
            question="Historical question",
            normal_status="answered",
            diet_status="answered",
            manual_evaluation={"normal": {"overall_score": 4}},
        )
        staff_user = get_user_model().objects.create_user(
            username="staff",
            password="test-password",
            is_staff=True,
        )
        self.client.force_authenticate(user=staff_user)

        response = self.client.delete(f"/api/document/{target.pk}/")

        self.assertEqual(response.status_code, 204)
        self.assertFalse(Document.objects.filter(pk=target.pk).exists())
        self.assertFalse(Chunk.objects.filter(pk=target_chunk.pk).exists())
        self.assertFalse(target.file.storage.exists(target.file.name))
        self.assertTrue(Document.objects.filter(pk=unrelated.pk).exists())
        self.assertTrue(Chunk.objects.filter(pk=unrelated_chunk.pk).exists())
        self.assertTrue(unrelated.file.storage.exists(unrelated.file.name))
        self.assertTrue(BenchmarkRun.objects.filter(pk=run.pk).exists())
        self.assertTrue(BenchmarkResult.objects.filter(pk=result.pk).exists())
        stats = self.client.get("/api/document/stats/")
        self.assertEqual(stats.data["document_count"], 1)
        self.assertEqual(stats.data["chunk_count"], 1)

    def test_storage_deletion_failure_keeps_document_and_restores_file(self):
        document = self._save_document_file("Guide", "guide.txt", b"Preserve me")
        Chunk.objects.create(
            document=document,
            content="Keep this chunk",
            chunk_index=0,
        )
        storage = document.file.storage
        original_delete = storage.delete

        def delete_then_fail(name):
            original_delete(name)
            raise OSError("Storage failure after removal")

        staff_user = get_user_model().objects.create_user(
            username="staff",
            password="test-password",
            is_staff=True,
        )
        self.client.force_authenticate(user=staff_user)
        with patch.object(storage, "delete", side_effect=delete_then_fail):
            response = self.client.delete(f"/api/document/{document.pk}/")

        self.assertEqual(response.status_code, 500)
        self.assertTrue(Document.objects.filter(pk=document.pk).exists())
        self.assertEqual(Chunk.objects.filter(document=document).count(), 1)
        self.assertTrue(storage.exists(document.file.name))
        with storage.open(document.file.name, "rb") as restored:
            self.assertEqual(restored.read(), b"Preserve me")

    def test_session_authenticated_user_delete_requires_csrf(self):
        document = self._save_document_file("Guide", "guide.txt", b"CSRF protected")
        user = get_user_model().objects.create_user(
            username="regular",
            password="test-password",
        )
        self.assertFalse(user.is_staff)
        csrf_client = APIClient(enforce_csrf_checks=True)
        csrf_client.get("/login/")
        login_token = csrf_client.cookies["csrftoken"].value
        login_response = csrf_client.post(
            "/login/",
            {
                "username": "regular",
                "password": "test-password",
            },
            HTTP_X_CSRFTOKEN=login_token,
        )
        self.assertEqual(login_response.status_code, 302)
        self.assertEqual(login_response["Location"], "/")

        response = csrf_client.delete(f"/api/document/{document.pk}/")
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Document.objects.filter(pk=document.pk).exists())

        csrf_client.get("/documents/")
        csrf_token = csrf_client.cookies["csrftoken"].value
        response = csrf_client.delete(
            f"/api/document/{document.pk}/",
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(response.status_code, 204)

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

    @override_settings(DEBUG=False)
    def test_production_document_endpoint_does_not_render_browsable_html(self):
        response = self.client.get("/api/document/", HTTP_ACCEPT="text/html")
        self.assertEqual(response["Content-Type"], "application/json")
