from pydantic import BaseModel, Field, model_validator
from typing import Optional, Dict, Any, Union


class BaseComponent:
    def __init__(self):
        pass


# Generic JSON-RPC Request
class JSONRPCRequest(BaseModel):
    jsonrpc: str = Field("2.0", description="JSON-RPC version")
    id: Optional[int] = Field(None, description="Unique identifier for the request")
    method: str = Field(..., description="Method to be invoked")
    params: Optional[Union[Dict[str, Any], BaseModel]] = Field(
        None, description="Parameters for the method"
    )

    @model_validator(mode="before")
    @classmethod
    def coerce_params(cls, values):
        params = values.get("params")
        if isinstance(params, BaseModel):
            values["params"] = params.model_dump(exclude_none=True)
        return values
