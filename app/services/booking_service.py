import random
from decimal import Decimal
from uuid import UUID
from sqlalchemy import text
from sqlalchemy.orm import Session
from fastapi import HTTPException

PLATFORM_FEE_PERCENT = Decimal("0.15")  # 15% commission

def find_nearby_vendors(db: Session, lat: float, lng: float, category_id: UUID | None = None):
    query = """
        SELECT DISTINCT
            v.id AS vendor_id,
            v.business_name,
            v.avg_rating,
            v.total_reviews,
            ROUND((ST_Distance(v.base_location, ST_MakePoint(:lng, :lat)::geography) / 1000)::numeric, 2) AS distance_km
        FROM vendors v
        JOIN vendor_services vs ON vs.vendor_id = v.id
        WHERE v.is_verified = TRUE
          AND vs.is_active = TRUE
          AND ST_DWithin(
              v.base_location,
              ST_MakePoint(:lng, :lat)::geography,
              v.service_radius_km * 1000
          )
    """
    params = {"lat": lat, "lng": lng}
    
    if category_id:
        query += " AND vs.category_id = :category_id"
        params["category_id"] = str(category_id)
        
    query += " ORDER BY distance_km ASC;"
    
    result = db.execute(text(query), params).mappings().all()
    return list(result)


def create_atomic_booking(db: Session, req):
    try:
        # 1. Lock the slot row so concurrent requests wait until this transaction finishes
        slot = db.execute(
            text("""
                SELECT id, vendor_id, status, held_until
                FROM availability_slots
                WHERE id = :slot_id
                FOR UPDATE
            """),
            {"slot_id": str(req.slot_id)}
        ).mappings().first()

        if not slot:
            raise HTTPException(status_code=404, detail="Time slot not found.")

        # 2. Check if slot is available (or if a previous checkout hold expired)
        is_expired_hold = db.execute(
            text("SELECT (:status = 'held' AND :held_until < NOW())"),
            {"status": slot["status"], "held_until": slot["held_until"]}
        ).scalar()

        if slot["status"] != "available" and not is_expired_hold:
            raise HTTPException(status_code=409, detail="This time slot is no longer available.")

        # 3. Fetch service price and confirm vendor owns the service
        service = db.execute(
            text("""
                SELECT price, vendor_id
                FROM vendor_services
                WHERE id = :service_id AND is_active = TRUE
            """),
            {"service_id": str(req.vendor_service_id)}
        ).mappings().first()

        if not service or service["vendor_id"] != slot["vendor_id"]:
            raise HTTPException(status_code=400, detail="Invalid service for this vendor.")

        # 4. Calculate commission & generate 4-digit doorstep OTP
        total_amount = Decimal(service["price"])
        platform_fee = (total_amount * PLATFORM_FEE_PERCENT).quantize(Decimal("0.01"))
        vendor_payout = total_amount - platform_fee
        otp = f"{random.randint(1000, 9999)}"

        # 5. Mark slot as booked (or 'held' if waiting for Razorpay webhook)
        db.execute(
            text("""
                UPDATE availability_slots
                SET status = 'booked', held_until = NULL
                WHERE id = :slot_id
            """),
            {"slot_id": str(req.slot_id)}
        )

        # 6. Insert booking record
        booking = db.execute(
            text("""
                INSERT INTO bookings (
                    customer_id, vendor_id, vendor_service_id, slot_id, address_id,
                    total_amount, platform_fee, vendor_payout, status, completion_otp, notes
                )
                VALUES (
                    :customer_id, :vendor_id, :vendor_service_id, :slot_id, :address_id,
                    :total_amount, :platform_fee, :vendor_payout, 'confirmed', :otp, :notes
                )
                RETURNING id, status, total_amount, completion_otp
            """),
            {
                "customer_id": str(req.customer_id),
                "vendor_id": str(slot["vendor_id"]),
                "vendor_service_id": str(req.vendor_service_id),
                "slot_id": str(req.slot_id),
                "address_id": str(req.address_id),
                "total_amount": total_amount,
                "platform_fee": platform_fee,
                "vendor_payout": vendor_payout,
                "otp": otp,
                "notes": req.notes,
            }
        ).mappings().first()

        db.commit()
        return booking

    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Booking failed: {str(e)}")
