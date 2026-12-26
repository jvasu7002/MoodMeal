"""Server-only account lifecycle and abuse reporting. Never accept a client UID."""
from datetime import datetime, timedelta, timezone
import time
from functools import lru_cache
from typing import Literal

import firebase_admin
from firebase_admin import auth, firestore
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter()
PROJECT = "moodmeal-b7a83"


@lru_cache
def admin():
    # Application Default Credentials, never a credential bundled with the app.
    return firebase_admin.initialize_app(options={"projectId": PROJECT}, name="moodmeal")


def identity(authorization: str = Header(default="")):
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token or len(token) > 8192:
        raise HTTPException(401, "Sign in again.")
    try:
        claims = auth.verify_id_token(token, app=admin(), check_revoked=True)
    except (auth.InvalidIdTokenError, auth.UserDisabledError, auth.UserNotFoundError, ValueError):
        raise HTTPException(401, "Sign in again.") from None
    except Exception:
        raise HTTPException(503, "Authentication temporarily unavailable.") from None
    if "/" in claims["uid"] or claims["uid"] in (".", ".."):
        raise HTTPException(403, "Invalid account.")
    return claims


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: Literal["Unsafe advice", "Offensive content", "Misleading information", "Other"]
    response: str = Field(min_length=1, max_length=8000)


@firestore.transactional
def save_report(tx, db, uid, report):
    if db.collection("deletionLocks").document(uid).get(transaction=tx).exists:
        raise HTTPException(409, "Account deletion pending.")
    profile = db.collection("users").document(uid)
    throttle = profile.collection("controls").document("report")
    last = throttle.get(transaction=tx)
    if last.exists and time.time() - last.get("sentAt").timestamp() < 15:
        raise HTTPException(429, "Wait a few seconds before reporting again.")
    tx.set(throttle, {"sentAt": firestore.SERVER_TIMESTAMP})
    tx.create(profile.collection("aiReports").document(), {
        **report.model_dump(), "status": "pending", "createdAt": firestore.SERVER_TIMESTAMP,
    })


@router.post("/reports", status_code=201)
def report_response(report: Report, claims=Depends(identity)):
    try:
        db = firestore.client(app=admin())
        save_report(db.transaction(), db, claims["uid"], report)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "Could not save report.") from None
    return {"submitted": True}


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: Literal["DELETE"]


def purge(uid, db, app):
    # Outside the user subtree so retries cannot reopen client writes mid-purge.
    lock = db.collection("deletionLocks").document(uid)
    lock.set({"requestedAt": firestore.SERVER_TIMESTAMP})
    user = db.collection("users").document(uid)
    db.recursive_delete(user)
    # BulkWriter can finish with individual failed writes. Never remove
    # the login if any document still exists under the locked account.
    if user.get().exists or next(user.collections(), None) is not None:
        raise RuntimeError("Account cleanup incomplete")
    try:
        auth.delete_user(uid, app=app)
    except auth.UserNotFoundError:
        pass
    # Old ID tokens remain usable in Firestore until expiration. Keep a short
    # denial marker. expiresAt is the earliest reviewed cleanup time.
    # Without managed TTL the marker stays until removed. Pending locks never expire.
    lock.set({"expiresAt": datetime.now(timezone.utc) + timedelta(hours=2)})


@router.post("/account/delete")
def delete_account(body: Confirmation, claims=Depends(identity)):
    if not 0 <= time.time() - claims.get("auth_time", 0) <= 300:
        raise HTTPException(403, "Sign in again to confirm deletion.")
    try:
        app = admin()
        purge(claims["uid"], firestore.client(app=app), app)
    except Exception:
        raise HTTPException(503, "Deletion incomplete. Retry or contact support.") from None
    return {"deleted": True}
