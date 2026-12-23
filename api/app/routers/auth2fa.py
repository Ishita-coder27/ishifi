"""Two-factor authentication and advanced security features."""

import secrets, json, ast, hashlib
import qrcode
import io
import base64
import pyotp
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session
from fastapi import APIRouter, Depends, HTTPException, Response

from ..database import get_db
from ..models import User, TwoFactorAuth, AuditLog
from ..schemas import TwoFactorSetupOut, TwoFactorVerifyIn, TwoFactorEnableIn
from ..security import current_user, sign_access, set_refresh_cookie, rate_limit
from sqlalchemy import update

router = APIRouter(prefix="/api/auth/2fa", tags=["2fa"])


def log_audit(db: Session, user_id: int, action: str, status: str = "success", error: str = None):
    """Helper to log actions"""
    log = AuditLog(
        user_id=user_id,
        action=action,
        resource_type="auth",
        status=status,
        error_message=error
    )
    db.add(log)
    db.commit()


def digest(code):
    return hashlib.sha256(code.upper().encode()).hexdigest()


def check_factor(db, factor, code):
    if len(code) == 6 and code.isdigit() and pyotp.TOTP(factor.secret).verify(code):
        return
    if len(code) in (8,16):
        previous = factor.backup_codes
        # Migrate legacy one-use recovery codes on redemption.
        codes = [digest(c) if len(c) == 8 else c for c in ast.literal_eval(previous)]
        if digest(code) in codes:
            codes.remove(digest(code))
            changed = db.execute(update(TwoFactorAuth).where(
                TwoFactorAuth.id == factor.id, TwoFactorAuth.backup_codes == previous
            ).values(backup_codes=json.dumps(codes)))
            if changed.rowcount == 1:
                log_audit(db, factor.user_id, "recovery_used")
                return
    log_audit(db, factor.user_id, "2fa_verify_failed", "failed")
    raise HTTPException(401, "Invalid authenticator or recovery code")


def rotate(db, user, response):
    user.token_version += 1
    db.commit()
    set_refresh_cookie(response, user)
    return {"accessToken": sign_access(user)}


@router.post("/setup", response_model=TwoFactorSetupOut)
def setup_2fa(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Generate 2FA secret and QR code"""

    if user.email == "demo@aurum.app":
        raise HTTPException(403,"Use a personal test account to enroll in two-factor authentication.")
    # Check if already set up
    existing = db.execute(
        select(TwoFactorAuth).where(TwoFactorAuth.user_id == user.id)
    ).scalar()
    if existing and existing.enabled:
        raise HTTPException(status_code=400, detail="2FA already enabled for this account")

    # Generate secret
    secret = pyotp.random_base32()

    # Generate QR code
    totp = pyotp.TOTP(secret)
    qr_uri = totp.provisioning_uri(name=user.email, issuer_name="IshiFi")

    qr = qrcode.QRCode(version=1, box_size=10, border=5)
    qr.add_data(qr_uri)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")

    # Convert to data URI
    img_byte_arr = io.BytesIO()
    img.save(img_byte_arr, format="PNG")
    img_byte_arr.seek(0)
    img_base64 = base64.b64encode(img_byte_arr.getvalue()).decode()
    qr_code = f"data:image/png;base64,{img_base64}"

    # Generate backup codes
    backup_codes = [secrets.token_hex(8).upper() for _ in range(10)]

    # Save temporarily (not enabled yet)
    tfa = db.execute(
        select(TwoFactorAuth).where(TwoFactorAuth.user_id == user.id)
    ).scalar()

    if tfa:
        tfa.secret = secret
        tfa.backup_codes = json.dumps([digest(c) for c in backup_codes])
    else:
        tfa = TwoFactorAuth(
            user_id=user.id,
            secret=secret,
            backup_codes=json.dumps([digest(c) for c in backup_codes])
        )
        db.add(tfa)

    db.commit()
    log_audit(db, user.id, "2fa_setup_initiated")

    return TwoFactorSetupOut(
        secret=secret,
        qr_code=qr_code,
        backup_codes=backup_codes
    )


@router.post("/enable")
def enable_2fa(response: Response, body: TwoFactorEnableIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Verify code and enable 2FA"""

    tfa = db.execute(
        select(TwoFactorAuth).where(TwoFactorAuth.user_id == user.id)
    ).scalar()

    if not tfa or not tfa.secret or tfa.enabled:
        raise HTTPException(status_code=400, detail="Please set up 2FA first")

    # Verify code
    totp = pyotp.TOTP(tfa.secret)
    if not totp.verify(body.code):
        log_audit(db, user.id, "2fa_enable_failed", "failed", "Invalid code")
        raise HTTPException(status_code=400, detail="Invalid verification code")

    # Enable 2FA
    tfa.enabled = True
    tfa.verified_at = datetime.now(timezone.utc)
    db.commit()

    log_audit(db, user.id, "2fa_enabled")

    return rotate(db, user, response)


@router.post("/verify")
def verify_2fa_code(body: TwoFactorVerifyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Verify 2FA code during login"""

    tfa = db.execute(
        select(TwoFactorAuth).where(TwoFactorAuth.user_id == user.id)
    ).scalar()

    if not tfa or not tfa.enabled:
        raise HTTPException(status_code=400, detail="2FA not enabled")

    # Verify TOTP code
    totp = pyotp.TOTP(tfa.secret)
    if not totp.verify(body.code):
        log_audit(db, user.id, "2fa_verify_failed", "failed", "Invalid code")
        raise HTTPException(status_code=401, detail="Invalid 2FA code")

    log_audit(db, user.id, "2fa_verified")
    return {"message": "2FA code verified", "valid": True}


@router.post("/disable", dependencies=[rate_limit(8,300)])
def disable_2fa(response: Response, body: TwoFactorVerifyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Disable 2FA"""

    tfa = db.execute(
        select(TwoFactorAuth).where(TwoFactorAuth.user_id == user.id)
    ).scalar()

    if not tfa:
        raise HTTPException(status_code=400, detail="2FA not set up")

    if not tfa.enabled:
        raise HTTPException(400, "Already disabled")
    check_factor(db, tfa, body.code)
    tfa.backup_codes = "[]"
    tfa.enabled = False
    tfa.secret = None
    tfa.verified_at = None
    db.commit()

    log_audit(db, user.id, "2fa_disabled")
    return rotate(db, user, response)


@router.get("/status")
def get_2fa_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Get 2FA status for current user"""

    tfa = db.execute(
        select(TwoFactorAuth).where(TwoFactorAuth.user_id == user.id)
    ).scalar()

    if not tfa:
        return {"enabled": False, "method": None}

    return {
        "enabled": tfa.enabled,
        "method": tfa.method,
        "verified_at": tfa.verified_at
    }


@router.post("/revoke-others")
def revoke(response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return rotate(db, user, response)
