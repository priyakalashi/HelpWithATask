from fastapi import FastAPI, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import text
from uuid import UUID
from app.database import get_db
from app.schemas import BookingCreateRequest, BookingResponse, VerifyOTPRequest
from app.services.booking_service import find_nearby_vendors, create_atomic_booking

app = FastAPI(title="Ambareesh Home Services Marketplace API")

@app.get("/vendors/nearby")
def get_nearby_vendors(
    lat: float,
    lng: float,
    category_id: UUID | None = None,
    db: Session = Depends(get_db)
):
    vendors = find_nearby_vendors(db, lat, lng, category_id)
    return {"count": len(vendors), "vendors": vendors}

@app.get("/vendors/{vendor_id}/slots")
def get_vendor_slots(vendor_id: UUID, slot_date: str, db: Session = Depends(get_db)):
    slots = db.execute(
        text("""
            SELECT id, slot_date, start_time, end_time
            FROM availability_slots
            WHERE vendor_id = :vendor_id
              AND slot_date = :slot_date
              AND (status = 'available' OR (status = 'held' AND held_until < NOW()))
            ORDER BY start_time ASC
        """),
        {"vendor_id": str(vendor_id), "slot_date": slot_date}
    ).mappings().all()
    return {"vendor_id": vendor_id, "date": slot_date, "available_slots": list(slots)}

@app.post("/bookings", response_model=BookingResponse)
def book_slot(req: BookingCreateRequest, db: Session = Depends(get_db)):
    booking = create_atomic_booking(db, req)
    return BookingResponse(
        booking_id=booking["id"],
        status=booking["status"],
        total_amount=booking["total_amount"],
        completion_otp=booking["completion_otp"],
        message="Slot confirmed. Share the 4-digit OTP with the vendor after service completion."
    )

@app.post("/bookings/{booking_id}/complete")
def complete_booking_with_otp(booking_id: UUID, req: VerifyOTPRequest, db: Session = Depends(get_db)):
    booking = db.execute(
        text("""
            SELECT id, vendor_id, status, completion_otp
            FROM bookings
            WHERE id = :booking_id
        """),
        {"booking_id": str(booking_id)}
    ).mappings().first()

    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found.")
    if str(booking["vendor_id"]) != str(req.vendor_id):
        raise HTTPException(status_code=403, detail="Unauthorized vendor.")
    if booking["status"] != "confirmed":
        raise HTTPException(status_code=400, detail=f"Cannot complete booking in '{booking['status']}' state.")
    if booking["completion_otp"] != req.otp:
        raise HTTPException(status_code=400, detail="Invalid completion OTP.")

    db.execute(
        text("UPDATE bookings SET status = 'completed', updated_at = NOW() WHERE id = :booking_id"),
        {"booking_id": str(booking_id)}
    )
    db.commit()
    return {"status": "completed", "message": "Job verified and marked complete."}
