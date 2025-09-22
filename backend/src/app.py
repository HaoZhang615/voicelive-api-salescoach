# ---------------------------------------------------------------------------------------------
#  Copyright (c) Microsoft Corporation. All rights reserved.
#  Licensed under the MIT License. See LICENSE in the project root for license information.
# --------------------------------------------------------------------------------------------

"""FastAPI application for Voice Live API Sales Coach.

This module provides the main FastAPI application with HTTP endpoints and WebSocket
support for real-time voice communication, scenario management, and performance analysis.
"""

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse

from src.config import config
from src.services.analyzers import ConversationAnalyzer, PronunciationAssessor
from src.services.managers import AgentManager, ScenarioManager
from src.services.websocket_handler import VoiceProxyHandler

# Constants for API endpoints and file paths
# In container the code lives at /app/src, so static files are at /app/static.
STATIC_DIR = Path(__file__).parent.parent / "static"
INDEX_FILE = "index.html"
AUDIO_PROCESSOR_FILE = "audio-processor.js"

API_CONFIG_ENDPOINT = "/api/config"
API_SCENARIOS_ENDPOINT = "/api/scenarios"
API_ANALYZE_ENDPOINT = "/api/analyze"
API_GRAPH_SCENARIO_ENDPOINT = "/api/scenarios/graph"
WEBSOCKET_ENDPOINT = "/ws/voice"

SCENARIO_NOT_FOUND = "Scenario not found"

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Create FastAPI app
app = FastAPI(title="Voice Live Demo (FastAPI)")

# Initialize managers and analyzers (reuse existing implementations)
scenario_manager = ScenarioManager()
agent_manager = AgentManager()
conversation_analyzer = ConversationAnalyzer()
pronunciation_assessor = PronunciationAssessor()
voice_proxy_handler = VoiceProxyHandler(agent_manager)


@app.get("/")
async def index():
    """Serve the main application page (index.html) from the project's static folder."""
    index_path = STATIC_DIR / INDEX_FILE
    if not index_path.exists():
        logger.error("Index file not found at %s", index_path)
        raise HTTPException(status_code=500, detail="Index file not found")
    return FileResponse(index_path)


@app.get(API_CONFIG_ENDPOINT)
async def get_config() -> Dict[str, Any]:
    """Return a small configuration payload compatible with the frontend."""
    ws_endpoint = config.get("ws_proxy_url", WEBSOCKET_ENDPOINT)
    return {"proxy_enabled": True, "ws_endpoint": ws_endpoint}


@app.get(API_SCENARIOS_ENDPOINT)
async def get_scenarios() -> List[Dict[str, Any]]:
    """Return the list of available scenarios."""
    return scenario_manager.list_scenarios()


@app.get(f"{API_SCENARIOS_ENDPOINT}/{{scenario_id}}")
async def get_scenario(scenario_id: str) -> Dict[str, Any]:
    """Return a specific scenario by id or 404 with an error JSON if it does not exist."""
    scenario = scenario_manager.get_scenario(scenario_id)
    if scenario:
        return scenario
    return JSONResponse(status_code=404, content={"error": SCENARIO_NOT_FOUND})


@app.get(f"/{AUDIO_PROCESSOR_FILE}")
async def audio_processor():
    """Serve the audio-processor JavaScript file from the static directory."""
    file_path = STATIC_DIR / AUDIO_PROCESSOR_FILE
    if not file_path.exists():
        logger.error("Audio processor file not found at %s", file_path)
        raise HTTPException(status_code=404, detail="Audio processor not found")
    return FileResponse(file_path)


@app.post("/api/agents/create")
async def create_agent(request: Request):
    """Create a new agent for a scenario."""
    data = await request.json()
    scenario_id = data.get("scenario_id")

    if not scenario_id:
        return JSONResponse(status_code=400, content={"error": "scenario_id is required"})

    scenario = scenario_manager.get_scenario(scenario_id)

    if not scenario:
        # If the client posted the placeholder 'graph-api', try to generate it on-demand
        if scenario_id == "graph-api":
            try:
                docker_canned_file = Path("/app/data/graph-api-canned.json")
                dev_canned_file = Path(__file__).parent.parent.parent / "data" / "graph-api-canned.json"
                canned_file = docker_canned_file if docker_canned_file.exists() else dev_canned_file

                if not canned_file.exists():
                    logger.warning("Canned Graph API file not found at %s", canned_file)
                    graph_data = {"value": []}
                else:
                    with open(canned_file, encoding="utf-8") as f:
                        graph_data = json.load(f)

                generated = scenario_manager.generate_scenario_from_graph(graph_data)
                scenario = generated
                scenario_id = generated.get("id", scenario_id)
                logger.info("On-demand generated graph scenario: %s", scenario_id)
            except Exception as e:
                logger.error("Failed to generate graph scenario on-demand: %s", e)

    if not scenario:
        logger.error(
            "Scenario not found: %s. Available scenarios: %s + generated: %s",
            scenario_id,
            list(scenario_manager.scenarios.keys()),
            list(scenario_manager.generated_scenarios.keys()),
        )
        return JSONResponse(status_code=404, content={"error": "Scenario not found"})

    try:
        agent_id = agent_manager.create_agent(scenario_id, scenario)
        return {"agent_id": agent_id, "scenario_id": scenario_id}
    except Exception as e:
        logger.error("Failed to create agent: %s", e)
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.delete("/api/agents/{agent_id}")
async def delete_agent(agent_id: str):
    """Delete an agent."""
    try:
        agent_manager.delete_agent(agent_id)
        return {"success": True}
    except Exception as e:
        logger.error("Failed to delete agent: %s", e)
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.post(API_ANALYZE_ENDPOINT)
async def analyze_conversation(request: Request):
    """Analyze a conversation for performance assessment."""
    data = await request.json()
    scenario_id = data.get("scenario_id")
    transcript = data.get("transcript")
    audio_data = data.get("audio_data", [])
    reference_text = data.get("reference_text")

    _log_analyze_request(scenario_id, transcript, reference_text)

    if not scenario_id or not transcript:
        return JSONResponse(status_code=400, content={"error": "scenario_id and transcript are required"})

    result = await _perform_conversation_analysis(scenario_id, transcript, audio_data, reference_text)
    return result


