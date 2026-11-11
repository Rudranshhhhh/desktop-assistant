from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="JARVIS Local Assistant API", version="0.1.0")

# Local desktop development only. Tighten origins for packaged production builds.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "jarvis-backend",
        "stage": "day-1-scaffold",
    }

@app.get("/api/status")
async def status():
    return {
        "assistant": "JARVIS",
        "wake_word": "not-configured",
        "llm": "not-configured",
        "memory": "not-configured",
    }
