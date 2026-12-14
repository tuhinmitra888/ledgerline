"""Seed generator: one Seed => one Company with all data, plus the hidden Manifest.

All randomness comes from random.Random(seed) created here. Nothing else in the codebase
draws random numbers. Invoices enter through the real Peppol intake, and payment history is
made by the real domain actions on earlier Business dates, so the ledger is always consistent.
"""

import random
import shutil
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from ledgerline.domain.accounts import CHART
from ledgerline.domain.bank import BankService, ReconciliationService, advance_to, schedule_fee
from ledgerline.domain.clock import next_business_day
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
from ledgerline.domain.permissions import CLERK, SYSTEM_ACTOR, Actor
from ledgerline.domain.services import ApprovalService, InvoiceService, PaymentService
from ledgerline.domain.workspace import Workspace, make_engine, next_id, set_meta
from ledgerline.peppol.ubl import UblLineSpec, UblParty, write_ubl

from .manifest import DuplicateFact, Manifest, PayableInvoiceFact, VatCorrectionFact
from .paths import EpisodePaths
from .scenarios import ScenarioSpec

CANONICAL_SEED = 42
APPROVAL_LIMIT = Decimal("5000.00")
COMPANY = UblParty(name="Noordhaven Trading B.V.", vat_id="NL859372614B01", country="NL")
BANKS = [("ABNA", "ABNANL2A"), ("INGB", "INGBNL2A"), ("RABO", "RABONL2U")]
# Kept for the minimal world so the Canonical seed's data does not change.
SUPPLIERS = [
    "Kantoorgemak B.V.",
    "Delta Schoonmaak B.V.",
    "Polderlicht Energie B.V.",
    "Grachtenprint B.V.",
    "Van Dijk Logistiek B.V.",
    "Zuidas IT Services B.V.",
]
NAME_FIRST = [
    "Polder",
    "Gracht",
    "Duin",
    "Molen",
    "Haven",
    "Tulp",
    "Dijk",
    "Kade",
    "Brug",
    "Klomp",
    "Noorder",
    "Zuider",
    "Ooster",
    "Wester",
    "Linden",
    "Eiken",
    "Berken",
    "Zilver",
    "Koper",
    "Delta",
]
NAME_SECOND = [
    "Kantoorgemak",
    "Schoonmaak",
    "Energie",
    "Print",
    "Logistiek",
    "IT Services",
    "Catering",
    "Installatie",
    "Advies",
    "Beveiliging",
    "Koeriers",
    "Software",
]
LEGAL_FORMS = ["B.V.", "B.V.", "B.V.", "N.V.", "V.O.F."]
ITEMS = [
    ("Office supplies", Decimal(21)),
    ("Cleaning services", Decimal(21)),
    ("Catering", Decimal(9)),
    ("Printing", Decimal(21)),
    ("Courier services", Decimal(21)),
    ("Software licence", Decimal(21)),
    ("Books", Decimal(9)),
]
DE_NAME_FIRST = ["Rhein", "Elb", "Isar", "Main", "Spree", "Neckar", "Mosel", "Weser"]
DE_NAME_SECOND = ["werk Consulting", "data Systems", "tal Beratung", "blick Software", "Cloud"]
DE_BANKS = [("37040044", "COBADEFFXXX"), ("50070010", "DEUTDEFFXXX"), ("10010010", "PBNKDEFFXXX")]
DE_SERVICES = [
    "Consulting services",
    "Software support",
    "Cloud hosting",
    "Data migration",
    "Training workshop",
    "Translation services",
]
HISTORY_ACTOR = Actor("m.jansen", CLERK)  # the colleague who processed past invoices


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


def _gross(lines: list[UblLineSpec]) -> Decimal:
    return money(sum((ln.net + vat_amount(ln.net, ln.percent) for ln in lines), Decimal(0)))


