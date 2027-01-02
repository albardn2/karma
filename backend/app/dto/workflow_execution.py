from enum import Enum

from pydantic import BaseModel, ConfigDict, Field
from typing import Optional, Dict, Any, List
from app.dto.utc_datetime import UtcDateTime
from app.dto.workflow import WorkflowTags
from app.dto.task_execution import TaskExecutionRead

class WorkflowStatus(str, Enum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"


# Base DTO for WorkflowExecution
class WorkflowExecutionBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: WorkflowStatus  # e.g. in_progress, completed, failed
    result: Optional[Dict[str, Any]] = {}  # Store results as a dictionary
    parameters: Optional[Dict[str, Any]] = {}  # Store parameters as a dictionary
    error_message: Optional[str] = None  # Error message, if any
    start_time: Optional[UtcDateTime] = None  # Start time of the execution
    end_time: Optional[UtcDateTime] = None  # End time of the execution


# DTO for creating a new WorkflowExecution
class WorkflowExecutionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow_uuid: str  # UUID of the workflow that the execution belongs to
    parameters: Optional[Dict[str, Any]] = {}  # Store parameters as a dictionary
    created_by_uuid: Optional[str] = None  # Optional user who created the execution


# DTO for updating a WorkflowExecution
class WorkflowExecutionUpdate(WorkflowExecutionBase):
    model_config = ConfigDict(extra="forbid")

    status: Optional[WorkflowStatus] = None
    result: Optional[Dict[str, Any]] = None
    parameters: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    start_time: Optional[UtcDateTime] = None
    end_time: Optional[UtcDateTime] = None


# DTO for reading a WorkflowExecution
class WorkflowExecutionRead(WorkflowExecutionBase):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    uuid: str  # UUID of the workflow execution
    workflow_uuid: str  # UUID of the related workflow
    created_by_uuid: Optional[str] = None  # UUID of the user who created the execution
    created_at: UtcDateTime  # Time when the workflow execution was created
    tags : Optional[List[WorkflowTags]] = []  # Tags associated with the workflow execution
    name : Optional[str] = None  # Name of the workflow execution, if applicable
    # The trip's own name, so the execution lists can label a run the way the user
    # named it. NOT the same thing as `name` above, which is a hybrid property
    # returning the WORKFLOW TEMPLATE's name and reads "simple_trip_workflow" on
    # every row. Resolved by the routes from the execution's trip, falling back to
    # what was typed on the start-trip form for the window before the trip exists.
    trip_name: Optional[str] = None
    task_executions: Optional[List[TaskExecutionRead]] = []  # List of task executions associated with this workflow execution


# DTO for pagination and filtering when listing WorkflowExecutions
class WorkflowExecutionListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    uuid: Optional[str] = None
    workflow_uuid: Optional[str] = None
    name: Optional[str] = None  # Filter by workflow execution name
    status: Optional[WorkflowStatus] = None  # Filter by execution status (e.g., in_progress, completed)
    created_by_uuid: Optional[str] = None
    # restrict to executions the caller created or is assigned to (start_trip assigned user)
    mine: Optional[bool] = None
    # admin-only: restrict to trips assigned to (or created by) a specific user
    # (accepts a username or a user uuid). Ignored for non-admins.
    assigned_user_uuid: Optional[str] = None
    start_time: Optional[UtcDateTime] = None
    end_time: Optional[UtcDateTime] = None
    tags : Optional[List[WorkflowTags]] = None  # Filter by tags associated with the workflow execution

    page: int = Field(1, gt=0, description="Page number (>=1)")
    per_page: int = Field(20, gt=0, le=100, description="Items per page (<=100)")

class SetCurrentStopParams(BaseModel):
    """Promote an upcoming trip stop to be the current one."""
    model_config = ConfigDict(extra="forbid")

    task_execution_uuid: str  # the trip_stop task execution to make current


class ResortStopsParams(BaseModel):
    """Reorder the trip's remaining stops nearest-first from here.

    The position is supplied by the client that triggers it — the driver's
    device — because the server has no reliable notion of "now" for a van: the
    location feed is opt-in per user and arrives over MQTT on a cadence.
    """
    model_config = ConfigDict(extra="forbid")

    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)


class NavigationLegParams(BaseModel):
    """The road from the driver's phone to one stop of the trip. The stop is
    named, not located, so this cannot be used to route anywhere else."""
    model_config = ConfigDict(extra="forbid")

    task_execution_uuid: str  # the trip_stop task execution being driven to
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)


class WorkflowExecutionPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow_executions: List[WorkflowExecutionRead] = Field(..., description="WorkflowExecutions on this page")
    total_count: int = Field(..., description="Total number of workflow executions")
    page: int = Field(..., description="Current page number")
    per_page: int = Field(..., description="Number of items per page")
    pages: int = Field(..., description="Total pages available")


class RemoveStopParams(BaseModel):
    """Take a stop off a trip under way. `skip_customer` also tags its customer
    skip_distribution."""
    model_config = ConfigDict(extra="forbid")

    task_execution_uuid: str  # the trip_stop task execution to remove
    skip_customer: bool = False


class SkipAndFinishParams(BaseModel):
    """Finish a trip now: its unvisited stops are cancelled. `notes` is the same
    optional note the finish step takes."""
    model_config = ConfigDict(extra="forbid")

    notes: Optional[str] = None
