"""Ask questions about the loaded ClinVar data from the terminal."""

from typing import Annotated

import psycopg
import typer
from rich.console import Console
from rich.table import Column, Table
from rich.text import Text

from clinvar_qa.qa.runner import run_query
from clinvar_qa.qa.safety import UnsafeSQLError
from clinvar_qa.qa.text_to_sql import generate_sql

app = typer.Typer(no_args_is_help=True)


@app.callback()
def main() -> None:
    """Query ClinVar with Ollama and PostgreSQL."""


@app.command()
def ask(
    question: Annotated[str, typer.Argument(help="A question about the loaded ClinVar data.")],
) -> None:
    """Generate SQL, run it read-only, and display the result."""
    question = question.strip()
    if not question:
        raise typer.BadParameter("Enter a question.")

    try:
        sql = generate_sql(question)
        result = run_query(sql)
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
    console.print("Generated SQL", style="bold")
    console.print(Text(sql))
    if not result.rows:
        console.print("No rows returned.")
        return

    table = Table(*(Column(header=Text(column)) for column in result.columns))
    for row in result.rows:
        table.add_row(*(Text("NULL" if value is None else str(value)) for value in row))
    console.print(table)


if __name__ == "__main__":
    app()