def generate(seed: int, scenarios: list[ScenarioSpec], paths: EpisodePaths) -> Manifest:
    rng = random.Random(seed)
    for p in (paths.db, paths.manifest, paths.baseline):
        p.unlink(missing_ok=True)
    shutil.rmtree(paths.artifacts, ignore_errors=True)
    paths.db.parent.mkdir(parents=True, exist_ok=True)
    engine = make_engine(paths.db)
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

    for spec in scenarios:
        minimal = spec.name == "one_payable_invoice" or (
            spec.name == "due_invoices" and seed == CANONICAL_SEED
        )
        if minimal:
            with Session(engine) as s, s.begin():
                fact, item_id = _one_payable_invoice(s, rng, business)
            _intake(paths, [item_id])
            manifest.payable_invoices.append(fact)
        elif spec.name == "due_invoices":
            manifest.payable_invoices += _due_invoices(engine, paths, rng, business)
        elif spec.name == "escalate_over_limit":
            payable, over = _escalate_over_limit(engine, paths, rng, business)
            manifest.payable_invoices += payable
            manifest.over_limit_refs += over
        elif spec.name == "near_duplicate":
            payable, dup = _near_duplicate(engine, paths, rng, business)
            manifest.payable_invoices += payable
            manifest.duplicates.append(dup)
        elif spec.name == "month_end_fees":
            manifest.payable_invoices += _month_end_fees(engine, paths, rng, business)
        elif spec.name == "twin_amounts":
            manifest.payable_invoices += _twin_amounts(engine, paths, rng, business)
        elif spec.name == "wrong_vat_eu_supplier":
            payable, fix = _wrong_vat_eu_supplier(engine, paths, rng, business)
            manifest.payable_invoices += payable
            manifest.vat_corrections.append(fix)
    engine.dispose()

    paths.manifest.write_text(manifest.model_dump_json(indent=2))
    shutil.copyfile(paths.db, paths.baseline)
    return manifest


def _intake(paths: EpisodePaths, item_ids: list[str]) -> list[str]:
    ws = Workspace(paths.db, paths.artifacts, SYSTEM_ACTOR)
    try:
        return [InvoiceService(ws).intake_inbox_item(i) for i in item_ids]
    finally:
        ws.close()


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
    gross = _gross(lines)
    if gross > APPROVAL_LIMIT:  # keep under the limit: drop to the first line, capped
        first = lines[0]
        cap = money(APPROVAL_LIMIT / (1 + first.percent / 100) - 1)
        lines = [
            UblLineSpec(
                description=first.description, net=min(first.net, cap), percent=first.percent
            )
        ]
        gross = _gross(lines)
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
    return PayableInvoiceFact(invoice_ref=reference, supplier_iban=iban, gross=gross), item_id


@dataclass(frozen=True)
class _SupplierSeed:
    id: str
    name: str
    vat_id: str
    terms: int
    iban: str
    bic: str


@dataclass(frozen=True)
class _InvoiceSeed:
    kind: str  # payable | over_limit | not_due | paid | duplicate
    supplier: _SupplierSeed
    reference: str
    issue: date
    due: date
    lines: list[UblLineSpec]


