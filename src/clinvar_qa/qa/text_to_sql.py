"""Generate SQL with the configured Ollama model."""

import os

from httpx import ReadTimeout, RequestError, Timeout
from ollama import Client, ResponseError
from pydantic import BaseModel, ValidationError

from clinvar_qa.config import QA_MODEL_NAME, QA_OLLAMA_HOST
from clinvar_qa.qa.prompts import SYSTEM_PROMPT


class SQLGenerationError(ValueError):
    """The model could not provide SQL for the question."""


class UnanswerableQuestionError(SQLGenerationError):
    """The model cannot answer the question with the available views."""


class SQLResponse(BaseModel):
    sql: str | None


def generate_sql(question: str) -> str:
    """Ask Ollama for a SQL candidate to pass to the query runner."""
    host = os.getenv("OLLAMA_HOST") or QA_OLLAMA_HOST
    client = Client(host=host, timeout=Timeout(240.0, connect=5.0))
    try:
        response = client.chat(
            model=QA_MODEL_NAME,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": question},
            ],
            format=SQLResponse.model_json_schema(),
            options={"temperature": 0},
        )
        sql = SQLResponse.model_validate_json(response.message.content or "").sql
    except ReadTimeout as error:
        raise SQLGenerationError("Ollama timed out while generating SQL. Try again.") from error
    except (ConnectionError, RequestError) as error:
        message = "Could not reach Ollama. Start Ollama and check OLLAMA_HOST."
        raise SQLGenerationError(message) from error
    except ResponseError as error:
        if error.status_code == 404:
            message = f"Model {QA_MODEL_NAME} is missing. Run ollama pull {QA_MODEL_NAME}."
            raise SQLGenerationError(message) from error
        raise SQLGenerationError(f"Ollama returned an error (HTTP {error.status_code}).") from error
    except ValidationError as error:
        raise SQLGenerationError("Ollama did not return a valid SQL response.") from error

    if not sql or not sql.strip():
        raise UnanswerableQuestionError("The available ClinVar views cannot answer this question.")
    return sql.strip()
