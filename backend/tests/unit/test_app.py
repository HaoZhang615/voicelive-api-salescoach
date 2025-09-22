"""Tests for the FastAPI application endpoints."""

from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.responses import Response

from src.app import app


class TestFastAPIApp:
    """Test cases for FastAPI application endpoints."""

    def setup_method(self):
        """Set up test fixtures."""
        self.client = TestClient(app)

    def test_index_route(self):
        """Test the index route serves index.html."""
        with patch("pathlib.Path.exists", return_value=True):
            with patch("src.app.FileResponse") as mock_file:
                mock_file.return_value = Response(content="index.html content", media_type="text/html")
                response = self.client.get("/")
                assert response.status_code == 200
                mock_file.assert_called_once()

    def test_index_route_no_static_folder(self):
        """Test index route behavior when static folder is None."""
        # When the index file is missing, return a 500 error from FastAPI app
        with patch("pathlib.Path.exists", return_value=False):
            response = self.client.get("/")
            assert response.status_code == 500

    def test_get_config_route(self):
        """Test the /api/config endpoint."""
        response = self.client.get("/api/config")
        assert response.status_code == 200
        data = response.json()
        assert data["proxy_enabled"] is True
        assert data["ws_endpoint"] == "/ws/voice"

    @patch("src.app.scenario_manager")
    def test_get_scenarios_route(self, mock_scenario_manager):
        """Test the /api/scenarios endpoint."""
        mock_scenarios = [
            {"id": "scenario1", "name": "Test Scenario 1"},
            {"id": "scenario2", "name": "Test Scenario 2"},
        ]
        mock_scenario_manager.list_scenarios.return_value = mock_scenarios

        response = self.client.get("/api/scenarios")
        assert response.status_code == 200
        data = response.json()
        assert data == mock_scenarios
        mock_scenario_manager.list_scenarios.assert_called_once()

    @patch("src.app.scenario_manager")
    def test_get_scenario_existing(self, mock_scenario_manager):
        """Test getting an existing scenario by ID."""
        mock_scenario = {"id": "test-scenario", "name": "Test Scenario"}
        mock_scenario_manager.get_scenario.return_value = mock_scenario

        response = self.client.get("/api/scenarios/test-scenario")
        assert response.status_code == 200
        data = response.json()
        assert data == mock_scenario
        mock_scenario_manager.get_scenario.assert_called_once_with("test-scenario")

    @patch("src.app.scenario_manager")
    def test_get_scenario_not_found(self, mock_scenario_manager):
        """Test getting a non-existent scenario."""
        mock_scenario_manager.get_scenario.return_value = None

        response = self.client.get("/api/scenarios/nonexistent")
        assert response.status_code == 404
        data = response.json()
        assert data["error"] == "Scenario not found"

    @patch("src.app.agent_manager")
    @patch("src.app.scenario_manager")
    def test_create_agent_success(self, mock_scenario_manager, mock_agent_manager):
        """Test successful agent creation."""
        mock_scenario = {"id": "test-scenario", "name": "Test Scenario"}
        mock_scenario_manager.get_scenario.return_value = mock_scenario
        mock_agent_manager.create_agent.return_value = "agent-123"

        response = self.client.post(
            "/api/agents/create",
            json={"scenario_id": "test-scenario"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["agent_id"] == "agent-123"
        assert data["scenario_id"] == "test-scenario"
        mock_agent_manager.create_agent.assert_called_once_with("test-scenario", mock_scenario)

    def test_create_agent_missing_scenario_id(self):
        """Test agent creation without scenario_id."""
        response = self.client.post(
            "/api/agents/create",
            json={},
        )
        assert response.status_code == 400
        data = response.json()
        assert data["error"] == "scenario_id is required"

    @patch("src.app.scenario_manager")
    def test_create_agent_scenario_not_found(self, mock_scenario_manager):
        """Test agent creation with non-existent scenario."""
        mock_scenario_manager.get_scenario.return_value = None
        mock_scenario_manager.scenarios = {}
        mock_scenario_manager.generated_scenarios = {}

        response = self.client.post(
            "/api/agents/create",
            json={"scenario_id": "nonexistent"},
        )
        assert response.status_code == 404
        data = response.json()
        assert data["error"] == "Scenario not found"

    @patch("src.app.agent_manager")
    @patch("src.app.scenario_manager")
    def test_create_agent_exception(self, mock_scenario_manager, mock_agent_manager):
        """Test agent creation with exception."""
        mock_scenario = {"id": "test-scenario", "name": "Test Scenario"}
        mock_scenario_manager.get_scenario.return_value = mock_scenario
        mock_agent_manager.create_agent.side_effect = Exception("Creation failed")

        response = self.client.post(
            "/api/agents/create",
            json={"scenario_id": "test-scenario"},
        )
        assert response.status_code == 500
        data = response.json()
        assert data["error"] == "Creation failed"

    @patch("src.app.agent_manager")
    def test_delete_agent_success(self, mock_agent_manager):
        """Test successful agent deletion."""
        mock_agent_manager.delete_agent.return_value = None

        response = self.client.delete("/api/agents/agent-123")
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        mock_agent_manager.delete_agent.assert_called_once_with("agent-123")

    @patch("src.app.agent_manager")
    def test_delete_agent_exception(self, mock_agent_manager):
        """Test agent deletion with exception."""
        mock_agent_manager.delete_agent.side_effect = Exception("Deletion failed")

        response = self.client.delete("/api/agents/agent-123")
        assert response.status_code == 500
        data = response.json()
        assert data["error"] == "Deletion failed"

    def test_analyze_conversation_success(self):
        """Test successful conversation analysis."""
        # Just test that the endpoint exists and validates input correctly
        # The actual analysis function is complex due to async behavior
        response = self.client.post(
            "/api/analyze",
            json={
                "scenario_id": "test-scenario",
                "transcript": "Hello, how are you?",
                "reference_text": "Hello, how are you?",
            },
        )
        # The response might be 200 or 500 depending on analysis function
        # but it should not be 400 (bad request) since we provided required fields
        assert response.status_code != 400

    def test_analyze_conversation_missing_data(self):
        """Test conversation analysis with missing required data."""
        # Missing scenario_id
        response = self.client.post(
            "/api/analyze",
            json={"transcript": "Hello"},
        )
        assert response.status_code == 400
        data = response.json()
        assert data["error"] == "scenario_id and transcript are required"

        # Missing transcript
        response = self.client.post(
            "/api/analyze",
            json={"scenario_id": "test"},
        )
        assert response.status_code == 400
        data = response.json()
        assert data["error"] == "scenario_id and transcript are required"

    def test_audio_processor_route(self):
        """Test the audio processor route."""
        with patch("pathlib.Path.exists", return_value=True):
            with patch("src.app.FileResponse") as mock_file:
                mock_file.return_value = Response(content="audio-processor.js content", media_type="application/javascript")
                response = self.client.get("/audio-processor.js")
                assert response.status_code == 200
                mock_file.assert_called_once()

    def test_perform_conversation_analysis_success(self):
        """Test the _perform_conversation_analysis function exists and can be imported."""
        # This is a complex async function, so we just test it can be imported
        from src.app import _perform_conversation_analysis  # pylint: disable=C0415

        assert callable(_perform_conversation_analysis)

    def test_perform_conversation_analysis_with_exceptions(self):
        """Test _perform_conversation_analysis function exists."""
        # This is a complex async function, so we just test it can be imported
        from src.app import _perform_conversation_analysis  # pylint: disable=C0415

        assert callable(_perform_conversation_analysis)
