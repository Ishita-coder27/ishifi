"""Statement staging, evidence extraction and local merchant matching."""

import csv
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from sklearn.feature_extraction.text import TfidfVectorizer
from sqlalchemy import select

from .finance import major, minor
from .models import Transaction
from .ocr import extract_amount, extract_date
from .risk_models import BankLine, Event, Receipt, Refund, Statement


def key(*values):
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()


def owned(db, cls, uid):
    return db.scalars(select(cls).where(cls.user_id == uid).order_by(cls.id.desc())).all()


def get(db, cls, uid, ident):
    row = db.scalar(select(cls).where(cls.id == ident, cls.user_id == uid))
    if not row:
        raise HTTPException(404, "Item unavailable")
    return row


def audit(db, uid, action, **details):
    db.add(Event(user_id=uid, action=action, detail=details))


def parse_date(raw):
    for pattern in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(raw.strip(), pattern).date()
        except ValueError:
            continue
    raise ValueError("Use YYYY-MM-DD or DD/MM/YYYY dates")


def amount(raw):
    try:
        value = Decimal(re.sub(r"[₹$€£,\s]", "", str(raw)))
        if not value.is_finite() or abs(value) > 10**10 or value.as_tuple().exponent < -2:
            raise ValueError
        return minor(value)
    except (ValueError, InvalidOperation):
        raise ValueError("Check amounts. Use at most two decimals.")


def parse_statement(text, symbol):
    """Signed Amount or distinct Debit/Credit. Reject ambiguous rows atomically."""
    reader = csv.DictReader(io.StringIO(text.strip().lstrip("\ufeff")))
    names = [n.strip().lower() for n in reader.fieldnames or []]
    if len(names) != len(set(names)) or "date" not in names:
        raise ValueError(
            "Expected a CSV header with Date, Description, Amount and optional Reference"
        )
    reader.fieldnames = names
    items = []
    for row in reader:
        if len(items) >= 3000 or None in row or None in row.values():
            raise ValueError("Malformed CSV or more than 3,000 rows")
        merchant = (
            row.get("description") or row.get("merchant") or row.get("narration") or ""
        ).strip()
        ref = (row.get("reference") or row.get("id") or "").strip()
        unit = row.get("currency", "").strip().upper()
        codes = {"₹": "INR", "$": "USD", "€": "EUR", "£": "GBP"}
        if unit and unit not in (symbol, codes.get(symbol)):
            raise ValueError("Currency differs from the account")
        for name in ("amount", "debit", "credit"):
            if any(c in row.get(name, "") and c != symbol for c in codes):
                raise ValueError("Currency symbol differs from the account")
        debit, credit = amount(row.get("debit") or 0), amount(row.get("credit") or 0)
        signed = row.get("amount", "").strip()
        if min(debit, credit) < 0 or (debit and credit) or (signed and (credit or debit)):
            raise ValueError("Use signed Amount or one positive Debit or Credit")
        cents = amount(signed) if signed else credit - debit
        day = parse_date(row["date"])
        if day > date.today() or not cents or not merchant or len(merchant) > 200 or len(ref) > 150:
            raise ValueError(
                f"Invalid date, description, reference or amount at row {reader.line_num}"
            )
        items.append((day, merchant, cents, ref))
    if not items:
        raise ValueError("No transactions in statement")
    return items


def document_text(file):
    data = file.file.read(4_000_001)
    if not data or len(data) > 4_000_000:
        raise ValueError("Choose a file under 4 MB")
    if data.startswith(b"%PDF"):
        from pypdf import PdfReader

        pdf = PdfReader(io.BytesIO(data))
        if pdf.is_encrypted or len(pdf.pages) > 12:
            raise ValueError("Use an unencrypted PDF with 12 pages or fewer")
        text = "\n".join((p.extract_text() or "") for p in pdf.pages)
        if not text.strip():
            raise ValueError("Use a text PDF, CSV or a receipt image for scanned documents")
    elif data.startswith((b"\x89PNG", b"\xff\xd8")):
        import pytesseract
        from PIL import Image

        im = Image.open(io.BytesIO(data))
        if im.width * im.height > 12_000_000:
            raise ValueError("Image is too large")
        text = pytesseract.image_to_string(im, timeout=12)
    else:
        text = data.decode("utf-8-sig")
    if len(text) > 750000:
        raise ValueError("File has too much text")
    return text.strip()


