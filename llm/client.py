import os

from dotenv import load_dotenv
from openai import OpenAI, APIError, APIConnectionError, RateLimitError, AuthenticationError

load_dotenv()

client = OpenAI(
    api_key=os.getenv("LLM_API_KEY"),
    base_url=os.getenv("LLM_BASE_URL"),
    timeout=30.0,
    max_retries=2,
)

def generate_answer(prompt):
    try:
        response = client.chat.completions.create(
            model=os.getenv("LLM_MODEL"),
            messages=[
                {
                    "role": "user",
                    "content": prompt,
                }
            ],
        )
        return{
            "answer": response.choices[0].message.content,
            "usage":{
                "prompt_tokens": response.usage.prompt_tokens,
                "completion_tokens": response.usage.completion_tokens,
                "total_tokens": response.usage.total_tokens,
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
            "LLM rate limit exceeded. Please try again later."
        )

    except APIError as error:
        raise RuntimeError(
            f"LLM API error: {error}"
        )

    except Exception as error:
        raise RuntimeError(
            f"Unexpected error while generating answer: {error}"
        )
    
