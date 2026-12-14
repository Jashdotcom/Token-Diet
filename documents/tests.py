import tempfile
from pathlib import Path
from unittest.mock import patch

from docx import Document as DocxDocument
from django.test import SimpleTestCase, TestCase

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
