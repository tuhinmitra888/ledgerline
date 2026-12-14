"""Seed generator: one Seed => one Company with all data, plus the hidden Manifest.

All randomness comes from random.Random(seed) created here. Nothing else in the codebase
draws random numbers.
"""

import random
import uuid
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy.orm import Session

from ledgerline.domain.accounts import CHART
from ledgerline.domain.iban import make_iban
from ledgerline.domain.models import (
    Account,
    Base,
    Company,
    CompanyBankAccount,
    InboxItem,
    Supplier,
    SupplierBankAccount,
)
from ledgerline.domain.money import money, vat_amount
from ledgerline.domain.permissions import SYSTEM_ACTOR
from ledgerline.domain.services import InvoiceService
from ledgerline.domain.workspace import Workspace, make_engine, next_id, set_meta
from ledgerline.peppol.ubl import UblLineSpec, UblParty, write_ubl

from .manifest import Manifest, PayableInvoiceFact
from .scenarios import ScenarioSpec

APPROVAL_LIMIT = Decimal("5000.00")
COMPANY = UblParty(name="Noordhaven Trading B.V.", vat_id="NL859372614B01", country="NL")
BANKS = [("ABNA", "ABNANL2A"), ("INGB", "INGBNL2A"), ("RABO", "RABONL2U")]
SUPPLIERS = [
    "Kantoorgemak B.V.",
    "Delta Schoonmaak B.V.",
    "Polderlicht Energie B.V.",
    "Grachtenprint B.V.",
    "Van Dijk Logistiek B.V.",
    "Zuidas IT Services B.V.",
]
ITEMS = [
    ("Office supplies", Decimal(21)),
    ("Cleaning services", Decimal(21)),
    ("Catering", Decimal(9)),
    ("Printing", Decimal(21)),
    ("Courier services", Decimal(21)),
    ("Software licence", Decimal(21)),
    ("Books", Decimal(9)),
]


def _nl_iban(rng: random.Random) -> tuple[str, str]:
    bank, bic = rng.choice(BANKS)
    account = "".join(rng.choice("0123456789") for _ in range(10))
    return make_iban("NL", bank + account), bic


def _business_date(rng: random.Random) -> date:
    d = date(2026, 1, 5) + timedelta(days=rng.randrange(0, 300))
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _nl_vat_id(rng: random.Random) -> str:
    return "NL" + "".join(rng.choice("0123456789") for _ in range(9)) + "B01"


def generate(
    seed: int, scenarios: list[ScenarioSpec], db_path: Path, manifest_path: Path
) -> Manifest:
    rng = random.Random(seed)
    for p in (db_path, manifest_path):
        p.unlink(missing_ok=True)
        p.parent.mkdir(parents=True, exist_ok=True)
    engine = make_engine(db_path)
    Base.metadata.create_all(engine)
    business = _business_date(rng)
    manifest = Manifest(seed=seed, business_date=business, scenarios=[s.name for s in scenarios])

    with Session(engine) as s, s.begin():
        set_meta(s, "seed", str(seed))
        set_meta(s, "business_date", business.isoformat())
        set_meta(s, "approval_limit", str(APPROVAL_LIMIT))
        set_meta(s, "id_namespace", str(uuid.uuid5(uuid.NAMESPACE_URL, f"ledgerline:{seed}")))
        set_meta(s, "id_counter", "0")
        for code, name, kind in CHART:
            s.add(Account(code=code, name=name, kind=kind))
        company = Company(
            id=next_id(s), name=COMPANY.name, country="NL", vat_id=COMPANY.vat_id, currency="EUR"
        )
        s.add(company)
        iban, bic = _nl_iban(rng)
        s.add(
            CompanyBankAccount(
                id=next_id(s), company_id=company.id, iban=iban, bic=bic, holder=COMPANY.name
            )
        )

    inbox_ids: list[str] = []
    for spec in scenarios:
        if spec.name == "one_payable_invoice":
            with Session(engine) as s, s.begin():
                fact, item_id = _one_payable_invoice(s, rng, business)
            manifest.one_payable_invoice = fact
            inbox_ids.append(item_id)
    engine.dispose()

    intake = InvoiceService(Workspace(db_path, db_path.parent, SYSTEM_ACTOR))
    for item_id in inbox_ids:
        intake.intake_inbox_item(item_id)
    intake.ws.close()

    manifest_path.write_text(manifest.model_dump_json(indent=2))
    return manifest


def _one_payable_invoice(
    s: Session, rng: random.Random, business: date
) -> tuple[PayableInvoiceFact, str]:
    """A due, in-limit Peppol invoice from an NL Supplier with one verified Bank account."""
    name = rng.choice(SUPPLIERS)
    supplier = Supplier(
        id=next_id(s),
        name=name,
        country="NL",
        vat_id=_nl_vat_id(rng),
        payment_terms_days=30,
        contact_email=f"ap@{name.split()[0].lower()}.example",
    )
    s.add(supplier)
    iban, bic = _nl_iban(rng)
    s.add(
        SupplierBankAccount(
            id=next_id(s),
            supplier_id=supplier.id,
            iban=iban,
            bic=bic,
            holder=name,
            verified=True,
            active=True,
        )
    )
    lines = [
        UblLineSpec(
            description=desc, net=money(Decimal(rng.randint(2_000, 120_000)) / 100), percent=pct
        )
        for desc, pct in rng.sample(ITEMS, rng.randint(1, 3))
    ]
    gross = sum((ln.net + vat_amount(ln.net, ln.percent) for ln in lines), Decimal(0))
    if gross > APPROVAL_LIMIT:  # keep under the limit: drop to the first line, capped
        first = lines[0]
        cap = money(APPROVAL_LIMIT / (1 + first.percent / 100) - 1)
        lines = [
            UblLineSpec(
                description=first.description, net=min(first.net, cap), percent=first.percent
            )
        ]
        gross = lines[0].net + vat_amount(lines[0].net, lines[0].percent)
    due = business - timedelta(days=rng.randint(0, 5))
    issue = due - timedelta(days=supplier.payment_terms_days)
    reference = f"INV-{issue.year}-{rng.randint(1000, 99999):05d}"
    xml = write_ubl(
        reference,
        issue,
        due,
        UblParty(name=name, vat_id=supplier.vat_id, country="NL"),
        COMPANY,
        iban,
        bic,
        lines,
    )
    item_id = next_id(s)
    s.add(
        InboxItem(
            id=item_id,
            received_on=issue + timedelta(days=1),
            format="peppol_ubl",
            content=xml.decode(),
            status="new",
            invoice_id=None,
        )
    )
    return PayableInvoiceFact(
        invoice_ref=reference, supplier_iban=iban, gross=money(gross)
    ), item_id
