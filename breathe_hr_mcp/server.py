"""Breathe HR MCP Server

This module provides a Model Context Protocol (MCP) server for Breathe HR,
enabling AI assistants to access employee data, absence records, and account information.
"""

import os
from typing import Dict, List, Optional, Any
import httpx
from fastapi import FastAPI, Request, Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.responses import RedirectResponse
from fastmcp import FastMCP
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configuration
BREATHE_HR_API_KEY = os.getenv("BREATHE_HR_API_KEY")
use_sandbox = os.getenv("USE_SANDBOX_URL")
if use_sandbox:
    BREATHE_HR_BASE_URL = "https://api.sandbox.breathehr.info/v1"
else:
    BREATHE_HR_BASE_URL = os.getenv("BREATHE_HR_BASE_URL", "https://api.breathehr.com/v1")
MCP_API_KEY = os.getenv("MCP_API_KEY")

# Security
security = HTTPBearer(auto_error=False)

async def authenticate_request(request):
    """Authenticate requests if MCP API key is configured"""
    if not MCP_API_KEY:
        return
    
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    token = auth_header.split(" ")[1]
    if token != MCP_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
            headers={"WWW-Authenticate": "Bearer"},
        )

# Initialize MCP server
mcp = FastMCP(
    name="Breathe HR MCP",
)