def statement_text(text):
    if text.splitlines() and "," in text.splitlines()[0]:
        return text
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Date", "Description", "Amount"])
    for row in text.splitlines():
        if not row.strip() or re.match(r"(?i)^\s*date\s+", row):
            continue
        result = re.fullmatch(
            r"\s*(\d{4}-\d\d-\d\d|\d\d/\d\d/\d{4})\s+(.+?)\s+([+-]?[\d,]+(?:\.\d{1,2})?)\s*", row
        )
        if not result:
            raise ValueError(
                "Unsupported statement layout. Use CSV or one date, description and signed amount per line."
            )
        writer.writerow(result.groups())
    return out.getvalue()


def normalize(text):
    return " ".join(re.findall(r"\w+", text.casefold()))[:200]


def similarities(query, candidates):
    if not candidates or not normalize(query):
        return [0.0] * len(candidates)
    matrix = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4)).fit_transform(
        [normalize(query), *[normalize(v) for v in candidates]]
    )
    return (matrix[1:] @ matrix[0].T).toarray().ravel().tolist()


def rank(merchant, day, cents, txs):
    options = [
        t
        for t in txs
        if abs((t.date.date() - day).days) <= 3
        and minor(t.amount) * (1 if t.type == "income" else -1) == cents
    ]
    scores = similarities(merchant, [t.note for t in options])
    return sorted(
        [
            {
                "id": t.id,
                "note": t.note,
                "date": t.date.date().isoformat(),
                "similarity": round(score, 4),
                "exact": day == t.date.date() and normalize(t.note) == normalize(merchant),
            }
            for t, score in zip(options, scores)
        ],
        key=lambda c: (c["exact"], c["similarity"]),
        reverse=True,
    )[:5]


def stage(db, user, items, opening=None, closing=None, account="main", matcher=rank):
    uid = user.id
    account = account.strip().lower()
    if (opening is None) != (closing is None):
        raise ValueError("Supply both balances or leave both blank")
    digest = key(account.strip().lower(), sorted(items))
    previous = db.scalar(select(Statement).where(Statement.user_id == uid, Statement.key == digest))
    if previous:
        audit(db, uid, "Statement replay skipped", statement=previous.id)
        return {"replayed": True, "id": previous.id, **previous.summary}
    diff = None if opening is None else opening + sum(i[2] for i in items) - closing
    batch = Statement(
        user_id=uid,
        key=digest,
        through=max(i[0] for i in items),
        start_balance=opening,
        end_balance=closing,
        difference=diff,
        summary={},
    )
    db.add(batch)
    db.flush()
    prior = owned(db, BankLine, uid)
    seen = {l.source_key: l for l in prior}
    linked = {l.transaction_id for l in prior}
    by_amount = defaultdict(list)
    for t in owned(db, Transaction, uid):
        if t.id not in linked:
            by_amount[minor(t.amount) * (1 if t.type == "income" else -1)].append(t)
    signatures = {(l.day, normalize(l.merchant), l.cents) for l in prior}
    counts = Counter()
    created = matched = skipped = 0
    pending = owned(db, Refund, uid)
    for day, merchant, cents, ref in items:
        sig = (day, normalize(merchant), cents)
        counts[sig] += 1
        source = (
            key(account, "ref", ref) if ref else key(account, "batch", digest, sig, counts[sig])
        )
        if source in seen:
            old = seen[source]
            if (old.day, normalize(old.merchant), old.cents) != sig or old.statement_id == batch.id:
                raise ValueError("Conflicting or repeated reference. Check the statement.")
            skipped += 1
            continue
        candidates = matcher(merchant, day, cents, by_amount[cents])
        repeated = sig in signatures
        signatures.add(sig)
        exact = [v for v in candidates if v["exact"]]
        can_link = len(exact) == 1 and not diff and not repeated and exact[0]["id"] not in linked
        status = "matched" if can_link else "review"
        txid = exact[0]["id"] if can_link else None
        reason = (
            "Balance mismatch"
            if diff
            else "Possible repeated charge"
            if repeated
            else "Exact date, merchant and amount"
            if can_link
            else "Verify merchant or date"
            if candidates
            else "No ledger match"
        )
        line = BankLine(
            user_id=uid,
            day=day,
            merchant=merchant,
            cents=cents,
            source_key=source,
            statement_id=batch.id,
            status=status,
            transaction_id=txid,
            reason=reason,
            suggestions=candidates,
        )
        if cents > 0 and not diff and not repeated:
            cases = [
                r
                for r in pending
                if normalize(r.merchant) == normalize(re.sub(r"(?i)\brefund\b", "", merchant))
                and get(db, BankLine, uid, r.purchase_id).day <= day
                and r.promised - sum(l.cents for l in seen.values() if l.refund_id == r.id) >= cents
            ]
            if len(cases) == 1 and re.search(r"(?i)\brefund\b", merchant):
                case = cases[0]
                case.revision += 1
                line.refund_id = case.id
                line.reason = "Refund linked by merchant and remaining amount"
        if txid:
            linked.add(txid)
            matched += 1
        db.add(line)
        seen[source] = line
        created += 1
    batch.summary = {
        "created": created,
        "matched": matched,
        "skipped": skipped,
        "review": created - matched,
    }
    audit(db, uid, "Statement staged", statement=batch.id, **batch.summary)
    db.flush()
    # Receipts can arrive before the corresponding bank debit.
    for doc in owned(db, Receipt, uid):
        if not doc.line_id and not doc.fields.get("manual"):
            doc.fields, doc.line_id = receipt_options(db, uid, doc.fields)
    db.flush()
    return {"id": batch.id, **batch.summary}


