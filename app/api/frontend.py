"""Shows the chat web page at "/" by serving the files in frontend/dist (the built UI).

The API endpoints still work as before, because they are checked first."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles


def mount_frontend(app: FastAPI, directory: Path) -> bool:
    """Serve the folder at "/" if it contains an index.html. Returns False if it does not.

    That happens when the UI has not been built yet. The API then still works without it.
    Call this after the API routes are added, so they win over the files.
    """
    if not (directory / "index.html").is_file():
        return False
    app.mount("/", StaticFiles(directory=directory, html=True), name="ui")
    return True