def _log_analyze_request(scenario_id: str, transcript: str, reference_text: str):
    """Log information about the analyze request."""
    logger.info(
        "Analyze request - scenario: %s, transcript length: %s, reference_text length: %s",
        scenario_id,
        len(transcript or ""),
        len(reference_text or ""),
    )


async def _perform_conversation_analysis(
    scenario_id: str,
    transcript: str,
    audio_data: list,
    reference_text: str,
):
    """Perform the actual conversation analysis using async concurrency."""
    try:
        tasks = [
            conversation_analyzer.analyze_conversation(scenario_id, transcript),
            pronunciation_assessor.assess_pronunciation(audio_data, reference_text),
        ]

        ai_assessment, pronunciation = await asyncio.gather(*tasks, return_exceptions=True)

        if isinstance(ai_assessment, Exception):
            logger.error("AI assessment failed: %s", ai_assessment)
            ai_assessment = None

        if isinstance(pronunciation, Exception):
            logger.error("Pronunciation assessment failed: %s", pronunciation)
            pronunciation = None

        return {"ai_assessment": ai_assessment, "pronunciation_assessment": pronunciation}

    except Exception as e:
        logger.error("Failed to perform conversation analysis: %s", e)
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.post(API_GRAPH_SCENARIO_ENDPOINT)
async def generate_graph_scenario():
    """Generate a scenario based on Graph API data."""

    # Simulate API delay without blocking the event loop
    await asyncio.sleep(2)

    try:
        docker_canned_file = Path("/app/data/graph-api-canned.json")
        dev_canned_file = Path(__file__).parent.parent.parent / "data" / "graph-api-canned.json"

        canned_file = docker_canned_file if docker_canned_file.exists() else dev_canned_file

        if not canned_file.exists():
            logger.error("Canned Graph API file not found at %s", canned_file)
            graph_data = {"value": []}
        else:
            with open(canned_file, encoding="utf-8") as f:
                graph_data = json.load(f)

        scenario = scenario_manager.generate_scenario_from_graph(graph_data)

        return scenario
    except Exception as e:
        logger.error("Failed to generate Graph scenario: %s", e)
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.websocket(WEBSOCKET_ENDPOINT)
async def voice_proxy(websocket: WebSocket):
    """WebSocket endpoint for voice proxy (ASGI).

    This runs in the same FastAPI application so the deployment can be a single
    ASGI process if preferred.
    """
    await websocket.accept()
    logger.info("New WebSocket connection (FastAPI)")
    try:
        await voice_proxy_handler.handle_connection(websocket)
    except WebSocketDisconnect:
        logger.info("Client disconnected")
    except Exception as e:
        logger.error("WebSocket proxy error: %s", e)
        try:
            await websocket.send_json({"type": "error", "error": {"message": str(e)}})
        except Exception:
            pass
    finally:
        try:
            await websocket.close()
        except Exception:
            pass


@app.get("/js/{path:path}")
async def serve_js(path: str):
    file_path = STATIC_DIR / "js" / path
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(file_path)


@app.get("/assets/{path:path}")
async def serve_assets(path: str):
    file_path = STATIC_DIR / "assets" / path
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(file_path)


@app.middleware("http")
async def log_incoming_requests(request: Request, call_next):
    try:
        body = await request.body()
        body_snippet = body[:1024].decode(errors="replace") if body else ""
    except Exception:
        body_snippet = "<unreadable>"

    logger.info("Incoming request: %s %s body=%s", request.method, request.url.path, body_snippet)

    response = await call_next(request)
    logger.info("Response: %s %s -> %s", request.method, request.url.path, response.status_code)
    return response


def main():
    """Run the FastAPI app with uvicorn when executed directly."""
    host = config.get("host", "127.0.0.1")
    port = int(config.get("port", 8000))
    debug_mode = os.getenv("DEBUG", "false").lower() == "true"

    # Import here to keep uvicorn optional at import time
    import uvicorn

    uvicorn.run(app, host=host, port=port, reload=debug_mode)


if __name__ == "__main__":
    main()
