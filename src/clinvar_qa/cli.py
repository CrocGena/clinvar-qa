"""Ask questions about the loaded ClinVar data from the terminal."""

from typing import Annotated

import psycopg
import typer
from rich.console import Console
from rich.table import Column, Table
from rich.text import Text

from clinvar_qa.qa.questions import answer_question
from clinvar_qa.qa.safety import UnsafeSQLError

app = typer.Typer(no_args_is_help=True)


@app.callback()
def main() -> None:
    """Query ClinVar with Ollama and PostgreSQL."""


@app.command()
def ask(
    question: Annotated[str, typer.Argument(help="A question about the loaded ClinVar data.")],
) -> None:
    """Run a question as read-only SQL and display the result."""
    question = question.strip()
    if not question:
        raise typer.BadParameter("Enter a question.")

    try:
        sql, result = answer_question(question)
    except UnsafeSQLError as error:
        typer.echo(f"Query rejected: {error}", err=True)
        raise typer.Exit(1) from error
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    except psycopg.Error as error:
        detail = error.diag.message_primary or "Check PostgreSQL and DATABASE_URL_READONLY."
        typer.echo(f"Database query failed: {detail}", err=True)
        raise typer.Exit(1) from error

    console = Console()
    console.print("SQL template" if result.parameters else "Generated SQL", style="bold")
    console.print(Text(sql))
    if result.parameters:
        console.print(Text(f"Parameters: {', '.join(result.parameters)}"))
    if result.snapshot:
        snapshot = result.snapshot
        label = snapshot.release_id or f"ETL run {snapshot.run_id}"
        console.print(Text(f"Dataset {label} · SHA-256 {snapshot.file_sha256}"))
    elif result.etl_run_id is not None:
        console.print(Text(f"Dataset ETL run {result.etl_run_id}"))
    if not result.rows:
        console.print("No rows returned.")
        return

    table = Table(*(Column(header=Text(column)) for column in result.columns))
    for row in result.rows:
        table.add_row(*(Text("NULL" if value is None else str(value)) for value in row))
    console.print(table)


if __name__ == "__main__":
    app()
