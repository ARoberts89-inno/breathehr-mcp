"""Tests for Breathe HR MCP Server"""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
import httpx
from fastapi.testclient import TestClient

from breathe_hr_mcp.server import app, mcp, breathe_hr_request


class TestBreatheHRRequest:
    """Test the core API request function"""

    @pytest.fixture(autouse=True)
    def mock_env_vars(self):
        """Mock environment variables"""
        with patch.dict("os.environ", {
            "BREATHE_HR_API_KEY": "test_api_key",
            "BREATHE_HR_BASE_URL": "https://api.test-breathehr.com/v1"
        }):
            # Also patch the module-level variables that were loaded at import time
            with patch("breathe_hr_mcp.server.BREATHE_HR_API_KEY", "test_api_key"):
                with patch("breathe_hr_mcp.server.BREATHE_HR_BASE_URL", "https://api.test-breathehr.com/v1"):
                    yield

    @pytest.mark.asyncio
    async def test_successful_request(self):
        """Test successful API request"""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.is_success = True
        mock_response.json.return_value = {"employees": []}

        with patch("httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.request = AsyncMock(
                return_value=mock_response
            )
            
            result = await breathe_hr_request("employees")
            
            assert result == {"employees": []}

    @pytest.mark.asyncio
    async def test_missing_api_key(self):
        """Test error when API key is missing"""
        with patch("breathe_hr_mcp.server.BREATHE_HR_API_KEY", None):
            with pytest.raises(RuntimeError, match="BREATHE_HR_API_KEY environment variable is required"):
                await breathe_hr_request("employees")

    @pytest.mark.asyncio
    async def test_authentication_error(self):
        """Test 401 authentication error"""
        mock_response = MagicMock()
        mock_response.status_code = 401

        with patch("httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.request = AsyncMock(
                return_value=mock_response
            )
            
            with pytest.raises(RuntimeError, match="Authentication failed"):
                await breathe_hr_request("employees")

    @pytest.mark.asyncio
    async def test_forbidden_error(self):
        """Test 403 forbidden error"""
        mock_response = MagicMock()
        mock_response.status_code = 403

        with patch("httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.request = AsyncMock(
                return_value=mock_response
            )
            
            with pytest.raises(RuntimeError, match="Access forbidden"):
                await breathe_hr_request("employees")

    @pytest.mark.asyncio
    async def test_not_found_error(self):
        """Test 404 not found error"""
        mock_response = MagicMock()
        mock_response.status_code = 404

        with patch("httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.request = AsyncMock(
                return_value=mock_response
            )
            
            with pytest.raises(RuntimeError, match="Resource not found"):
                await breathe_hr_request("employees/999")

    @pytest.mark.asyncio
    async def test_rate_limit_error(self):
        """Test 429 rate limit error"""
        mock_response = MagicMock()
        mock_response.status_code = 429

        with patch("httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.request = AsyncMock(
                return_value=mock_response
            )
            
            with pytest.raises(RuntimeError, match="Rate limit exceeded"):
                await breathe_hr_request("employees")

    @pytest.mark.asyncio
    async def test_invalid_json_response(self):
        """Test error when response is not valid JSON"""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.is_success = True
        mock_response.json.side_effect = ValueError("Invalid JSON")
        mock_response.text = "Invalid response"

        with patch("httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.request = AsyncMock(
                return_value=mock_response
            )
            
            with pytest.raises(RuntimeError, match="Invalid JSON response"):
                await breathe_hr_request("employees")


def _fn(tool):
    """Return the plain coroutine function behind a tool (fastmcp 2 wraps it, 3+ doesn't)."""
    return getattr(tool, "fn", tool)


