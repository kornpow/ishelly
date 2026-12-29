import math
import re
from pydantic import BaseModel, Field
from typing import Optional, List
from ishelly.rpc import RPCComponent

from ishelly.components.base import JSONRPCRequest


# Schedule Object
class Schedule(BaseModel):
    id: int = Field(..., description="Id assigned to the job when it is created")
    enable: bool = Field(
        ..., description="True to enable the execution of this job, false otherwise"
    )
    timespec: str = Field(..., description="As defined by cron")
    calls: List[JSONRPCRequest] = Field(
        ...,
        description="RPC methods and arguments to be invoked when the job gets executed",
    )


# Schedule Create Request and Response
class ScheduleCreateParams(BaseModel):
    enable: bool = Field(
        True, description="True to enable the execution of this job, false otherwise"
    )
    timespec: str = Field(..., description="As defined by cron")
    calls: List[JSONRPCRequest] = Field(
        ...,
        description="RPC methods and arguments to be invoked when the job gets executed",
    )


class ScheduleCreateRequest(JSONRPCRequest):
    method: str = Field("Schedule.Create", description="Method to be invoked")
    params: ScheduleCreateParams = Field(..., description="Parameters for the method")


class ScheduleCreateResponse(BaseModel):
    id: int = Field(..., description="Id assigned to the created job")
    rev: int = Field(
        ..., description="Current revision number of the schedule instances"
    )


# Schedule Update Request and Response
class ScheduleUpdateParams(BaseModel):
    id: int = Field(..., description="Id assigned to the job when it is created")
    enable: bool = Field(
        True, description="True to enable the execution of this job, false otherwise"
    )
    timespec: str = Field(..., description="As defined by cron")
    calls: List[JSONRPCRequest] = Field(
        ...,
        description="RPC methods and arguments to be invoked when the job gets executed",
    )


class ScheduleUpdateRequest(JSONRPCRequest):
    method: str = Field("Schedule.Update", description="Method to be invoked")
    params: ScheduleUpdateParams = Field(..., description="Parameters for the method")


class ScheduleUpdateResponse(BaseModel):
    rev: int = Field(
        ..., description="Current revision number of the schedule instances"
    )


# Schedule.List Request and Response
class ScheduleListRequest(JSONRPCRequest):
    method: str = Field("Schedule.List", description="Method to be invoked")


class ScheduleListResponse(BaseModel):
    jobs: List[Schedule] = Field(..., description="List of schedule job objects")
    rev: int = Field(
        ..., description="Current revision number of the schedule instances"
    )


# Schedule.Delete Request and Response
class ScheduleDeleteParams(BaseModel):
    id: int = Field(..., description="Id of the job to be deleted")


class ScheduleDeleteRequest(JSONRPCRequest):
    method: str = Field("Schedule.Delete", description="Method to be invoked")
    params: ScheduleDeleteParams = Field(..., description="Parameters for the method")


class ScheduleDeleteResponse(BaseModel):
    rev: int = Field(
        ..., description="Current revision number of the schedule instances"
    )


# Schedule.DeleteAll Request and Response
class ScheduleDeleteAllRequest(JSONRPCRequest):
    method: str = Field("Schedule.DeleteAll", description="Method to be invoked")


class ScheduleDeleteAllResponse(BaseModel):
    rev: int = Field(
        ..., description="Current revision number of the schedule instances"
    )


def _daily_timespec(at: str) -> str:
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", at):
        raise ValueError("at must be a 24-hour time in HH:MM format")
    hour, minute = map(int, at.split(":"))
    return f"0 {minute} {hour} * * *"


