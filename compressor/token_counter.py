def count_tokens(text):
    """Return a consistent whitespace-token estimate (not a model tokenizer count)."""
    if not text:
        return 0

    return len(text.split())

def calculate_compression_metrics(original_text, compressed_text):
    original_tokens = count_tokens(original_text)
    compressed_tokens = count_tokens(compressed_text)

    tokens_saved = original_tokens - compressed_tokens

    if original_tokens > 0:
        compression_ratio = compressed_tokens/original_tokens
        reduction_percentage = (
            tokens_saved/original_tokens
        )*100
    else:
        compression_ratio = 0.0
        reduction_percentage = 0

    return{
        "original_tokens": original_tokens,
        "compressed_tokens": compressed_tokens,
        "tokens_saved": tokens_saved,
        "compression_ratio": compression_ratio,
        "reduction_percentage": reduction_percentage
    }