def receipt_fields(text):
    if len(text) > 20000:
        raise ValueError("Receipt too long")
    lines = [v.strip() for v in text.splitlines() if v.strip()]
    total = extract_amount(text)
    parts = {}
    for row in lines:
        match = re.match(
            r"(?i)^(sub\s*total|gst|tax|vat|discount)\s*[:\-]?\s*(?:₹|inr|rs\.?|\$)?\s*([\d,.]+)",
            row,
        )
        if match:
            name = match[1].lower().replace(" ", "")
            parts[name] = parts.get(name, 0) + amount(match[2])
    check = None
    if total and "subtotal" in parts:
        check = sum(parts.values()) - 2 * parts.get("discount", 0) == minor(total)
    raw = extract_date(text)
    try:
        day = parse_date(raw).isoformat() if raw else None
    except ValueError:
        day = None
    return {
        "merchant": lines[0][:80] if lines else "",
        "date": day,
        "total": total,
        "parts": {k: major(v) for k, v in parts.items()},
        "consistent": check,
        "evidence": [
            v[:100]
            for v in lines
            if re.match(r"(?i)^(subtotal|tax|gst|total|grand total|amount paid)\b", v)
        ][:8],
    }


def save_receipt(db, uid, text):
    fields = receipt_fields(text)
    digest = key(text.strip())
    existing = db.scalar(select(Receipt).where(Receipt.user_id == uid, Receipt.key == digest))
    if existing:
        return existing.id
    fields, link = receipt_options(db, uid, fields)
    doc = Receipt(user_id=uid, key=digest, line_id=link, fields=fields)
    db.add(doc)
    db.flush()
    audit(db, uid, "Receipt processed", receipt=doc.id, linked=link)
    return doc.id


def receipt_options(db, uid, fields):
    fields = dict(fields)
    possible = [
        l
        for l in owned(db, BankLine, uid)
        if l.cents == -minor(fields["total"] or 0)
        and (not fields["date"] or abs((l.day - date.fromisoformat(fields["date"])).days) <= 3)
    ]
    scores = similarities(fields["merchant"], [l.merchant for l in possible])
    options = sorted(
        [
            {"id": l.id, "merchant": l.merchant, "similarity": round(score, 3), "date": str(l.day)}
            for l, score in zip(possible, scores)
        ],
        key=lambda x: -x["similarity"],
    )[:5]
    fields["candidates"] = options
    link = (
        options[0]["id"]
        if len(options) == 1
        and options[0]["similarity"] == 1
        and fields["consistent"]
        and fields["date"]
        else None
    )
    return fields, link
