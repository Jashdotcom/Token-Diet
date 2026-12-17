from io import BytesIO
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from docx import Document as DocxDocument
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from documents.chunking import chunk_text
from documents.models import Chunk, Document
from documents.retrieval import cosine_similarity, retrieve_chunks
from documents.services import extract_text
from documents.storage import CloudinaryRawStorage


class CloudinaryRawStorageTests(SimpleTestCase):
    class NotFound(Exception):
        pass

    def setUp(self):
        self.api = Mock()
        self.uploader = Mock()
        self.utils = Mock()
        self.exceptions = SimpleNamespace(NotFound=self.NotFound)
        self.utils.private_download_url.return_value = (
            "https://api.cloudinary.com/test/raw/download?"
            "signature=signed&expires_at=1300"
        )
        self.sdk_modules = (
            self.api,
            self.exceptions,
            self.uploader,
            self.utils,
        )
        self.sdk_patcher = patch(
            "documents.storage._get_cloudinary_modules",
            return_value=self.sdk_modules,
        )
        self.sdk_patcher.start()
        self.addCleanup(self.sdk_patcher.stop)
        self.storage = CloudinaryRawStorage()

    def test_save_uses_raw_public_id_and_does_not_overwrite(self):
        self.api.resource.side_effect = self.NotFound
        self.uploader.upload.side_effect = lambda _content, **options: {
            "public_id": options["public_id"],
            "existing": False,
        }

        saved_name = self.storage.save(
            "documents/guide.pdf",
            ContentFile(b"document bytes"),
        )

        self.assertEqual(saved_name, "documents/guide.pdf")
        upload_options = self.uploader.upload.call_args.kwargs
        self.assertEqual(upload_options["public_id"], "documents/guide.pdf")
        self.assertEqual(upload_options["resource_type"], "raw")
        self.assertEqual(upload_options["type"], "authenticated")
        self.assertFalse(upload_options["overwrite"])

    def test_save_fails_if_cloudinary_retains_an_existing_asset(self):
        self.api.resource.side_effect = self.NotFound
        self.uploader.upload.return_value = {
            "public_id": "documents/guide.pdf",
            "existing": True,
        }

        with self.assertRaisesRegex(FileExistsError, "retained an existing asset"):
            self.storage.save(
                "documents/guide.pdf",
                ContentFile(b"new document bytes"),
            )

    def test_save_chooses_an_alternate_name_when_cloudinary_has_a_collision(self):
        self.api.resource.side_effect = [
            {"public_id": "documents/guide.pdf"},
            self.NotFound(),
        ]
        self.uploader.upload.side_effect = lambda _content, **options: {
            "public_id": options["public_id"],
            "existing": False,
        }

        saved_name = self.storage.save(
            "documents/guide.pdf",
            ContentFile(b"document bytes"),
        )

        self.assertTrue(saved_name.startswith("documents/guide_"))
        self.assertTrue(saved_name.endswith(".pdf"))
        self.assertEqual(
            self.uploader.upload.call_args.kwargs["public_id"],
            saved_name,
        )
        self.assertFalse(self.uploader.upload.call_args.kwargs["overwrite"])
        self.assertTrue(
            all("\\" not in call.args[0] for call in self.api.resource.call_args_list)
        )

    def test_save_rejects_a_public_id_changed_by_cloudinary(self):
        self.api.resource.side_effect = self.NotFound
        self.uploader.upload.return_value = {"public_id": "unexpected.pdf"}

        with self.assertRaisesRegex(OSError, "public_id"):
            self.storage.save(
                "documents/guide.pdf",
                ContentFile(b"document bytes"),
            )

    def test_save_propagates_cloudinary_errors(self):
        self.api.resource.side_effect = self.NotFound
        error = RuntimeError("Cloudinary unavailable")
        self.uploader.upload.side_effect = error

        with self.assertRaisesRegex(RuntimeError, "Cloudinary unavailable"):
            self.storage.save(
                "documents/guide.pdf",
                ContentFile(b"document bytes"),
            )

    def test_exists_returns_false_only_for_not_found(self):
        self.api.resource.side_effect = self.NotFound
        self.assertFalse(self.storage.exists("documents/missing.txt"))

        self.api.resource.side_effect = RuntimeError("API unavailable")
        with self.assertRaisesRegex(RuntimeError, "API unavailable"):
            self.storage.exists("documents/guide.txt")

    def test_exists_normalizes_windows_separators_before_cloudinary_calls(self):
        self.api.resource.return_value = {"public_id": "documents/guide.pdf"}

        self.assertTrue(self.storage.exists(r"documents\guide.pdf"))

        self.api.resource.assert_called_once_with(
            "documents/guide.pdf",
            resource_type="raw",
            type="authenticated",
        )

    def test_size_returns_bytes_and_maps_missing_asset(self):
        self.api.resource.return_value = {"bytes": 42}
        self.assertEqual(self.storage.size("documents/guide.pdf"), 42)

        self.api.resource.side_effect = self.NotFound
        with self.assertRaises(FileNotFoundError):
            self.storage.size("documents/missing.pdf")

        self.api.resource.side_effect = RuntimeError("API unavailable")
        with self.assertRaisesRegex(RuntimeError, "API unavailable"):
            self.storage.size("documents/guide.pdf")

    def test_delete_uses_raw_resource_and_accepts_missing_asset(self):
        self.uploader.destroy.return_value = {"result": "ok"}
        self.storage.delete("documents/guide.pdf")
        self.uploader.destroy.assert_called_once_with(
            "documents/guide.pdf",
            resource_type="raw",
            type="authenticated",
            invalidate=True,
        )

        self.uploader.destroy.return_value = {"result": "not found"}
        self.storage.delete("documents/missing.pdf")

        self.uploader.destroy.side_effect = self.NotFound
        self.storage.delete("documents/missing.pdf")

    def test_delete_propagates_api_errors_and_rejects_unexpected_results(self):
        self.uploader.destroy.side_effect = RuntimeError("API unavailable")
        with self.assertRaisesRegex(RuntimeError, "API unavailable"):
            self.storage.delete("documents/guide.pdf")

        self.uploader.destroy.side_effect = None
        self.uploader.destroy.return_value = {"result": "denied"}
        with self.assertRaisesRegex(OSError, "could not delete"):
            self.storage.delete("documents/guide.pdf")

    @patch("documents.storage.time.time", return_value=1000)
    @patch("documents.storage.urlopen")
    def test_open_downloads_bytes_using_a_temporary_signed_url(
        self, urlopen, _time
    ):
        response = urlopen.return_value.__enter__.return_value
        response.read.side_effect = [b"document bytes", b""]
        original_spool = tempfile.SpooledTemporaryFile
        spooled_files = []

        def create_spool(*args, **kwargs):
            spooled_file = original_spool(*args, **kwargs)
            spooled_files.append(spooled_file)
            return spooled_file

        with patch(
            "documents.storage.tempfile.SpooledTemporaryFile",
            side_effect=create_spool,
        ):
            with self.storage.open("documents/guide.pdf") as stored_file:
                self.assertEqual(stored_file.name, "documents/guide.pdf")
                self.assertEqual(stored_file.read(), b"document bytes")

        self.assertTrue(spooled_files[0].closed)
        self.utils.private_download_url.assert_called_once_with(
            "documents/guide.pdf",
            None,
            resource_type="raw",
            type="authenticated",
            expires_at=1300,
            attachment=True,
            secure=True,
        )
        urlopen.assert_called_once_with(
            "https://api.cloudinary.com/test/raw/download?"
            "signature=signed&expires_at=1300",
            timeout=30,
        )

    @patch("documents.storage.urlopen")
    def test_open_maps_http_404_to_file_not_found(self, urlopen):
        urlopen.side_effect = HTTPError(
            "https://res.cloudinary.com/test/missing",
            404,
            "Not Found",
            None,
            None,
        )

        with self.assertRaises(FileNotFoundError):
            self.storage.open("documents/missing.pdf")

    @patch("documents.storage.urlopen")
    def test_open_propagates_non_not_found_errors_and_closes_temporary_file(
        self, urlopen
    ):
        urlopen.side_effect = HTTPError(
            "https://api.cloudinary.com/test/raw/download",
            503,
            "Service Unavailable",
            None,
            None,
        )
        original_spool = tempfile.SpooledTemporaryFile
        spooled_files = []

        def create_spool(*args, **kwargs):
            spooled_file = original_spool(*args, **kwargs)
            spooled_files.append(spooled_file)
            return spooled_file

        with patch(
            "documents.storage.tempfile.SpooledTemporaryFile",
            side_effect=create_spool,
        ):
            with self.assertRaises(HTTPError) as error:
                self.storage.open("documents/guide.pdf")

        self.assertEqual(error.exception.code, 503)
        self.assertTrue(spooled_files[0].closed)

    def test_open_rejects_non_binary_modes(self):
        with self.assertRaisesRegex(ValueError, "binary read mode"):
            self.storage.open("documents/guide.pdf", "r")

    @patch("documents.storage.time.time", return_value=1000)
    def test_url_builds_a_short_lived_authenticated_download_url(self, _time):
        self.assertEqual(
            self.storage.url("documents/guide.pdf"),
            "https://api.cloudinary.com/test/raw/download?"
            "signature=signed&expires_at=1300",
        )
        self.utils.private_download_url.assert_called_once_with(
            "documents/guide.pdf",
            None,
            resource_type="raw",
            type="authenticated",
            expires_at=1300,
            attachment=True,
            secure=True,
        )