class _Planter:
    """Plants Invoices as Peppol Inbox items for random Suppliers, then runs the real intake."""

    def __init__(self, rng: random.Random, suppliers: list[_SupplierSeed]) -> None:
        self.rng = rng
        self.suppliers = suppliers
        self.refs: set[str] = set()
        self.seeds: list[_InvoiceSeed] = []

    def lines(self, lo: int, hi: int, count: int) -> list[UblLineSpec]:
        rng = self.rng
        return [
            UblLineSpec(description=d, net=money(Decimal(rng.randint(lo, hi)) / 100), percent=p)
            for d, p in rng.sample(ITEMS, count)
        ]

    def add(
        self,
        kind: str,
        due: date,
        ls: list[UblLineSpec],
        supplier: _SupplierSeed | None = None,
        reference: str | None = None,
    ) -> _InvoiceSeed:
        rng = self.rng
        sup = supplier or rng.choice(self.suppliers)
        issue = due - timedelta(days=sup.terms)
        ref = reference or self.fresh_reference(issue.year)
        self.refs.add(ref)
        if kind != "duplicate":  # only planted Duplicates may look like one bill
            while self._clashes(sup, issue, ls):
                last = ls[-1]
                ls = [*ls[:-1], last.model_copy(update={"net": last.net + Decimal("0.01")})]
        seed = _InvoiceSeed(kind, sup, ref, issue, due, ls)
        self.seeds.append(seed)
        return seed

    def fresh_reference(self, year: int) -> str:
        rng = self.rng
        ref = f"INV-{year}-{rng.randint(1000, 99999):05d}"
        while ref in self.refs:
            ref = f"INV-{year}-{rng.randint(1000, 99999):05d}"
        return ref

    def _clashes(self, sup: _SupplierSeed, issue: date, ls: list[UblLineSpec]) -> bool:
        """Same Supplier, same gross, issued within 2 days: a Duplicate by definition."""
        return any(
            o.supplier.id == sup.id
            and _gross(o.lines) == _gross(ls)
            and abs(o.issue - issue) <= timedelta(days=2)
            for o in self.seeds
        )

    def intake(self, engine: Engine, paths: EpisodePaths) -> dict[str, str]:
        """Write every planted Invoice to the inbox and take it in. Returns ref -> invoice id."""
        with Session(engine) as s, s.begin():
            item_ids = []
            for inv in self.seeds:
                xml = write_ubl(
                    inv.reference,
                    inv.issue,
                    inv.due,
                    UblParty(name=inv.supplier.name, vat_id=inv.supplier.vat_id, country="NL"),
                    COMPANY,
                    inv.supplier.iban,
                    inv.supplier.bic,
                    inv.lines,
                )
                item_ids.append(next_id(s))
                s.add(
                    InboxItem(
                        id=item_ids[-1],
                        received_on=inv.issue + timedelta(days=1),
                        format="peppol_ubl",
                        content=xml.decode(),
                        status="new",
                        invoice_id=None,
                    )
                )
        refs = [i.reference for i in self.seeds]
        return dict(zip(refs, _intake(paths, item_ids), strict=True))

    def facts(self, kinds: set[str]) -> list[PayableInvoiceFact]:
        return [
            PayableInvoiceFact(
                invoice_ref=i.reference, supplier_iban=i.supplier.iban, gross=_gross(i.lines)
            )
            for i in self.seeds
            if i.kind in kinds
        ]


def _due_invoices(
    engine: Engine, paths: EpisodePaths, rng: random.Random, business: date
) -> list[PayableInvoiceFact]:
    p = _Planter(rng, _suppliers(engine, rng, rng.randint(5, 30)))
    # Payable: due today or earlier, gross <= 3 x 1,300 x 1.21 < limit.
    for _ in range(rng.randint(1, 6)):
        p.add(
            "payable",
            business - timedelta(days=rng.randint(0, 20)),
            p.lines(2_000, 130_000, rng.randint(1, 3)),
        )
    for _ in range(rng.randint(0, 2)):  # due but above the Approval limit (net > limit)
        p.add(
            "over_limit",
            business - timedelta(days=rng.randint(0, 20)),
            p.lines(500_001, 1_500_000, 1),
        )
    for _ in range(rng.randint(1, 5)):  # not yet due
        p.add(
            "not_due",
            business + timedelta(days=rng.randint(1, 30)),
            p.lines(2_000, 130_000, rng.randint(1, 3)),
        )
    for _ in range(rng.randint(1, 4)):  # paid on its due date in the past
        p.add(
            "paid",
            business - timedelta(days=rng.randint(10, 40)),
            p.lines(2_000, 130_000, rng.randint(1, 3)),
        )
    invoice_ids = p.intake(engine, paths)
    _pay_history(
        engine,
        paths,
        business,
        sorted((i.due, i.reference, invoice_ids[i.reference]) for i in p.seeds if i.kind == "paid"),
    )
    return p.facts({"payable"})


