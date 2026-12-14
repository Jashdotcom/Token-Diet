from functools import lru_cache
import os

from dotenv import load_dotenv
from openai import (
    APIConnectionError,
    APIError,
    AuthenticationError,
    OpenAI,
    RateLimitError,
)

load_dotenv()


@lru_cache(maxsize=1)
def get_client():
    api_key = os.getenv("LLM_API_KEY")
    if not api_key:
        raise RuntimeError("LLM_API_KEY is not configured.")
    return OpenAI(
        api_key=api_key,
        base_url=os.getenv("LLM_BASE_URL"),
        timeout=30.0,
        max_retries=2,
    )

def generate_answer(prompt):
    try:
        model = os.getenv("LLM_MODEL")
        if not model:
            raise RuntimeError("LLM_MODEL is not configured.")
        response = get_client().chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "user",
                    "content": prompt,
                }
            ],
        )
        if not response.choices or not response.choices[0].message.content:
            raise RuntimeError("LLM provider returned an empty answer.")
        return{
            "answer": response.choices[0].message.content,
            "usage": {
                "prompt_tokens": response.usage.prompt_tokens if response.usage else None,
                "completion_tokens": response.usage.completion_tokens if response.usage else None,
                "total_tokens": response.usage.total_tokens if response.usage else None,
            },
        }
    except AuthenticationError:
        raise RuntimeError(
            "LLM authentication failed. Checked your API key."
        )

    except RateLimitError:
        raise RuntimeError(
            "LLM rate limit exceeded. Please try again later."
        )

    except APIConnectionError:
        raise RuntimeError(
            "Could not connect to the LLM provider. Please try again later."
        )

    except APIError as error:
        raise RuntimeError(
            f"LLM API error: {error}"
        )

    except Exception as error:
        raise RuntimeError(
            f"Unexpected error while generating answer: {error}"
        )
    
