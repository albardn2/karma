from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.dto.common_enums import Currency


class OutputStatus(str, Enum):
    ESTIMATED = "estimated"
    FINAL = "final"


class ActualOutput(BaseModel):
    """The measured output of one product: the total, or what is left of it now."""
    model_config = ConfigDict(extra="forbid")
    material_uuid: str
    quantity: Optional[float] = Field(None, gt=0, allow_inf_nan=False)
    left_now: Optional[float] = Field(None, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def one_of_the_two(self):
        if (self.quantity is None) == (self.left_now is None):
            raise ValueError("Enter either the actual total output or the quantity left now")
        return self


class BatchOutputFinalize(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outputs: List[ActualOutput] = Field(min_length=1)


class BatchOutputLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    material_uuid: str
    material_name: Optional[str] = None
    unit: Optional[str] = None
    inventory_uuid: str
    lot_id: Optional[str] = None
    estimated_quantity: Optional[float] = None
    current_output: float
    # sold, or used in another batch. None when the lot also holds stock from
    # elsewhere: what left it cannot then be tied to this batch
    already_left: Optional[float] = None
    # filled by a preview
    new_output: Optional[float] = None
    cost_per_unit: Optional[float] = None
    new_cost_per_unit: Optional[float] = None
    # change to the cost of the units that already left
    cost_change_of_left: Optional[float] = None
    # the lot would hold less than nothing
    goes_negative: bool = False


class BatchOutputRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    process_uuid: str
    output_status: OutputStatus
    cost_currency: Currency
    outputs: List[BatchOutputLine]
