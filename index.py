import os
from app import create_app

app = create_app("production" if os.getenv("VERCEL") == "1" else None)
