"""Starts the web app. Run it with: uvicorn app.main:app --port 8000"""

import logging
from pathlib import Path

from fastapi import FastAPI

from app.api.frontend import mount_frontend
from app.api.routes import router
from app.config import get_settings

# Print log lines (including one line per LLM call) to the terminal.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

# The app itself, plus all the API endpoints from app/api/routes.py.
app = FastAPI(title="Document RAG Platform")
app.include_router(router)
# Serve the chat page at "/". This goes last so the API endpoints and /docs are checked first.
mount_frontend(app, Path(get_settings().frontend_dir))
