from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

app = typer.Typer(help="GeoLint spatial data validation tools.")


@app.callback()
def main() -> None:
    """GeoLint spatial data validation tools."""


@app.command()
def run(
    input_path: Annotated[
        Path,
        typer.Argument(
            exists=True,
            help="Path to the local delivery package to validate.",
        ),
    ],
    contract_path: Annotated[
        Path,
        typer.Option(
            "--contract",
            exists=True,
            dir_okay=False,
            help="Path to the validation contract YAML.",
        ),
    ],
    output_dir: Annotated[
        Path,
        typer.Option(
            "--output",
            file_okay=False,
            help="Directory where validation reports will be written.",
        ),
    ],
) -> None:
    """Validate a local delivery package.

    The validation engine will be implemented behind this command. Keeping the
    command contract stable now lets containers, CI, and documentation converge.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    typer.echo(
        "Validation engine is not implemented yet. "
        f"input={input_path} contract={contract_path} output={output_dir}"
    )
    raise typer.Exit(2)


cli = app


if __name__ == "__main__":
    app()