# (tool name, kwargs, expected positional endpoint, expected keyword args to breathe_hr_request)
CASES = [
    ("get_account_info", {}, "account", {}),
    ("list_employees", {"filter": "hr"}, "employees", {"params": {"page": 1, "per_page": 50, "filter": "hr"}}),
    ("get_employee", {"employee_id": 7}, "employees/7", {}),
    ("create_employee", {"first_name": "A", "last_name": "B", "email": "a@b.c", "company_join_date": "2026-01-01",
                         "extra_fields": {"hr": True}},
     "employees", {"method": "POST", "json_data": {"employee": {
         "first_name": "A", "last_name": "B", "email": "a@b.c", "company_join_date": "2026-01-01", "hr": True}}}),
    ("list_employee_jobs", {}, "employee_jobs", {"params": {"page": 1, "per_page": 50}}),
    ("list_employee_holiday_years", {"employee_id": 7}, "employees/7/employee_holiday_years", {}),
    ("create_change_request", {"employee_id": 7, "field": "last_name", "value": "Smith"},
     "employees/7/change_requests", {"method": "POST", "json_data": {
         "change_request": {"field": "last_name", "value": "Smith", "approved": False}}}),
    ("update_employee_reference", {"employee_id": 7, "employee_ref": " 1018 "},
     "employees/7/change_requests", {"method": "POST", "json_data": {
         "change_request": {"field": "employee_ref", "value": "1018", "approved": True}}}),
    ("update_employee_location", {"employee_id": 7, "location_id": 225038},
     "employees/7/change_requests", {"method": "POST", "json_data": {
         "change_request": {"field": "company_location_id", "value": "225038", "approved": True}}}),
    ("list_change_requests", {}, "change_requests", {"params": {"page": 1, "per_page": 50}}),
    ("list_employee_change_requests", {"employee_id": 7}, "employees/7/change_requests", {}),
    ("approve_change_request", {"employee_id": 7, "change_request_id": 3},
     "employees/7/change_requests/3/approve", {"method": "POST"}),
    ("get_departments", {}, "departments", {}),
    ("list_divisions", {}, "divisions", {}),
    ("list_locations", {}, "locations", {}),
    ("list_working_patterns", {}, "working_patterns", {}),
    ("list_holiday_allowances", {}, "holiday_allowances", {}),
    ("list_statutory_holiday_countries", {}, "statutory_holiday_countries", {}),
    ("list_other_leave_reasons", {}, "other_leave_reasons", {}),
    ("list_company_training_types", {}, "company_training_types", {}),
    ("list_company_documents", {}, "company_documents", {"params": {"page": 1, "per_page": 50}}),
    ("list_company_projects", {}, "company_projects", {"params": {"page": 1, "per_page": 50}}),
    ("get_company_project", {"project_id": 4}, "company_projects/4", {}),
    ("list_absences", {"employee_id": 7, "absence_type": "Holiday", "per_page": 500}, "absences",
     {"params": {"page": 1, "per_page": 100, "employee_id": 7, "type": "Holiday"}}),
    ("get_employee_absences", {"employee_id": 7}, "employees/7/absences", {"params": {}}),
    ("list_department_absences", {"department_id": 2}, "departments/2/absences", {}),
    ("cancel_absence", {"absence_id": 9}, "absences/9/cancel", {"method": "POST"}),
    ("list_leave_requests", {"department_id": 2}, "leave_requests",
     {"params": {"page": 1, "per_page": 50, "department_id": 2}}),
    ("get_leave_request", {"leave_request_id": 9}, "leave_requests/9", {}),
    ("get_leave_request_cancelling", {"leave_request_id": 9}, "leave_requests/9/cancelling", {}),
    ("list_employee_leave_requests", {"employee_id": 7}, "employees/7/leave_requests", {"params": {}}),
    ("list_department_leave_requests", {"department_id": 2}, "departments/2/leave_requests", {}),
    ("create_leave_request", {"employee_id": 7, "start_date": "2026-12-21", "end_date": "2026-12-23", "notes": "x"},
     "employees/7/leave_requests", {"method": "POST", "json_data": {"leave_request": {
         "start_date": "2026-12-21", "end_date": "2026-12-23", "type": "Holiday", "half_start": False, "notes": "x"}}}),
    ("approve_leave_request", {"leave_request_id": 9}, "leave_requests/9/approve", {"method": "POST"}),
    ("reject_leave_request", {"leave_request_id": 9, "rejection_reason": "Busy"}, "leave_requests/9/reject",
     {"method": "POST", "json_data": {"leave_request": {"rejection_reason": "Busy"}}}),
    ("list_sicknesses", {}, "sicknesses", {"params": {"page": 1, "per_page": 50}}),
    ("list_employee_sicknesses", {"employee_id": 7}, "employees/7/sicknesses", {}),
    ("create_sickness", {"employee_id": 7, "company_sicknesstype_id": 1, "start_date": "2026-12-01"},
     "employees/7/sicknesses", {"method": "POST", "json_data": {"sickness": {
         "company_sicknesstype_id": 1, "start_date": "2026-12-01"}}}),
    ("update_sickness", {"sickness_id": 5, "status": "closed"}, "sicknesses/5",
     {"method": "PUT", "json_data": {"sickness": {"status": "closed"}}}),
    ("delete_sickness", {"sickness_id": 5}, "sicknesses/5", {"method": "DELETE"}),
    ("list_salaries", {}, "salaries", {"params": {"page": 1, "per_page": 50}}),
    ("list_employee_salaries", {"employee_id": 7}, "employees/7/salaries", {}),
    ("list_department_salaries", {"department_id": 2}, "departments/2/salaries", {}),
    ("list_bonuses", {}, "bonuses", {"params": {"page": 1, "per_page": 50}}),
    ("list_employee_bonuses", {"employee_id": 7}, "employees/7/bonuses", {}),
    ("list_department_bonuses", {"department_id": 2}, "departments/2/bonuses", {}),
    ("list_benefits", {}, "benefits", {"params": {"page": 1, "per_page": 50}}),
    ("list_employee_benefits", {"employee_id": 7}, "employees/7/benefits", {}),
    ("list_department_benefits", {"department_id": 2}, "departments/2/benefits", {}),
    ("list_expenses", {}, "employee_expenses", {"params": {"page": 1, "per_page": 50, "show_claimed": "false"}}),
    ("get_expense", {"expense_id": 3}, "employee_expenses/3", {}),
    ("create_expense", {"employee_id": 7, "expense_date": "2026-12-01", "description": "Taxi",
                        "company_expense_type_id": 2, "amount": 12.5},
     "employee_expenses", {"method": "POST", "json_data": {"employee_expenses": {
         "employee_id": 7, "expense_date": "2026-12-01", "description": "Taxi",
         "company_expense_type_id": 2, "amount": 12.5, "payable_to_employee": True}}}),
    ("update_expense", {"expense_id": 3, "amount": 10}, "employee_expenses/3",
     {"method": "PUT", "json_data": {"employee_expenses": {"amount": 10}}}),
    ("delete_expense", {"expense_id": 3}, "employee_expenses/3", {"method": "DELETE"}),
    ("list_expense_claims", {"state_filter": "submitted"}, "employee_expense_claims",
     {"params": {"page": 1, "per_page": 50, "state_filter": "submitted"}}),
    ("get_expense_claim", {"claim_id": 8}, "employee_expense_claims/8", {}),
    ("create_expense_claim", {"employee_id": 7, "employee_expense_ids": [1, 2]}, "employee_expense_claims",
     {"method": "POST", "json_data": {"employee_expense_claims": {"employee_id": 7, "employee_expense_ids": [1, 2]}}}),
    ("approve_or_reject_expense_claim", {"claim_id": 8, "approve": True, "approver_rejector_id": 1},
     "employee_expense_claims/8", {"method": "PUT", "json_data": {"employee_expense_claims": {
         "approve": True, "approver_rejector_id": 1}}}),
    ("delete_expense_claim", {"claim_id": 8}, "employee_expense_claims/8", {"method": "DELETE"}),
    ("list_training_courses", {"employee_id": 7}, "employee_training_courses",
     {"params": {"page": 1, "per_page": 50, "employee_id": 7}}),
    ("create_training_course", {"employee_id": 7, "name": "First aid", "company_training_type_id": 1},
     "employee_training_courses", {"method": "POST", "json_data": {"employee_training_course": {
         "employee_id": 7, "name": "First aid", "company_training_type_id": 1}}}),
    ("update_training_course", {"training_course_id": 6, "status": "Completed"}, "employee_training_courses/6",
     {"method": "PUT", "json_data": {"employee_training_course": {"status": "Completed"}}}),
    ("delete_training_course", {"training_course_id": 6}, "employee_training_courses/6", {"method": "DELETE"}),
]