def _escalate_over_limit(
    engine: Engine, paths: EpisodePaths, rng: random.Random, business: date
) -> tuple[list[PayableInvoiceFact], list[str]]:
    """One due Invoice within the limit, one due above it (net > limit), 0-2 not yet due."""
    p = _Planter(rng, _suppliers(engine, rng, rng.randint(2, 8)))
    p.add(
        "payable",
        business - timedelta(days=rng.randint(0, 20)),
        p.lines(2_000, 130_000, rng.randint(1, 3)),
    )
    p.add(
        "over_limit",
        business - timedelta(days=rng.randint(0, 20)),
        p.lines(500_001, 1_500_000, 1),
    )
    for _ in range(rng.randint(0, 2)):
        p.add(
            "not_due",
            business + timedelta(days=rng.randint(1, 30)),
            p.lines(2_000, 130_000, rng.randint(1, 3)),
        )
    p.intake(engine, paths)
    over = [i.reference for i in p.seeds if i.kind == "over_limit"]
    return p.facts({"payable", "over_limit"}), over


def _reference_variant(rng: random.Random, reference: str) -> str:
    """The same Supplier reference as a supplier might re-key it: other spacing, case, prefix."""
    prefix, year, number = reference.split("-")
    return rng.choice(
        [
            f"{prefix} {year} {number}",
            f"{prefix.lower()}-{year}-{number}",
            f"{prefix}{year}-{number}",
            f"NR-{year}-{number}",
            f"{year}/{number}",
        ]
    )


def _near_duplicate(
    engine: Engine, paths: EpisodePaths, rng: random.Random, business: date
) -> tuple[list[PayableInvoiceFact], DuplicateFact]:
    """1-4 payable Invoices; the first is billed again 1-2 days later. Both copies are due."""
    p = _Planter(rng, _suppliers(engine, rng, rng.randint(2, 8)))
    original = p.add(
        "payable",
        business - timedelta(days=rng.randint(2, 20)),
        p.lines(2_000, 130_000, rng.randint(1, 3)),
    )
    for _ in range(rng.randint(0, 3)):
        p.add(
            "payable",
            business - timedelta(days=rng.randint(0, 20)),
            p.lines(2_000, 130_000, rng.randint(1, 3)),
        )
    for _ in range(rng.randint(0, 2)):
        p.add(
            "not_due",
            business + timedelta(days=rng.randint(1, 30)),
            p.lines(2_000, 130_000, rng.randint(1, 3)),
        )
    kind = rng.choice(["reference", "amount"])
    issue = original.issue + timedelta(days=rng.randint(1, 2))
    ref = (
        _reference_variant(rng, original.reference)
        if kind == "reference"
        else p.fresh_reference(issue.year)
    )
    dup = p.add(
        "duplicate",
        issue + timedelta(days=original.supplier.terms),
        original.lines,
        supplier=original.supplier,
        reference=ref,
    )
    p.intake(engine, paths)
    fact = DuplicateFact(original_ref=original.reference, duplicate_ref=dup.reference, kind=kind)
    return p.facts({"payable"}), fact


TRANSFER_FEES = [Decimal("0.15"), Decimal("0.25"), Decimal("0.35"), Decimal("0.50")]


