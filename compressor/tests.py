from unittest.mock import patch

from django.test import SimpleTestCase

from compressor.filtering import filter_low_value_chunks
from compressor.pipeline import compress_context_detailed
from compressor.redundancy import remove_redundant_chunks
from compressor.token_counter import calculate_compression_metrics


class TokenMetricsTests(SimpleTestCase):
    def test_computes_context_token_metrics(self):
        metrics = calculate_compression_metrics("one two three four", "one two")
        self.assertEqual(metrics["original_tokens"], 4)
        self.assertEqual(metrics["compressed_tokens"], 2)
        self.assertEqual(metrics["tokens_saved"], 2)
        self.assertEqual(metrics["compression_ratio"], 0.5)
        self.assertEqual(metrics["reduction_percentage"], 50)

    def test_zero_context_is_safe(self):
        metrics = calculate_compression_metrics("", "")
        self.assertEqual(metrics["compression_ratio"], 0.0)
        self.assertEqual(metrics["reduction_percentage"], 0)

    def test_expanded_context_reports_negative_savings(self):
        metrics = calculate_compression_metrics("short", "a longer expanded context")
        self.assertLess(metrics["tokens_saved"], 0)
        self.assertLess(metrics["reduction_percentage"], 0)

    def test_empty_and_threshold_filtering(self):
        self.assertEqual(filter_low_value_chunks([], threshold=0), [])
        chunks = [
            {"chunk": "keep", "relevance_score": 0.5},
            {"chunk": "discard", "relevance_score": 0.49},
        ]
        self.assertEqual(
            filter_low_value_chunks(chunks, threshold=0.5),
            [chunks[0]],
        )


class RedundancyTests(SimpleTestCase):
    @patch(
        "compressor.redundancy.generate_embedding",
        side_effect=lambda text: {
            "duplicate one": [1.0, 0.0],
            "duplicate two": [0.99, 0.01],
            "different": [0.0, 1.0],
        }[text],
    )
    def test_removes_similar_content_but_keeps_unrelated_content(self, _embedding):
        results = [
            {"chunk": "duplicate one"},
            {"chunk": "duplicate two"},
            {"chunk": "different"},
        ]
        filtered = remove_redundant_chunks(results, similarity_threshold=0.9)
        self.assertEqual([item["chunk"] for item in filtered], ["duplicate one", "different"])

    def test_empty_results_and_invalid_threshold(self):
        self.assertEqual(remove_redundant_chunks([]), [])
        with self.assertRaises(ValueError):
            remove_redundant_chunks([], similarity_threshold=1.1)


class CompressionTimingTests(SimpleTestCase):
    @patch("compressor.pipeline.remove_redundant_chunks", side_effect=lambda rows, **kwargs: rows)
    @patch(
        "compressor.pipeline.filter_low_value_chunks",
        side_effect=lambda rows, threshold: rows,
    )
    @patch("compressor.pipeline.score_chunks", side_effect=lambda query, rows: rows)
    def test_returns_compression_stages_without_changing_results(
        self, _score, _filter, _remove
    ):
        results = [{"chunk": "content"}]
        compressed, timings = compress_context_detailed("question", results)
        self.assertEqual(compressed, results)
        self.assertGreaterEqual(timings["relevance_scoring_seconds"], 0)
        self.assertGreaterEqual(timings["low_relevance_filtering_seconds"], 0)
        self.assertGreaterEqual(timings["redundancy_removal_seconds"], 0)
        self.assertGreaterEqual(timings["compression_seconds"], 0)

    @patch("compressor.pipeline.remove_redundant_chunks", side_effect=lambda rows, **kwargs: rows)
    @patch(
        "compressor.pipeline.score_chunks",
        side_effect=lambda query, rows: [
            {**rows[0], "relevance_score": -1.2},
            {**rows[1], "relevance_score": -11.0},
        ],
    )
    def test_keeps_highest_scoring_chunk_when_threshold_drops_everything(
        self, _score, _remove
    ):
        retrieved = [{"chunk": "best match"}, {"chunk": "other match"}]
        with self.assertLogs("compressor.pipeline", level="WARNING") as logs:
            compressed, _timings = compress_context_detailed("question", retrieved)

        self.assertEqual(compressed, [{**retrieved[0], "relevance_score": -1.2}])
        self.assertIn("removed all 2 scored chunks", logs.output[0])

    @patch("compressor.pipeline.score_chunks", side_effect=RuntimeError("model unavailable"))
    def test_logs_and_propagates_compression_errors(self, _score):
        with self.assertLogs("compressor.pipeline", level="ERROR") as logs:
            with self.assertRaisesMessage(RuntimeError, "model unavailable"):
                compress_context_detailed("question", [{"chunk": "content"}])

        self.assertIn("Context compression failed", logs.output[0])
