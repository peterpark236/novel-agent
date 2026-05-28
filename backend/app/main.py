from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.routes import router as story_router

app = FastAPI(title="novel-agent")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(story_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