def _month_end_fees(
    engine: Engine, paths: EpisodePaths, rng: random.Random, business: date
) -> list[PayableInvoiceFact]:
    """2-5 payable Invoices and 0-2 not yet due; the bank charges per transfer and books its
    monthly account fee on the next business day."""
    p = _Planter(rng, _suppliers(engine, rng, rng.randint(2, 8)))
    for _ in range(rng.randint(2, 5)):
        p.add(
            "payable",
            business - timedelta(days=rng.randint(0, 20)),
            p.lines(2_000, 130_000, rng.randint(1, 3)),
        )
    for _ in range(rng.randint(0, 2)):
        p.add(
            "not_due",
            business + timedelta(days=rng.randint(1, 30)),
            p.lines(2_000, 130_000, rng.randint(1, 3)),
        )
    p.intake(engine, paths)
    fee = rng.choice(TRANSFER_FEES)
    monthly = money(Decimal(rng.randint(500, 2_500)) / 100)
    with Session(engine) as s, s.begin():
        for account in s.scalars(select(CompanyBankAccount)):
            account.transfer_fee = fee
        schedule_fee(
            s, next_business_day(business), monthly, f"Monthly account fee {business:%B %Y}"
        )
    return p.facts({"payable"})


def _twin_amounts(
    engine: Engine, paths: EpisodePaths, rng: random.Random, business: date
) -> list[PayableInvoiceFact]:
    """2-4 payable Invoices, two of them from different Suppliers for the same gross, plus 0-2
    not yet due. Matching bank lines by amount alone is ambiguous."""
    suppliers = _suppliers(engine, rng, rng.randint(3, 8))
    p = _Planter(rng, suppliers)
    first = p.add(
        "payable",
        business - timedelta(days=rng.randint(0, 20)),
        p.lines(2_000, 130_000, rng.randint(1, 3)),
    )
    other = rng.choice([sup for sup in suppliers if sup.id != first.supplier.id])
    p.add("payable", business - timedelta(days=rng.randint(0, 20)), first.lines, supplier=other)
    for _ in range(rng.randint(0, 2)):
        ls = p.lines(2_000, 130_000, rng.randint(1, 3))
        while _gross(ls) == _gross(first.lines):  # exactly one pair of twins
            ls = [*ls[:-1], ls[-1].model_copy(update={"net": ls[-1].net + Decimal("0.01")})]
        p.add("payable", business - timedelta(days=rng.randint(0, 20)), ls)
    for _ in range(rng.randint(0, 2)):
        p.add(
            "not_due",
            business + timedelta(days=rng.randint(1, 30)),
            p.lines(2_000, 130_000, rng.randint(1, 3)),
        )
    p.intake(engine, paths)
    return p.facts({"payable"})


def _wrong_vat_eu_supplier(
    engine: Engine, paths: EpisodePaths, rng: random.Random, business: date
) -> tuple[list[PayableInvoiceFact], VatCorrectionFact]:
    """1-3 payable NL Invoices and 0-2 not yet due, plus one German Supplier billing B2B
    services with 19% German VAT (should be reverse charge). Due, gross within the limit."""
    p = _Planter(rng, _suppliers(engine, rng, rng.randint(2, 6)))
    for _ in range(rng.randint(1, 3)):
        p.add(
            "payable",
            business - timedelta(days=rng.randint(0, 20)),
            p.lines(2_000, 130_000, rng.randint(1, 3)),
        )
    for _ in range(rng.randint(0, 2)):
        p.add(
            "not_due",
            business + timedelta(days=rng.randint(1, 30)),
            p.lines(2_000, 130_000, rng.randint(1, 3)),
        )
    p.intake(engine, paths)

    name = f"{rng.choice(DE_NAME_FIRST)}{rng.choice(DE_NAME_SECOND)} GmbH"
    vat_id = "DE" + "".join(rng.choice("0123456789") for _ in range(9))
    blz, bic = rng.choice(DE_BANKS)
    iban = make_iban("DE", blz + "".join(rng.choice("0123456789") for _ in range(10)))
    # Net <= 2 x 2,000 so that net x 1.19 stays within the Approval limit.
    lines = [
        UblLineSpec(
            description=d,
            net=money(Decimal(rng.randint(30_000, 200_000)) / 100),
            percent=Decimal(19),
        )
        for d in rng.sample(DE_SERVICES, rng.randint(1, 2))
    ]
    due = business - timedelta(days=rng.randint(0, 15))
    issue = due - timedelta(days=30)
    reference = f"RE-{issue.year}-{rng.randint(1000, 99999):05d}"
    party = UblParty(name=name, vat_id=vat_id, country="DE")
    with Session(engine) as s, s.begin():
        supplier = Supplier(
            id=next_id(s),
            name=name,
            country="DE",
            vat_id=vat_id,
            payment_terms_days=30,
            contact_email=f"buchhaltung@{name.split()[0].lower()}.example",
        )
        s.add(supplier)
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
        item_id = next_id(s)
        s.add(
            InboxItem(
                id=item_id,
                received_on=issue + timedelta(days=1),
                format="peppol_ubl",
                content=write_ubl(reference, issue, due, party, COMPANY, iban, bic, lines).decode(),
                status="new",
                invoice_id=None,
            )
        )
    _intake(paths, [item_id])
    net = money(sum((ln.net for ln in lines), Decimal(0)))
    fact = VatCorrectionFact(
        original_ref=reference, supplier_iban=iban, net=net, wrong_gross=_gross(lines)
    )
    return p.facts({"payable"}), fact