class DocumentExtractionTests(SimpleTestCase):
    def test_extracts_txt_from_file_like_object(self):
        file = BytesIO("RAG supports café documents.\r\nSecond line.".encode("utf-8"))
        file.name = "notes.TXT"

        self.assertEqual(
            extract_text(file),
            "RAG supports café documents.\nSecond line.",
        )
        self.assertFalse(file.closed)

    def test_extracts_txt_with_unicode(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "notes.TXT"
            path.write_text("RAG supports café documents.", encoding="utf-8")
            self.assertEqual(extract_text(str(path)), "RAG supports café documents.")

    def test_extracts_docx_from_file_like_object(self):
        document = DocxDocument()
        document.add_paragraph("First paragraph.")
        document.add_paragraph("Second paragraph.")
        file = BytesIO()
        document.save(file)
        file.name = "notes.docx"

        self.assertEqual(
            extract_text(file),
            "First paragraph.\nSecond paragraph.",
        )
        self.assertFalse(file.closed)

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
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "document.pdf"
            path.write_bytes(b"PDF bytes")
            self.assertEqual(extract_text(str(path)), "Page one\nPage two")

    @patch("documents.services.PdfReader")
    def test_extracts_pdf_from_file_like_object(self, reader_class):
        page = type("Page", (), {"extract_text": lambda self: "PDF text"})()
        reader_class.return_value.pages = [page]
        file = BytesIO(b"PDF bytes")
        file.name = "document.pdf"

        self.assertEqual(extract_text(file), "PDF text")
        reader_class.assert_called_once_with(file)
        self.assertFalse(file.closed)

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
        file = BytesIO(b"broken PDF")
        file.name = "broken.pdf"
        with self.assertRaisesRegex(ValueError, "broken PDF"):
            extract_text(file)


class DocumentIngestionTests(SimpleTestCase):
    def setUp(self):
        self.file = BytesIO(b"document text")
        self.file.name = "documents/guide.txt"
        self.document_file = Mock(spec=["name", "open"])
        self.document_file.name = self.file.name
        self.document_file.open.return_value = self.file
        self.document = Mock()
        self.document.file = self.document_file

    @patch("documents.ingestion.generate_embedding", return_value=[0.1, 0.2])
    @patch("documents.ingestion.Chunk")
    def test_ingestion_reads_storage_file_and_closes_it(
        self, chunk_model, _generate_embedding
    ):
        from documents.ingestion import ingest_document

        chunk_model.side_effect = lambda **fields: SimpleNamespace(**fields)
        with patch("documents.ingestion.chunk_text", return_value=["document text"]):
            chunks = ingest_document(self.document)

        self.document_file.open.assert_called_once_with("rb")
        self.assertTrue(self.file.closed)
        self.assertEqual(chunks[0].content, "document text")
        self.assertEqual(self.document.status, "processed")
        self.assertEqual(
            [call.kwargs["update_fields"] for call in self.document.save.call_args_list],
            [["status"], ["status"]],
        )
        chunk_model.objects.filter.assert_called_once_with(document=self.document)
        chunk_model.objects.bulk_create.assert_called_once_with(chunks)

    @patch("documents.ingestion.Chunk")
    def test_ingestion_closes_file_and_marks_failed_when_extraction_fails(
        self, chunk_model
    ):
        from documents.ingestion import ingest_document

        with patch(
            "documents.ingestion.extract_text",
            side_effect=ValueError("broken document"),
        ):
            with self.assertRaisesRegex(ValueError, "broken document"):
                ingest_document(self.document)

        self.assertTrue(self.file.closed)
        self.assertEqual(self.document.status, "failed")
        self.assertEqual(
            [call.kwargs["update_fields"] for call in self.document.save.call_args_list],
            [["status"], ["status"]],
        )
        chunk_model.objects.filter.assert_not_called()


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
        self.user = get_user_model().objects.create_user(
            username="documents-test-user",
            password="Tundra!Amber-River-82",
        )
        self.client.force_login(self.user)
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
        self.assertContains(response, "Log out")
        self.assertNotContains(response, "Sign in")
        self.assertNotContains(response, "Login")
        self.assertNotContains(response, "Sign out")

    def test_document_api_lists_stored_status_and_metadata(self):
        document = Document.objects.create(
            title="Guide",
            file="documents/private-guide.txt",
            file_type="txt",
            status="processing",
        )
        response = self.client.get("/api/document/", HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]["id"], document.pk)
        self.assertEqual(response.data[0]["status"], "processing")
        self.assertEqual(response.data[0]["file_type"], "txt")
        self.assertIn("uploaded_at", response.data[0])
        self.assertNotIn("file", response.data[0])
        self.assertEqual(
            set(response.data[0]),
            {"id", "title", "file_type", "uploaded_at", "status"},
        )
        for sensitive_value in ("private-guide", "cloudinary", "download", "http"):
            self.assertNotIn(sensitive_value, response.content.decode().lower())

        detail_response = self.client.get(
            f"/api/document/{document.pk}/",
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(detail_response.status_code, 200)
        self.assertNotIn("file", detail_response.data)
        self.assertEqual(
            set(detail_response.data),
            {"id", "title", "file_type", "uploaded_at", "status"},
        )
        for sensitive_value in ("private-guide", "cloudinary", "download", "http"):
            self.assertNotIn(
                sensitive_value,
                detail_response.content.decode().lower(),
            )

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

    def test_authenticated_user_cannot_download_uploaded_media(self):
        private_file = Path(self.media_directory.name) / "documents" / "private.txt"
        private_file.parent.mkdir()
        private_file.write_text("private document contents", encoding="utf-8")
        Document.objects.create(
            title="Private document",
            file="documents/private.txt",
            file_type="txt",
        )

        response = self.client.get("/media/documents/private.txt")

        self.assertEqual(response.status_code, 404)
        self.assertNotIn("private document contents", response.content.decode())

    def test_document_admin_does_not_render_a_file_download_link(self):
        document = Document.objects.create(
            title="Private admin document",
            file="documents/admin-private.pdf",
            file_type="pdf",
        )
        staff_user = get_user_model().objects.create_superuser(
            username="documents-admin",
            email="documents-admin@example.com",
            password="Tundra!Amber-River-82",
        )
        admin_client = APIClient()
        admin_client.force_login(staff_user)

        response = admin_client.get(
            reverse("admin:documents_document_change", args=[document.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("admin-private.pdf", response.content.decode())
        self.assertNotIn("/media/documents/", response.content.decode())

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
        self.assertEqual(
            set(response.data),
            {"id", "title", "file_type", "uploaded_at", "status"},
        )
        self.assertNotIn("file", response.data)
        self.assertNotIn("Useful source text.", response.content.decode())
        self.assertNotIn("http", response.content.decode().lower())
        self.assertNotIn("guide.txt", response.content.decode().lower())
        self.assertEqual(Document.objects.get().status, "processed")

    @patch("documents.views.ingest_document")
    def test_upload_rejects_unsupported_file_extensions(self, ingest):
        response = self.client.post(
            "/api/document/",
            {
                "title": "Unsupported file",
                "file_type": "csv",
                "file": SimpleUploadedFile("records.csv", b"private content"),
            },
            format="multipart",
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Only PDF, TXT, and DOCX", str(response.data))
        self.assertFalse(Document.objects.exists())
        ingest.assert_not_called()

    @patch("documents.views.ingest_document")
    def test_upload_processing_failure_is_returned_and_persisted(self, ingest):
        private_url = "https://res.cloudinary.com/test/private?signature=secret"

        def fail(document):
            document.status = "failed"
            document.save(update_fields=["status"])
            raise ValueError(private_url)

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
        self.assertIn("processing failed", response.data["error"])
        self.assertNotIn(private_url, response.content.decode())
        self.assertNotIn("file", response.data["document"])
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
                    self.assertNotIn("file", response.data)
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
        csrf_client.force_login(self.user)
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
