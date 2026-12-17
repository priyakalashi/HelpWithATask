from pydantic import BaseModel, Field
from uuid import UUID
from datetime import date, time
from decimal import Decimal
from typing import Optional

class NearbyVendorQuery(BaseModel):
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    category_id: Optional[UUID] = None

class BookingCreateRequest(BaseModel):
    customer_id: UUID
    vendor_service_id: UUID
    slot_id: UUID
    address_id: UUID
    notes: Optional[str] = None

class BookingResponse(BaseModel):
    booking_id: UUID
    status: str
    total_amount: Decimal
    completion_otp: str
    message: str

class VerifyOTPRequest(BaseModel):
    vendor_id: UUID
    otp: str = Field(..., min_length=4, max_length=4)