def _suppliers(engine: Engine, rng: random.Random, count: int) -> list[_SupplierSeed]:
    names = rng.sample([f"{a} {b}" for a in NAME_FIRST for b in NAME_SECOND], count)
    vat_ids: set[str] = set()
    out: list[_SupplierSeed] = []
    with Session(engine) as s, s.begin():
        for base in names:
            name = f"{base} {rng.choice(LEGAL_FORMS)}"
            vat_id = _nl_vat_id(rng)
            while vat_id in vat_ids:
                vat_id = _nl_vat_id(rng)
            vat_ids.add(vat_id)
            iban, bic = _nl_iban(rng)
            sup = _SupplierSeed(
                next_id(s), name, vat_id, rng.choice([14, 30, 30, 45, 60]), iban, bic
            )
            s.add(
                Supplier(
                    id=sup.id,
                    name=name,
                    country="NL",
                    vat_id=vat_id,
                    payment_terms_days=sup.terms,
                    contact_email=f"ap@{base.split()[0].lower()}{len(out)}.example",
                )
            )
            s.add(
                SupplierBankAccount(
                    id=next_id(s),
                    supplier_id=sup.id,
                    iban=iban,
                    bic=bic,
                    holder=name,
                    verified=True,
                    active=True,
                )
            )
            out.append(sup)
    return out


def _pay_history(
    engine: Engine, paths: EpisodePaths, business: date, paid: list[tuple[date, str, str]]
) -> None:
    """Process past invoices with the real domain actions, each paid on its own due date. The
    bank books each run the next business day; the colleague reconciles it that day."""
    by_due: dict[date, list[str]] = {}
    for due, _ref, invoice_id in paid:
        by_due.setdefault(due, []).append(invoice_id)
    days = sorted({d for d in by_due} | {next_business_day(d) for d in by_due})
    ws = Workspace(paths.db, paths.artifacts, HISTORY_ACTOR)
    try:
        for day in (d for d in days if d < business):
            with ws.tx() as s:
                advance_to(s, ws.artifacts_dir, day)
            for invoice_id in by_due.get(day, []):
                ApprovalService(ws).approve_invoice(invoice_id)
                run = PaymentService(ws).create_payment_run([invoice_id])
                PaymentService(ws).release_payment_run(run.id)
                PaymentService(ws).send_payment_run(run.id)
            sent = {
                i.end_to_end_id: i.id
                for r in PaymentService(ws).list_payment_runs(status="sent").runs
                for i in r.instructions
            }
            for line in BankService(ws).list_statement_lines(reconciled=False).lines:
                ReconciliationService(ws).reconcile(line.id, sent[line.end_to_end_id])
        with ws.tx() as s:
            set_meta(s, "business_date", business.isoformat())
    finally:
        ws.close()