class Scheduler(RPCComponent):
    def daily(
        self,
        at: str,
        *,
        on: bool = True,
        duration: Optional[float] = None,
        switch_id: int = 0,
        enabled: bool = True,
    ) -> ScheduleCreateResponse:
        """Create a daily job in device local time. Duration is in seconds."""
        if type(switch_id) is not int or switch_id < 0:
            raise ValueError("switch_id must be a non-negative integer")
        if not isinstance(on, bool) or not isinstance(enabled, bool):
            raise ValueError("on and enabled must be booleans")
        params: dict = {"id": switch_id, "on": on}
        if duration is not None:
            if (
                not on
                or isinstance(duration, bool)
                or not math.isfinite(duration)
                or duration <= 0
            ):
                raise ValueError(
                    "duration requires an on command and positive finite seconds"
                )
            params["toggle_after"] = duration
        call = JSONRPCRequest(id=1, method="Switch.Set", params=params)
        return self.create(enabled, _daily_timespec(at), [call])

    def pause(self, task_id: int) -> ScheduleUpdateResponse:
        return self.set_enabled(task_id, False)

    def resume(self, task_id: int) -> ScheduleUpdateResponse:
        return self.set_enabled(task_id, True)

    def set_duration(self, task_id: int, seconds: float) -> ScheduleUpdateResponse:
        """Change a single switch-on action without changing timing or enablement."""
        if isinstance(seconds, bool) or not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("seconds must be positive and finite")
        job = self.get_by_id(task_id)
        if job is None:
            raise ValueError(f"Schedule {task_id} does not exist")
        if len(job.calls) != 1:
            raise ValueError("Expected exactly one scheduled action")
        call = job.calls[0]
        if (
            call.method != "Switch.Set"
            or not isinstance(call.params, dict)
            or call.params.get("on") is not True
        ):
            raise ValueError("Expected a Switch.Set on action")
        action = call.model_dump(exclude_unset=True)
        action["params"]["toggle_after"] = seconds
        req = JSONRPCRequest(
            id=1, method="Schedule.Update", params={"id": task_id, "calls": [action]}
        )
        return ScheduleUpdateResponse(**self._rpc(req))

    def reschedule_daily(self, task_id: int, at: str) -> ScheduleUpdateResponse:
        """Change just the timing of an existing job to a daily local time."""
        req = JSONRPCRequest(
            id=1,
            method="Schedule.Update",
            params={"id": task_id, "timespec": _daily_timespec(at)},
        )
        return ScheduleUpdateResponse(**self._rpc(req))

    def create(self, enable: bool, timespec: str, calls: List[JSONRPCRequest]):
        new_schedule = ScheduleCreateParams(
            enable=enable, timespec=timespec, calls=calls
        )
        req = ScheduleCreateRequest(id=1, params=new_schedule)

        return ScheduleCreateResponse(**self._rpc(req))

    def list(self) -> ScheduleListResponse:
        req = ScheduleListRequest(id=1)
        return ScheduleListResponse(**self._rpc(req))

    def get_by_id(self, task_id: int) -> Optional[Schedule]:
        scheduled_tasks = self.list()
        job = next(filter(lambda task: task.id == task_id, scheduled_tasks.jobs), None)
        return job

    def set_enabled(self, task_id: int, enabled: bool) -> ScheduleUpdateResponse:
        """Pause or resume a job without resending its timing or actions."""
        req = JSONRPCRequest(
            id=1, method="Schedule.Update", params={"id": task_id, "enable": enabled}
        )
        return ScheduleUpdateResponse(**self._rpc(req))

    def update(self, task_id, enabled=None, timespec=None, calls=None):
        existing_task = self.get_by_id(task_id)

        if existing_task is None:
            raise ValueError("Cannot update task, it does not exist!")

        new_enabled = enabled if enabled is not None else existing_task.enable
        new_timespec = timespec if timespec is not None else existing_task.timespec
        new_calls = calls if calls is not None else existing_task.calls

        req = ScheduleUpdateRequest(
            id=1,
            params=ScheduleUpdateParams(
                id=task_id,
                enable=new_enabled,
                timespec=new_timespec,
                calls=new_calls,
            ),
        )
        return ScheduleUpdateResponse(**self._rpc(req))

    def delete(self, task_id):
        req = ScheduleDeleteRequest(id=1, params=ScheduleDeleteParams(id=task_id))
        return ScheduleDeleteResponse(**self._rpc(req))

    def delete_all(self) -> ScheduleDeleteAllResponse:
        req = ScheduleDeleteAllRequest(id=1)
        return ScheduleDeleteAllResponse(**self._rpc(req))
