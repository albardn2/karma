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


class ActualInput(BaseModel):
    """How much of one ingredient the batch really used. Ingredients left out
    keep what was recorded."""
    model_config = ConfigDict(extra="forbid")
    material_uuid: str
    # 0 is allowed: an ingredient that turned out not to be used at all
    quantity: float = Field(..., ge=0, allow_inf_nan=False)


class BatchOutputFinalize(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outputs: List[ActualOutput] = Field(min_length=1)
    inputs: List[ActualInput] = Field(default_factory=list)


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


class BatchInputLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    material_uuid: str
    material_name: Optional[str] = None
    unit: Optional[str] = None
    recorded_quantity: float
    # the most the batch can be said to have used: what it drew, plus what is
    # still in stock from lots that existed when it was made
    max_quantity: float
    # filled by a preview
    new_quantity: Optional[float] = None


class BatchOutputRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    process_uuid: str
    output_status: OutputStatus
    cost_currency: Currency
    outputs: List[BatchOutputLine]
    inputs: List[BatchInputLine] = Field(default_factory=list)