async def breathe_hr_request(
    endpoint: str,
    method: str = "GET",
    params: Optional[Dict[str, Any]] = None,
    json_data: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Make authenticated requests to Breathe HR API"""
    if not BREATHE_HR_API_KEY:
        raise RuntimeError("BREATHE_HR_API_KEY environment variable is required")
    
    url = f"{BREATHE_HR_BASE_URL.rstrip('/')}/{endpoint.lstrip('/')}"
    headers = {
        "X-API-KEY": f"{BREATHE_HR_API_KEY}",
        "Content-Type": "application/json",
        "Accept": "application/json"
    }
    
    async with httpx.AsyncClient() as client:
        response = await client.request(
            method=method,
            url=url,
            headers=headers,
            params=params,
            json=json_data,
            timeout=30.0
        )
        
        if response.status_code == 401:
            raise RuntimeError("Authentication failed. Please check your Breathe HR API key.")
        elif response.status_code == 403:
            raise RuntimeError("Access forbidden. Please check your API permissions.")
        elif response.status_code == 404:
            raise RuntimeError(f"Resource not found: {endpoint}")
        elif response.status_code == 429:
            raise RuntimeError("Rate limit exceeded. Please try again later.")
        elif not response.is_success:
            error_message = "Unknown error"
            try:
                error_data = response.json()
                error_message = error_data.get("message", error_data.get("error", str(error_data)))
            except:
                error_message = response.text or f"HTTP {response.status_code}"
            
            raise RuntimeError(f"Breathe HR API request failed: {response.status_code} - {error_message}")
        
        try:
            return response.json()
        except:
            raise RuntimeError(f"Invalid JSON response from Breathe HR API: {response.text}")

# MCP Tools
#
# One tool per endpoint in the Breathe HR API (https://developer.breathehr.com/examples).
# Write requests send a JSON body nested under the resource name, e.g.
# {"leave_request": {"start_date": ...}}, which Breathe reads the same way as
# leave_request[start_date] form parameters.


def _clean(values: Dict[str, Any]) -> Dict[str, Any]:
    """Drop keys whose value is None so only supplied filters/fields are sent."""
    return {k: v for k, v in values.items() if v is not None}


def _paging(page: int, per_page: int) -> Dict[str, Any]:
    return {"page": page, "per_page": min(per_page, 100)}


def _body(root: str, fields: Dict[str, Any], extra_fields: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    data = _clean(fields)
    if extra_fields:
        data.update(extra_fields)
    return {root: data}


# ---------------------------------------------------------------- Account

@mcp.tool
async def get_account_info() -> Dict[str, Any]:
    """
    Get account/company information from Breathe HR

    Returns:
        Dict containing account details and configuration
    """
    return await breathe_hr_request("account")


# ---------------------------------------------------------------- Employees

@mcp.tool
async def list_employees(
    page: int = 1,
    per_page: int = 50,
    filter: Optional[str] = None,
    rotacloud: Optional[bool] = None
) -> Dict[str, Any]:
    """
    Get a list of employees from Breathe HR

    Args:
        page: Page number for pagination (default: 1)
        per_page: Number of employees per page (default: 50, max: 100)
        filter: Type of employees to return: hr, line_manager, either or neither
        rotacloud: Only return employees not excluded from the RotaCloud integration

    Returns:
        Dict containing employees list
    """
    params = _paging(page, per_page)
    params.update(_clean({"filter": filter, "rotacloud": rotacloud}))
    return await breathe_hr_request("employees", params=params)


@mcp.tool
async def get_employee(employee_id: int) -> Dict[str, Any]:
    """
    Get detailed information for a specific employee

    Args:
        employee_id: The unique ID of the employee

    Returns:
        Dict containing employee details
    """
    return await breathe_hr_request(f"employees/{employee_id}")


@mcp.tool
async def search_employees(query: str) -> Dict[str, Any]:
    """
    Search employees by name, email, job title or employee reference.
    Breathe HR has no search endpoint, so this pages through all employees
    and matches the query (case-insensitive) locally.

    Args:
        query: Text to look for

    Returns:
        Dict with an "employees" list of matching employees
    """
    needle = query.strip().lower()
    matches: List[Dict[str, Any]] = []
    page = 1
    while True:
        result = await breathe_hr_request("employees", params={"page": page, "per_page": 100})
        employees = result.get("employees", [])
        for emp in employees:
            haystack = " ".join(
                str(emp.get(k) or "")
                for k in ("first_name", "middle_name", "last_name", "known_as",
                          "email", "job_title", "employee_ref")
            ).lower()
            if needle in haystack:
                matches.append(emp)
        if len(employees) < 100:
            break
        page += 1
    return {"employees": matches}


@mcp.tool
async def create_employee(
    first_name: str,
    last_name: str,
    email: str,
    company_join_date: str,
    job_title: Optional[str] = None,
    job_start_date: Optional[str] = None,
    employee_ref: Optional[str] = None,
    department: Optional[int] = None,
    division: Optional[int] = None,
    location: Optional[int] = None,
    working_pattern_id: Optional[int] = None,
    holiday_allowance_id: Optional[int] = None,
    statutory_holiday_country_id: Optional[int] = None,
    extra_fields: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Create a new employee record in Breathe HR

    Args:
        first_name: First name
        last_name: Last name
        email: Work email
        company_join_date: Date joined the company (YYYY-MM-DD)
        job_title: Job title
        job_start_date: Start date in current job (YYYY-MM-DD)
        employee_ref: Employee reference number
        department: Department ID
        division: Division ID
        location: Location ID
        working_pattern_id: Working pattern ID
        holiday_allowance_id: Holiday allowance ID
        statutory_holiday_country_id: Statutory holiday country ID
        extra_fields: Any other employee fields, e.g. middle_name, gender, dob,
            marital_status, nationality, ddi, work_ext, work_mobile, personal_mobile,
            home_telephone, status, full_or_part_time, person_type, hr (bool),
            line_manager (bool), receives_statutory_holidays (bool),
            ignore_working_pattern (bool), salary ({amount, basis, start_date, payment_schedule})

    Returns:
        Dict containing the created employee
    """
    return await breathe_hr_request("employees", method="POST", json_data=_body("employee", {
        "first_name": first_name,
        "last_name": last_name,
        "email": email,
        "company_join_date": company_join_date,
        "job_title": job_title,
        "job_start_date": job_start_date,
        "employee_ref": employee_ref,
        "department": department,
        "division": division,
        "location": location,
        "working_pattern_id": working_pattern_id,
        "holiday_allowance_id": holiday_allowance_id,
        "statutory_holiday_country_id": statutory_holiday_country_id,
    }, extra_fields))


@mcp.tool
async def list_employee_jobs(
    employee_id: Optional[int] = None,
    page: int = 1,
    per_page: int = 50
) -> Dict[str, Any]:
    """
    Get employee job history records

    Args:
        employee_id: Only return jobs for this employee
        page: Page number (default: 1)
        per_page: Results per page (default: 50, max: 100)

    Returns:
        Dict containing employee jobs
    """
    params = _paging(page, per_page)
    params.update(_clean({"employee_id": employee_id}))
    return await breathe_hr_request("employee_jobs", params=params)


@mcp.tool
async def list_employee_holiday_years(employee_id: int) -> Dict[str, Any]:
    """
    Get an employee's holiday years (allowance, taken and remaining per year)

    Args:
        employee_id: The unique ID of the employee

    Returns:
        Dict containing the employee's holiday years
    """
    return await breathe_hr_request(f"employees/{employee_id}/employee_holiday_years")


# ---------------------------------------------------------------- Change requests

@mcp.tool
async def create_change_request(
    employee_id: int,
    field: str,
    value: str,
    approved: bool = False
) -> Dict[str, Any]:
    """
    Create a change request to change one field on an employee record.
    This is how Breathe HR edits existing employee fields.

    Args:
        employee_id: The unique ID of the employee
        field: Name of the employee field to change (e.g. last_name, job_title, employee_ref)
        value: New value for the field
        approved: True to apply the change immediately; False leaves it pending approval

    Returns:
        Dict containing the change request (or updated employee when approved)
    """
    return await breathe_hr_request(
        f"employees/{employee_id}/change_requests",
        method="POST",
        json_data={"change_request": {"field": field, "value": value, "approved": approved}}
    )


@mcp.tool
async def update_employee_reference(
    employee_id: int,
    employee_ref: str
) -> Dict[str, Any]:
    """
    Set the reference number (employee_ref) on a Breathe HR employee record.
    Only this one field is changed; every other field on the record is left as it is.

    Args:
        employee_id: The unique Breathe HR ID of the employee
        employee_ref: The new reference value (an empty string clears it)

    Returns:
        Dict containing the updated employee record
    """
    # Breathe doesn't allow PUT on employees/{id}; field edits go through
    # change requests, which are applied straight away when marked approved.
    return await breathe_hr_request(
        f"employees/{employee_id}/change_requests",
        method="POST",
        json_data={
            "change_request": {
                "field": "employee_ref",
                "value": employee_ref.strip(),
                "approved": True,
            }
        }
    )


@mcp.tool
async def update_employee_location(
    employee_id: int,
    location_id: int,
    field_name: str = "company_location_id"
) -> Dict[str, Any]:
    """
    Set the location on a Breathe HR employee record.
    Only the location is changed; every other field on the record is left as it is.

    Args:
        employee_id: The unique Breathe HR ID of the employee
        location_id: The Breathe HR ID of the company location (see list_locations)
        field_name: The change-request field name for location (default: company_location_id)

    Returns:
        Dict containing the updated employee record
    """
    return await breathe_hr_request(
        f"employees/{employee_id}/change_requests",
        method="POST",
        json_data={
            "change_request": {
                "field": field_name,
                "value": str(location_id),
                "approved": True,
            }
        }
    )


@mcp.tool
async def list_change_requests(page: int = 1, per_page: int = 50) -> Dict[str, Any]:
    """
    Get all change requests across the company

    Args:
        page: Page number (default: 1)
        per_page: Results per page (default: 50, max: 100)

    Returns:
        Dict containing change requests
    """
    return await breathe_hr_request("change_requests", params=_paging(page, per_page))


@mcp.tool
async def list_employee_change_requests(employee_id: int) -> Dict[str, Any]:
    """
    Get the change requests for one employee

    Args:
        employee_id: The unique ID of the employee

    Returns:
        Dict containing the employee's change requests
    """
    return await breathe_hr_request(f"employees/{employee_id}/change_requests")


@mcp.tool
async def approve_change_request(employee_id: int, change_request_id: int) -> Dict[str, Any]:
    """
    Approve a pending change request, applying it to the employee record

    Args:
        employee_id: The unique ID of the employee
        change_request_id: The ID of the change request

    Returns:
        Dict containing the approved change request
    """
    return await breathe_hr_request(
        f"employees/{employee_id}/change_requests/{change_request_id}/approve",
        method="POST"
    )


# ---------------------------------------------------------------- Company setup

@mcp.tool
async def get_departments() -> Dict[str, Any]:
    """
    Get list of departments from Breathe HR

    Returns:
        Dict containing departments
    """
    return await breathe_hr_request("departments")


@mcp.tool
async def list_divisions() -> Dict[str, Any]:
    """
    Get list of divisions from Breathe HR

    Returns:
        Dict containing divisions
    """
    return await breathe_hr_request("divisions")


@mcp.tool
async def list_locations() -> Dict[str, Any]:
    """
    Get list of company locations from Breathe HR

    Returns:
        Dict containing locations
    """
    return await breathe_hr_request("locations")


@mcp.tool
async def list_working_patterns() -> Dict[str, Any]:
    """
    Get list of working patterns

    Returns:
        Dict containing working patterns
    """
    return await breathe_hr_request("working_patterns")


@mcp.tool
async def list_holiday_allowances() -> Dict[str, Any]:
    """
    Get list of holiday allowance schemes

    Returns:
        Dict containing holiday allowances
    """
    return await breathe_hr_request("holiday_allowances")


@mcp.tool
async def list_statutory_holiday_countries() -> Dict[str, Any]:
    """
    Get list of statutory (bank) holiday countries

    Returns:
        Dict containing statutory holiday countries
    """
    return await breathe_hr_request("statutory_holiday_countries")


@mcp.tool
async def list_other_leave_reasons() -> Dict[str, Any]:
    """
    Get list of "other leave" reasons (leave types other than holiday)

    Returns:
        Dict containing other leave reasons
    """
    return await breathe_hr_request("other_leave_reasons")


@mcp.tool
async def list_company_training_types() -> Dict[str, Any]:
    """
    Get list of company training types

    Returns:
        Dict containing training types
    """
    return await breathe_hr_request("company_training_types")


@mcp.tool
async def list_company_documents(page: int = 1, per_page: int = 50) -> Dict[str, Any]:
    """
    Get list of company documents

    Args:
        page: Page number (default: 1)
        per_page: Results per page (default: 50, max: 100)

    Returns:
        Dict containing company documents
    """
    return await breathe_hr_request("company_documents", params=_paging(page, per_page))


@mcp.tool
async def list_company_projects(page: int = 1, per_page: int = 50) -> Dict[str, Any]:
    """
    Get list of company projects (used on expenses)

    Args:
        page: Page number (default: 1)
        per_page: Results per page (default: 50, max: 100)

    Returns:
        Dict containing company projects
    """
    return await breathe_hr_request("company_projects", params=_paging(page, per_page))


@mcp.tool
async def get_company_project(project_id: int) -> Dict[str, Any]:
    """
    Get a single company project

    Args:
        project_id: The ID of the project

    Returns:
        Dict containing the project
    """
    return await breathe_hr_request(f"company_projects/{project_id}")


# ---------------------------------------------------------------- Absences & leave

@mcp.tool
async def list_absences(
    page: int = 1,
    per_page: int = 50,
    employee_id: Optional[int] = None,
    department_id: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    absence_type: Optional[str] = None,
    other_leave_reason_id: Optional[int] = None,
    exclude_cancelled_absences: Optional[bool] = None,
    rotacloud: Optional[bool] = None
) -> Dict[str, Any]:
    """
    Get absence records (holiday and other leave) from Breathe HR

    Args:
        page: Page number (default: 1)
        per_page: Results per page (default: 50, max: 100)
        employee_id: Only this employee's absences
        department_id: Only this department's absences
        start_date: Start of date range (YYYY-MM-DD)
        end_date: End of date range (YYYY-MM-DD)
        absence_type: Holiday or OtherLeave
        other_leave_reason_id: Filter by other-leave reason
        exclude_cancelled_absences: Leave out cancelled absences
        rotacloud: Only absences not excluded from RotaCloud integration

    Returns:
        Dict containing absence records
    """
    params = _paging(page, per_page)
    params.update(_clean({
        "employee_id": employee_id,
        "department_id": department_id,
        "start_date": start_date,
        "end_date": end_date,
        "type": absence_type,
        "other_leave_reason_id": other_leave_reason_id,
        "exclude_cancelled_absences": exclude_cancelled_absences,
        "rotacloud": rotacloud,
    }))
    return await breathe_hr_request("absences", params=params)


@mcp.tool
async def get_employee_absences(
    employee_id: int,
    absence_type: Optional[str] = None,
    exclude_cancelled_absences: Optional[bool] = None
) -> Dict[str, Any]:
    """
    Get absence records for a specific employee

    Args:
        employee_id: The unique ID of the employee
        absence_type: Holiday or OtherLeave
        exclude_cancelled_absences: Leave out cancelled absences

    Returns:
        Dict containing the employee's absence records
    """
    params = _clean({"type": absence_type, "exclude_cancelled_absences": exclude_cancelled_absences})
    return await breathe_hr_request(f"employees/{employee_id}/absences", params=params)


@mcp.tool
async def list_department_absences(department_id: int) -> Dict[str, Any]:
    """
    Get absence records for a department

    Args:
        department_id: The ID of the department

    Returns:
        Dict containing the department's absences
    """
    return await breathe_hr_request(f"departments/{department_id}/absences")


@mcp.tool
async def cancel_absence(absence_id: int) -> Dict[str, Any]:
    """
    Cancel an absence

    Args:
        absence_id: The ID of the absence

    Returns:
        Dict containing the cancelled absence
    """
    return await breathe_hr_request(f"absences/{absence_id}/cancel", method="POST")


@mcp.tool
async def list_leave_requests(
    page: int = 1,
    per_page: int = 50,
    employee_id: Optional[int] = None,
    department_id: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    exclude_cancelled_requests: Optional[bool] = None,
    rotacloud: Optional[bool] = None
) -> Dict[str, Any]:
    """
    Get leave requests from Breathe HR

    Args:
        page: Page number (default: 1)
        per_page: Results per page (default: 50, max: 100)
        employee_id: Only this employee's requests
        department_id: Only this department's requests
        start_date: Requests starting on or after this date (YYYY-MM-DD)
        end_date: Requests starting on or before this date (YYYY-MM-DD)
        exclude_cancelled_requests: Leave out cancelled requests
        rotacloud: Only requests not excluded from RotaCloud integration

    Returns:
        Dict containing leave requests
    """
    params = _paging(page, per_page)
    params.update(_clean({
        "employee_id": employee_id,
        "department_id": department_id,
        "start_date": start_date,
        "end_date": end_date,
        "exclude_cancelled_requests": exclude_cancelled_requests,
        "rotacloud": rotacloud,
    }))
    return await breathe_hr_request("leave_requests", params=params)


@mcp.tool
async def get_leave_request(leave_request_id: int) -> Dict[str, Any]:
    """
    Get a single leave request

    Args:
        leave_request_id: The ID of the leave request

    Returns:
        Dict containing the leave request
    """
    return await breathe_hr_request(f"leave_requests/{leave_request_id}")


@mcp.tool
async def get_leave_request_cancelling(leave_request_id: int) -> Dict[str, Any]:
    """
    Get the leave request that a cancellation request is cancelling

    Args:
        leave_request_id: The ID of the cancellation leave request

    Returns:
        Dict containing the leave request being cancelled
    """
    return await breathe_hr_request(f"leave_requests/{leave_request_id}/cancelling")


@mcp.tool
async def list_employee_leave_requests(
    employee_id: int,
    exclude_cancelled_requests: Optional[bool] = None
) -> Dict[str, Any]:
    """
    Get leave requests for a specific employee

    Args:
        employee_id: The unique ID of the employee
        exclude_cancelled_requests: Leave out cancelled requests

    Returns:
        Dict containing the employee's leave requests
    """
    params = _clean({"exclude_cancelled_requests": exclude_cancelled_requests})
    return await breathe_hr_request(f"employees/{employee_id}/leave_requests", params=params)


@mcp.tool
async def list_department_leave_requests(department_id: int) -> Dict[str, Any]:
    """
    Get leave requests for a department

    Args:
        department_id: The ID of the department

    Returns:
        Dict containing the department's leave requests
    """
    return await breathe_hr_request(f"departments/{department_id}/leave_requests")


@mcp.tool
async def create_leave_request(
    employee_id: int,
    start_date: str,
    end_date: str,
    leave_type: str = "Holiday",
    half_start: bool = False,
    half_start_am_pm: Optional[str] = None,
    half_end: Optional[bool] = None,
    half_end_am_pm: Optional[str] = None,
    notes: Optional[str] = None
) -> Dict[str, Any]:
    """
    Create a leave request for an employee

    Args:
        employee_id: The ID of the employee requesting leave
        start_date: First day of leave (YYYY-MM-DD)
        end_date: Last day of leave (YYYY-MM-DD)
        leave_type: Holiday or OtherLeave (default: Holiday)
        half_start: True if the first day is a half day
        half_start_am_pm: am or pm, when half_start is True
        half_end: True if the last day is a half day
        half_end_am_pm: am or pm, when half_end is True
        notes: Optional notes

    Returns:
        Dict containing the created leave request
    """
    return await breathe_hr_request(
        f"employees/{employee_id}/leave_requests",
        method="POST",
        json_data=_body("leave_request", {
            "start_date": start_date,
            "end_date": end_date,
            "type": leave_type,
            "half_start": half_start,
            "half_start_am_pm": half_start_am_pm,
            "half_end": half_end,
            "half_end_am_pm": half_end_am_pm,
            "notes": notes,
        })
    )


@mcp.tool
async def approve_leave_request(leave_request_id: int) -> Dict[str, Any]:
    """
    Approve a leave request

    Args:
        leave_request_id: The ID of the leave request

    Returns:
        Dict containing the approved leave request
    """
    return await breathe_hr_request(f"leave_requests/{leave_request_id}/approve", method="POST")


@mcp.tool
async def reject_leave_request(leave_request_id: int, rejection_reason: str) -> Dict[str, Any]:
    """
    Reject a leave request

    Args:
        leave_request_id: The ID of the leave request
        rejection_reason: Reason shown to the employee

    Returns:
        Dict containing the rejected leave request
    """
    return await breathe_hr_request(
        f"leave_requests/{leave_request_id}/reject",
        method="POST",
        json_data={"leave_request": {"rejection_reason": rejection_reason}}
    )


# ---------------------------------------------------------------- Sickness

@mcp.tool
async def list_sicknesses(
    page: int = 1,
    per_page: int = 50,
    employee_id: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None
) -> Dict[str, Any]:
    """
    Get sickness records

    Args:
        page: Page number (default: 1)
        per_page: Results per page (default: 50, max: 100)
        employee_id: Only this employee's sicknesses
        start_date: Start of date range (YYYY-MM-DD)
        end_date: End of date range (YYYY-MM-DD)

    Returns:
        Dict containing sickness records
    """
    params = _paging(page, per_page)
    params.update(_clean({"employee_id": employee_id, "start_date": start_date, "end_date": end_date}))
    return await breathe_hr_request("sicknesses", params=params)


@mcp.tool
async def list_employee_sicknesses(employee_id: int) -> Dict[str, Any]:
    """
    Get sickness records for one employee

    Args:
        employee_id: The unique ID of the employee

    Returns:
        Dict containing the employee's sickness records
    """
    return await breathe_hr_request(f"employees/{employee_id}/sicknesses")


@mcp.tool
async def create_sickness(
    employee_id: int,
    company_sicknesstype_id: int,
    start_date: str,
    end_date: Optional[str] = None,
    half_start: Optional[bool] = None,
    half_start_am_pm: Optional[str] = None,
    half_end: Optional[bool] = None,
    half_end_am_pm: Optional[str] = None,
    half_day: Optional[bool] = None,
    status: Optional[str] = None,
    reason: Optional[str] = None,
    review_notes: Optional[str] = None
) -> Dict[str, Any]:
    """
    Record a sickness for an employee

    Args:
        employee_id: The unique ID of the employee
        company_sicknesstype_id: Sickness type ID
        start_date: First day of sickness (YYYY-MM-DD)
        end_date: Last day of sickness (YYYY-MM-DD), if known
        half_start: First day is a half day
        half_start_am_pm: am or pm
        half_end: Last day is a half day
        half_end_am_pm: am or pm
        half_day: Single half day
        status: open, returned, rejected, clarification or closed
        reason: Reason for the sickness
        review_notes: Return-to-work / review notes

    Returns:
        Dict containing the created sickness record
    """
    return await breathe_hr_request(
        f"employees/{employee_id}/sicknesses",
        method="POST",
        json_data=_body("sickness", {
            "company_sicknesstype_id": company_sicknesstype_id,
            "start_date": start_date,
            "end_date": end_date,
            "half_start": half_start,
            "half_start_am_pm": half_start_am_pm,
            "half_end": half_end,
            "half_end_am_pm": half_end_am_pm,
            "half_day": half_day,
            "status": status,
            "reason": reason,
            "review_notes": review_notes,
        })
    )


@mcp.tool
async def update_sickness(
    sickness_id: int,
    company_sicknesstype_id: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    half_start: Optional[bool] = None,
    half_start_am_pm: Optional[str] = None,
    half_end: Optional[bool] = None,
    half_end_am_pm: Optional[str] = None,
    half_day: Optional[bool] = None,
    status: Optional[str] = None,
    reason: Optional[str] = None,
    review_notes: Optional[str] = None
) -> Dict[str, Any]:
    """
    Update a sickness record. Only the fields you supply are changed.

    Args:
        sickness_id: The ID of the sickness record
        company_sicknesstype_id: Sickness type ID
        start_date: First day (YYYY-MM-DD)
        end_date: Last day (YYYY-MM-DD)
        half_start: First day is a half day
        half_start_am_pm: am or pm
        half_end: Last day is a half day
        half_end_am_pm: am or pm
        half_day: Single half day
        status: open, returned, rejected, clarification or closed
        reason: Reason for the sickness
        review_notes: Return-to-work / review notes

    Returns:
        Dict containing the updated sickness record
    """
    return await breathe_hr_request(
        f"sicknesses/{sickness_id}",
        method="PUT",
        json_data=_body("sickness", {
            "company_sicknesstype_id": company_sicknesstype_id,
            "start_date": start_date,
            "end_date": end_date,
            "half_start": half_start,
            "half_start_am_pm": half_start_am_pm,
            "half_end": half_end,
            "half_end_am_pm": half_end_am_pm,
            "half_day": half_day,
            "status": status,
            "reason": reason,
            "review_notes": review_notes,
        })
    )


@mcp.tool
async def delete_sickness(sickness_id: int) -> Dict[str, Any]:
    """
    Permanently delete a sickness record. This cannot be undone.

    Args:
        sickness_id: The ID of the sickness record

    Returns:
        Dict containing the deleted sickness record
    """
    return await breathe_hr_request(f"sicknesses/{sickness_id}", method="DELETE")


# ---------------------------------------------------------------- Pay & benefits

@mcp.tool
async def list_salaries(
    page: int = 1,
    per_page: int = 50,
    employee_id: Optional[int] = None
) -> Dict[str, Any]:
    """
    Get salary records

    Args:
        page: Page number (default: 1)
        per_page: Results per page (default: 50, max: 100)
        employee_id: Only this employee's salaries

    Returns:
        Dict containing salary records
    """
    params = _paging(page, per_page)
    params.update(_clean({"employee_id": employee_id}))
    return await breathe_hr_request("salaries", params=params)


@mcp.tool
async def list_employee_salaries(employee_id: int) -> Dict[str, Any]:
    """
    Get salary history for one employee

    Args:
        employee_id: The unique ID of the employee

    Returns:
        Dict containing the employee's salaries
    """
    return await breathe_hr_request(f"employees/{employee_id}/salaries")


@mcp.tool
async def list_department_salaries(department_id: int) -> Dict[str, Any]:
    """
    Get salaries for a department

    Args:
        department_id: The ID of the department

    Returns:
        Dict containing the department's salaries
    """
    return await breathe_hr_request(f"departments/{department_id}/salaries")


@mcp.tool
async def list_bonuses(
    page: int = 1,
    per_page: int = 50,
    employee_id: Optional[int] = None
) -> Dict[str, Any]:
    """
    Get bonus records

    Args:
        page: Page number (default: 1)
        per_page: Results per page (default: 50, max: 100)
        employee_id: Only this employee's bonuses

    Returns:
        Dict containing bonuses
    """
    params = _paging(page, per_page)
    params.update(_clean({"employee_id": employee_id}))
    return await breathe_hr_request("bonuses", params=params)


@mcp.tool
async def list_employee_bonuses(employee_id: int) -> Dict[str, Any]:
    """
    Get bonuses for one employee

    Args:
        employee_id: The unique ID of the employee

    Returns:
        Dict containing the employee's bonuses
    """
    return await breathe_hr_request(f"employees/{employee_id}/bonuses")


@mcp.tool
async def list_department_bonuses(department_id: int) -> Dict[str, Any]:
    """
    Get bonuses for a department

    Args:
        department_id: The ID of the department

    Returns:
        Dict containing the department's bonuses
    """
    return await breathe_hr_request(f"departments/{department_id}/bonuses")


@mcp.tool
async def list_benefits(
    page: int = 1,
    per_page: int = 50,
    employee_id: Optional[int] = None
) -> Dict[str, Any]:
    """
    Get benefit records

    Args:
        page: Page number (default: 1)
        per_page: Results per page (default: 50, max: 100)
        employee_id: Only this employee's benefits

    Returns:
        Dict containing benefits
    """
    params = _paging(page, per_page)
    params.update(_clean({"employee_id": employee_id}))
    return await breathe_hr_request("benefits", params=params)


@mcp.tool
async def list_employee_benefits(employee_id: int) -> Dict[str, Any]:
    """
    Get benefits for one employee

    Args:
        employee_id: The unique ID of the employee

    Returns:
        Dict containing the employee's benefits
    """
    return await breathe_hr_request(f"employees/{employee_id}/benefits")


@mcp.tool
async def list_department_benefits(department_id: int) -> Dict[str, Any]:
    """
    Get benefits for a department

    Args:
        department_id: The ID of the department

    Returns:
        Dict containing the department's benefits
    """
    return await breathe_hr_request(f"departments/{department_id}/benefits")


# ---------------------------------------------------------------- Expenses

@mcp.tool
async def list_expenses(
    page: int = 1,
    per_page: int = 50,
    employee_id: Optional[int] = None,
    show_claimed: bool = False
) -> Dict[str, Any]:
    """
    Get employee expense records from Breathe HR

    Args:
        page: Page number (default: 1)
        per_page: Results per page (default: 50, max: 100)
        employee_id: Only this employee's expenses
        show_claimed: Include expenses already submitted in a claim (default: False, unclaimed only)

    Returns:
        Dict containing employee expense records
    """
    params: Dict[str, Any] = _paging(page, per_page)
    params["show_claimed"] = str(show_claimed).lower()
    params.update(_clean({"employee_id": employee_id}))
    return await breathe_hr_request("employee_expenses", params=params)


@mcp.tool
async def get_expense(expense_id: int) -> Dict[str, Any]:
    """
    Get a single employee expense record

    Args:
        expense_id: The unique ID of the expense

    Returns:
        Dict containing the expense details
    """
    return await breathe_hr_request(f"employee_expenses/{expense_id}")


@mcp.tool
async def create_expense(
    employee_id: int,
    expense_date: str,
    description: str,
    company_expense_type_id: int,
    amount: float,
    payable_to_employee: bool = True,
    vat: Optional[float] = None,
    company_project_id: Optional[int] = None,
    company_mileage_rate_id: Optional[int] = None,
    miles: Optional[float] = None,
    chargeable_to_client: Optional[bool] = None,
    client_name: Optional[str] = None,
    has_receipt: Optional[bool] = None
) -> Dict[str, Any]:
    """
    Create an employee expense record

    Args:
        employee_id: The employee the expense belongs to
        expense_date: Date of the expense (YYYY-MM-DD)
        description: Description
        company_expense_type_id: Expense type ID
        amount: Amount
        payable_to_employee: Whether it should be repaid to the employee (default: True)
        vat: VAT amount
        company_project_id: Project ID (see list_company_projects)
        company_mileage_rate_id: Mileage rate ID, for mileage expenses
        miles: Miles travelled, for mileage expenses
        chargeable_to_client: Whether it is rechargeable to a client
        client_name: Client name, when chargeable
        has_receipt: Whether there is a receipt

    Returns:
        Dict containing the created expense
    """
    return await breathe_hr_request("employee_expenses", method="POST", json_data=_body("employee_expenses", {
        "employee_id": employee_id,
        "expense_date": expense_date,
        "description": description,
        "company_expense_type_id": company_expense_type_id,
        "amount": amount,
        "payable_to_employee": payable_to_employee,
        "vat": vat,
        "company_project_id": company_project_id,
        "company_mileage_rate_id": company_mileage_rate_id,
        "miles": miles,
        "chargeable_to_client": chargeable_to_client,
        "client_name": client_name,
        "has_receipt": has_receipt,
    }))


@mcp.tool
async def update_expense(
    expense_id: int,
    expense_date: Optional[str] = None,
    description: Optional[str] = None,
    amount: Optional[float] = None,
    vat: Optional[float] = None,
    payable_to_employee: Optional[bool] = None,
    company_project_id: Optional[int] = None,
    company_mileage_rate_id: Optional[int] = None,
    miles: Optional[float] = None,
    chargeable_to_client: Optional[bool] = None,
    client_name: Optional[str] = None,
    has_receipt: Optional[bool] = None
) -> Dict[str, Any]:
    """
    Update an employee expense. Only the fields you supply are changed.

    Args:
        expense_id: The ID of the expense
        expense_date: Date of the expense (YYYY-MM-DD)
        description: Description
        amount: Amount
        vat: VAT amount
        payable_to_employee: Whether it should be repaid to the employee
        company_project_id: Project ID
        company_mileage_rate_id: Mileage rate ID
        miles: Miles travelled
        chargeable_to_client: Whether it is rechargeable to a client
        client_name: Client name
        has_receipt: Whether there is a receipt

    Returns:
        Dict containing the updated expense
    """
    return await breathe_hr_request(f"employee_expenses/{expense_id}", method="PUT", json_data=_body("employee_expenses", {
        "expense_date": expense_date,
        "description": description,
        "amount": amount,
        "vat": vat,
        "payable_to_employee": payable_to_employee,
        "company_project_id": company_project_id,
        "company_mileage_rate_id": company_mileage_rate_id,
        "miles": miles,
        "chargeable_to_client": chargeable_to_client,
        "client_name": client_name,
        "has_receipt": has_receipt,
    }))


@mcp.tool
async def delete_expense(expense_id: int) -> Dict[str, Any]:
    """
    Permanently delete an employee expense. This cannot be undone.

    Args:
        expense_id: The ID of the expense

    Returns:
        Dict containing the deleted expense
    """
    return await breathe_hr_request(f"employee_expenses/{expense_id}", method="DELETE")


@mcp.tool
async def list_expense_claims(
    page: int = 1,
    per_page: int = 50,
    employee_id: Optional[int] = None,
    state_filter: Optional[str] = None
) -> Dict[str, Any]:
    """
    Get employee expense claims (submitted groups of expenses)

    Args:
        page: Page number (default: 1)
        per_page: Results per page (default: 50, max: 100)
        employee_id: Only this employee's claims
        state_filter: Filter by claim state, e.g. submitted, approved, rejected

    Returns:
        Dict containing expense claims
    """
    params = _paging(page, per_page)
    params.update(_clean({"employee_id": employee_id, "state_filter": state_filter}))
    return await breathe_hr_request("employee_expense_claims", params=params)


@mcp.tool
async def get_expense_claim(claim_id: int) -> Dict[str, Any]:
    """
    Get a single expense claim

    Args:
        claim_id: The ID of the expense claim

    Returns:
        Dict containing the expense claim
    """
    return await breathe_hr_request(f"employee_expense_claims/{claim_id}")


@mcp.tool
async def create_expense_claim(employee_id: int, employee_expense_ids: List[int]) -> Dict[str, Any]:
    """
    Submit a group of an employee's expenses as a claim

    Args:
        employee_id: The employee making the claim
        employee_expense_ids: IDs of the expenses to include

    Returns:
        Dict containing the created expense claim
    """
    return await breathe_hr_request("employee_expense_claims", method="POST", json_data={
        "employee_expense_claims": {
            "employee_id": employee_id,
            "employee_expense_ids": employee_expense_ids,
        }
    })


@mcp.tool
async def approve_or_reject_expense_claim(
    claim_id: int,
    approve: bool,
    approver_rejector_id: int,
    rejection_reason: Optional[str] = None
) -> Dict[str, Any]:
    """
    Approve or reject an expense claim

    Args:
        claim_id: The ID of the expense claim
        approve: True to approve, False to reject
        approver_rejector_id: Employee ID of the person approving or rejecting
        rejection_reason: Reason, when rejecting

    Returns:
        Dict containing the updated expense claim
    """
    return await breathe_hr_request(f"employee_expense_claims/{claim_id}", method="PUT", json_data=_body("employee_expense_claims", {
        "approve": approve,
        "approver_rejector_id": approver_rejector_id,
        "rejection_reason": rejection_reason,
    }))


@mcp.tool
async def delete_expense_claim(claim_id: int) -> Dict[str, Any]:
    """
    Permanently delete an expense claim. This cannot be undone.

    Args:
        claim_id: The ID of the expense claim

    Returns:
        Dict containing the deleted expense claim
    """
    return await breathe_hr_request(f"employee_expense_claims/{claim_id}", method="DELETE")


# ---------------------------------------------------------------- Training

@mcp.tool
async def list_training_courses(
    page: int = 1,
    per_page: int = 50,
    employee_id: Optional[int] = None
) -> Dict[str, Any]:
    """
    Get employee training course records

    Args:
        page: Page number (default: 1)
        per_page: Results per page (default: 50, max: 100)
        employee_id: Only this employee's courses

    Returns:
        Dict containing training courses
    """
    params = _paging(page, per_page)
    params.update(_clean({"employee_id": employee_id}))
    return await breathe_hr_request("employee_training_courses", params=params)


@mcp.tool
async def create_training_course(
    employee_id: int,
    name: str,
    company_training_type_id: int,
    status: Optional[str] = None,
    start_on: Optional[str] = None,
    end_on: Optional[str] = None,
    half_day: Optional[bool] = None,
    half_day_am_pm: Optional[str] = None,
    followup_date: Optional[str] = None,
    cost: Optional[float] = None,
    remuneration_currency_id: Optional[int] = None,
    company_training_category_id: Optional[int] = None,
    company_training_provider_id: Optional[int] = None,
    outcome: Optional[str] = None,
    notes: Optional[str] = None
) -> Dict[str, Any]:
    """
    Add a training course record for an employee

    Args:
        employee_id: The employee
        name: Course name
        company_training_type_id: Training type ID (see list_company_training_types)
        status: Requested, Approved, Pending, Rejected, Booked, Completed, Cancelled, Non-attended or Expired
        start_on: Start date (YYYY-MM-DD)
        end_on: End date (YYYY-MM-DD)
        half_day: Half-day course
        half_day_am_pm: am or pm
        followup_date: Follow-up / renewal date (YYYY-MM-DD)
        cost: Cost
        remuneration_currency_id: Currency ID for the cost
        company_training_category_id: Category ID
        company_training_provider_id: Provider ID
        outcome: passed or failed
        notes: Notes

    Returns:
        Dict containing the created training course
    """
    return await breathe_hr_request("employee_training_courses", method="POST", json_data=_body("employee_training_course", {
        "employee_id": employee_id,
        "name": name,
        "company_training_type_id": company_training_type_id,
        "status": status,
        "start_on": start_on,
        "end_on": end_on,
        "half_day": half_day,
        "half_day_am_pm": half_day_am_pm,
        "followup_date": followup_date,
        "cost": cost,
        "remuneration_currency_id": remuneration_currency_id,
        "company_training_category_id": company_training_category_id,
        "company_training_provider_id": company_training_provider_id,
        "outcome": outcome,
        "notes": notes,
    }))


@mcp.tool
async def update_training_course(
    training_course_id: int,
    name: Optional[str] = None,
    company_training_type_id: Optional[int] = None,
    status: Optional[str] = None,
    start_on: Optional[str] = None,
    end_on: Optional[str] = None,
    half_day: Optional[bool] = None,
    half_day_am_pm: Optional[str] = None,
    followup_date: Optional[str] = None,
    cost: Optional[float] = None,
    remuneration_currency_id: Optional[int] = None,
    company_training_category_id: Optional[int] = None,
    company_training_provider_id: Optional[int] = None,
    outcome: Optional[str] = None,
    notes: Optional[str] = None
) -> Dict[str, Any]:
    """
    Update an employee training course record. Only the fields you supply are changed.

    Args:
        training_course_id: The ID of the training course record
        name: Course name
        company_training_type_id: Training type ID
        status: Requested, Approved, Pending, Rejected, Booked, Completed, Cancelled, Non-attended or Expired
        start_on: Start date (YYYY-MM-DD)
        end_on: End date (YYYY-MM-DD)
        half_day: Half-day course
        half_day_am_pm: am or pm
        followup_date: Follow-up / renewal date (YYYY-MM-DD)
        cost: Cost
        remuneration_currency_id: Currency ID
        company_training_category_id: Category ID
        company_training_provider_id: Provider ID
        outcome: passed or failed
        notes: Notes

    Returns:
        Dict containing the updated training course
    """
    return await breathe_hr_request(f"employee_training_courses/{training_course_id}", method="PUT", json_data=_body("employee_training_course", {
        "name": name,
        "company_training_type_id": company_training_type_id,
        "status": status,
        "start_on": start_on,
        "end_on": end_on,
        "half_day": half_day,
        "half_day_am_pm": half_day_am_pm,
        "followup_date": followup_date,
        "cost": cost,
        "remuneration_currency_id": remuneration_currency_id,
        "company_training_category_id": company_training_category_id,
        "company_training_provider_id": company_training_provider_id,
        "outcome": outcome,
        "notes": notes,
    }))


@mcp.tool
async def delete_training_course(training_course_id: int) -> Dict[str, Any]:
    """
    Permanently delete an employee training course record. This cannot be undone.

    Args:
        training_course_id: The ID of the training course record

    Returns:
        Dict containing the deleted training course
    """
    return await breathe_hr_request(f"employee_training_courses/{training_course_id}", method="DELETE")


def create_app():
    """Create FastAPI app with MCP integration"""
    # Get the MCP HTTP app
    mcp_app = mcp.http_app(path="/")
    
    # Create main FastAPI app with MCP's lifespan
    app = FastAPI(lifespan=mcp_app.lifespan, title="Breathe HR MCP Server")
    
    # Add authentication middleware if API key is configured
    if MCP_API_KEY:
        @app.middleware("http")
        async def auth_middleware(request: Request, call_next):
            if request.url.path.startswith("/mcp"):
                await authenticate_request(request)
            response = await call_next(request)
            return response
    
    # Mount the MCP app
    app.mount("/mcp", mcp_app)
    
    # Add health check endpoint
    @app.get("/")
    async def health_check():
        return {"status": "ok", "service": "Breathe HR MCP Server"}
    return app

# Create the app
app = create_app()

if __name__ == "__main__":
    mcp.run()

