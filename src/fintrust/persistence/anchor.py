"""External anchoring of the audit hash chain.

The in-database chain detects edits to individual events, but an attacker with full database write
access could rebuild the whole chain. Anchoring periodically signs the chain head (HMAC-SHA256 with a
key the database does not hold) and appends it to an external append-only log. In production the log
is WORM storage (e.g. S3 Object Lock / Azure immutable blob); here it is a JSON-lines file.
Verification proves that every anchored head still exists at the same position in the database.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from fintrust.config import get_settings
from fintrust.persistence.db import AuditEvent, utcnow, verify_audit_chain

_lock = threading.Lock()


def _sign(payload: dict[str, Any], key: str) -> str:
    msg = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(key.encode(), msg, hashlib.sha256).hexdigest()


def _read(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def anchor_audit_head(db: Session, reason: str = "manual") -> dict[str, Any]:
    """Sign the current chain head and append it to the external anchor log (append-only)."""
    s = get_settings()
    chain = verify_audit_chain(db)
    if not chain["valid"]:
        raise ValueError(f"Refusing to anchor a broken audit chain (broken at {chain['broken_at']})")
    head = db.execute(select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(1)).scalar_one_or_none()
    if head is None:
        raise ValueError("Audit log is empty; nothing to anchor")
    path = Path(s.audit_anchor_path)
    with _lock:
        prev = _read(path)
        payload = {
            "anchor_no": len(prev) + 1,
            "seq": head.seq,
            "event_id": head.event_id,
            "head_hash": head.hash,
            "events": chain["events_checked"],
            "anchored_at": utcnow().isoformat(),
            "reason": reason,
            "prev_anchor_sig": prev[-1]["signature"] if prev else None,
        }
        rec = {**payload, "signature": _sign(payload, s.audit_anchor_key)}
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:  # append-only
            f.write(json.dumps(rec, sort_keys=True) + "\n")
    return rec


def verify_anchors(db: Session) -> dict[str, Any]:
    """Check each anchor's signature and linkage, and that the anchored event still has the anchored hash."""
    s = get_settings()
    anchors = _read(Path(s.audit_anchor_path))
    prev_sig = None
    for a in anchors:
        payload = {k: v for k, v in a.items() if k != "signature"}
        if not hmac.compare_digest(_sign(payload, s.audit_anchor_key), a["signature"]) or a["prev_anchor_sig"] != prev_sig:
            return {
                "valid": False,
                "anchors_checked": a["anchor_no"] - 1,
                "problem": "anchor signature or linkage invalid",
                "anchor_no": a["anchor_no"],
            }
        ev = db.execute(select(AuditEvent).where(AuditEvent.seq == a["seq"])).scalar_one_or_none()
        if ev is None or ev.hash != a["head_hash"] or ev.event_id != a["event_id"]:
            return {
                "valid": False,
                "anchors_checked": a["anchor_no"] - 1,
                "problem": "anchored audit head no longer matches database",
                "anchor_no": a["anchor_no"],
            }
        prev_sig = a["signature"]
    chain = verify_audit_chain(db)
    return {"valid": chain["valid"], "anchors_checked": len(anchors), "latest_anchor": anchors[-1] if anchors else None, "chain": chain}