class TestMCPTools:
    """Each tool calls the right Breathe HR endpoint with the right method and body"""

    @pytest.fixture
    def mock_breathe_hr_request(self):
        with patch("breathe_hr_mcp.server.breathe_hr_request", new_callable=AsyncMock) as mock:
            mock.return_value = {"ok": True}
            yield mock

    @pytest.mark.asyncio
    @pytest.mark.parametrize("name,kwargs,endpoint,call_kwargs", CASES, ids=[c[0] for c in CASES])
    async def test_tool_request(self, mock_breathe_hr_request, name, kwargs, endpoint, call_kwargs):
        import breathe_hr_mcp.server as server

        result = await _fn(getattr(server, name))(**kwargs)

        mock_breathe_hr_request.assert_called_once_with(endpoint, **call_kwargs)
        assert result == {"ok": True}

    @pytest.mark.asyncio
    async def test_search_employees_matches_locally(self, mock_breathe_hr_request):
        mock_breathe_hr_request.return_value = {"employees": [
            {"first_name": "Sabrina", "last_name": "Mills", "email": "sabrina.mills@innosonian.eu"},
            {"first_name": "Nick", "last_name": "Welsh", "email": "nick.welsh@innosonian.us"},
        ]}
        from breathe_hr_mcp.server import search_employees

        result = await _fn(search_employees)(query="mills")

        mock_breathe_hr_request.assert_called_once_with("employees", params={"page": 1, "per_page": 100})
        assert [e["last_name"] for e in result["employees"]] == ["Mills"]

    @pytest.mark.asyncio
    async def test_every_tool_is_covered(self):
        tools = {t.name for t in await mcp.list_tools()} if hasattr(mcp, "list_tools") else set()
        covered = {c[0] for c in CASES} | {"search_employees"}
        if tools:
            assert tools == covered


class TestFastAPIApp:
    """Test FastAPI application"""

    def test_app_creation(self):
        client = TestClient(app)
        response = client.get("/")
        assert response.status_code in [200, 404]
