from app import AnalyticsRequestHandler
from backend.database import init_db
from backend.seed_data import seed_if_empty

init_db()
seed_if_empty()


class handler(AnalyticsRequestHandler):
    """Vercel Python Serverless Function entrypoint."""
    pass
