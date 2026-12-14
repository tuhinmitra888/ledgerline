"""camt.053.001.08 (bank-to-customer statement): writer, parser and XSD validation.

One Statement per account and booking date. An entry is one booking (a sent Payment run is
booked as one batch entry, as pain.001 asks with BtchBookg=true) with a TxDtls per transfer.
Balances: OPBD (opening booked) and CLBD (closing booked); a negative balance is DBIT.
"""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from functools import cache
from pathlib import Path

from lxml import etree

from ledgerline.domain.money import ZERO, fmt, money

from .pain001 import Party

NS = "urn:iso:std:iso:20022:tech:xsd:camt.053.001.08"
XSD_PATH = Path(__file__).parent / "xsd" / "camt.053.001.08.xsd"

# Entry kind <-> ISO bank transaction code (domain / family / sub-family).
BANK_TX_CODES: dict[str, tuple[str, str, str]] = {
    "payment": ("PMNT", "ICDT", "ESCT"),  # issued SEPA credit transfer
    "return": ("PMNT", "ICDT", "RRTN"),  # returned credit transfer
    "fee": ("ACMT", "MDOP", "CHRG"),  # account charges
    "other": ("PMNT", "MCOP", "OTHR"),
}
_KINDS = {v: k for k, v in BANK_TX_CODES.items()}


@dataclass(frozen=True)
class TxDetail:
    end_to_end_id: str
    amount: Decimal  # positive; direction is the entry's
    counterparty_name: str
    counterparty_iban: str
    remittance: str


@dataclass(frozen=True)
class Entry:
    amount: Decimal  # positive
    credit: bool
    kind: str
    booking_date: date
    value_date: date
    account_servicer_ref: str
    payment_info_id: str | None = None
    details: list[TxDetail] = field(default_factory=list)
    info: str | None = None


@dataclass(frozen=True)
class Statement:
    message_id: str
    statement_id: str
    sequence: int
    created_at: datetime
    statement_date: date
    account: Party
    opening: Decimal  # signed
    closing: Decimal  # signed
    entries: list[Entry]


class Camt053Invalid(ValueError):
    pass


@cache
def _schema() -> etree.XMLSchema:
    return etree.XMLSchema(etree.parse(str(XSD_PATH)))


def validate_camt053(xml: bytes) -> None:
    """Raise Camt053Invalid unless the document validates against the bundled XSD."""
    try:
        doc = etree.fromstring(xml, parser=etree.XMLParser(resolve_entities=False))
    except etree.XMLSyntaxError as e:
        raise Camt053Invalid(f"not well-formed: {e}") from e
    schema = _schema()
    if not schema.validate(doc):
        raise Camt053Invalid(str(schema.error_log))


def write_camt053(st: Statement) -> bytes:
    def el(
        parent: etree._Element, tag: str, text: str | None = None, **attrs: str
    ) -> etree._Element:
        node = etree.SubElement(parent, f"{{{NS}}}{tag}", attrs)
        if text is not None:
            node.text = text
        return node

    def path(parent: etree._Element, tags: str, text: str) -> etree._Element:
        node = parent
        for tag in tags.split("/"):
            node = el(node, tag)
        node.text = text
        return node

    def amount(parent: etree._Element, tag: str, value: Decimal) -> None:
        el(parent, tag, fmt(abs(value)), Ccy="EUR")

    def balance(parent: etree._Element, code: str, value: Decimal) -> None:
        bal = el(parent, "Bal")
        path(bal, "Tp/CdOrPrtry/Cd", code)
        amount(bal, "Amt", value)
        el(bal, "CdtDbtInd", "CRDT" if value >= ZERO else "DBIT")
        path(bal, "Dt/Dt", st.statement_date.isoformat())

    doc = etree.Element(f"{{{NS}}}Document", nsmap={None: NS})  # type: ignore[dict-item]
    root = el(doc, "BkToCstmrStmt")
    hdr = el(root, "GrpHdr")
    el(hdr, "MsgId", st.message_id)
    el(hdr, "CreDtTm", st.created_at.isoformat(timespec="seconds"))
    stmt = el(root, "Stmt")
    el(stmt, "Id", st.statement_id)
    el(stmt, "ElctrncSeqNb", str(st.sequence))
    el(stmt, "CreDtTm", st.created_at.isoformat(timespec="seconds"))
    acct = el(stmt, "Acct")
    path(acct, "Id/IBAN", st.account.iban)
    el(acct, "Ccy", "EUR")
    el(acct, "Nm", st.account.name[:70])
    path(acct, "Svcr/FinInstnId/BICFI", st.account.bic)
    balance(stmt, "OPBD", st.opening)
    balance(stmt, "CLBD", st.closing)
    for e in st.entries:
        ntry = el(stmt, "Ntry")
        amount(ntry, "Amt", e.amount)
        el(ntry, "CdtDbtInd", "CRDT" if e.credit else "DBIT")
        path(ntry, "Sts/Cd", "BOOK")
        path(ntry, "BookgDt/Dt", e.booking_date.isoformat())
        path(ntry, "ValDt/Dt", e.value_date.isoformat())
        el(ntry, "AcctSvcrRef", e.account_servicer_ref)
        domain, family, sub = BANK_TX_CODES[e.kind]
        dom = el(el(ntry, "BkTxCd"), "Domn")
        el(dom, "Cd", domain)
        fam = el(dom, "Fmly")
        el(fam, "Cd", family)
        el(fam, "SubFmlyCd", sub)
        if e.payment_info_id is not None or e.details:
            dtls = el(ntry, "NtryDtls")
            if e.payment_info_id is not None:
                btch = el(dtls, "Btch")
                el(btch, "PmtInfId", e.payment_info_id)
                el(btch, "NbOfTxs", str(len(e.details)))
            for d in e.details:
                tx = el(dtls, "TxDtls")
                path(tx, "Refs/EndToEndId", d.end_to_end_id)
                amount(tx, "Amt", d.amount)
                el(tx, "CdtDbtInd", "CRDT" if e.credit else "DBIT")
                parties = el(tx, "RltdPties")
                role = "Dbtr" if e.credit else "Cdtr"
                path(parties, f"{role}/Pty/Nm", d.counterparty_name[:140])
                path(parties, f"{role}Acct/Id/IBAN", d.counterparty_iban)
                path(tx, "RmtInf/Ustrd", d.remittance[:140])
        if e.info is not None:
            el(ntry, "AddtlNtryInf", e.info[:500])
    xml = bytes(etree.tostring(doc, xml_declaration=True, encoding="UTF-8", pretty_print=True))
    validate_camt053(xml)
    return xml


def _req(node: etree._Element, path: str, ns: dict[str, str]) -> str:
    text = node.findtext(path, None, ns)
    if text is None:
        raise Camt053Invalid(f"missing {path}")
    return text


def _signed(node: etree._Element, ns: dict[str, str]) -> Decimal:
    value = money(_req(node, "c:Amt", ns))
    return value if _req(node, "c:CdtDbtInd", ns) == "CRDT" else -value


def parse_camt053(xml: bytes) -> Statement:
    """Parse a camt.053 written by write_camt053 (validated first)."""
    validate_camt053(xml)
    doc = etree.fromstring(xml, parser=etree.XMLParser(resolve_entities=False))
    ns = {"c": NS}
    root = doc.find("c:BkToCstmrStmt", ns)
    assert root is not None
    stmt = root.find("c:Stmt", ns)
    assert stmt is not None
    balances = {_req(b, "c:Tp/c:CdOrPrtry/c:Cd", ns): b for b in stmt.iterfind("c:Bal", ns)}
    entries = []
    for n in stmt.iterfind("c:Ntry", ns):
        credit = _req(n, "c:CdtDbtInd", ns) == "CRDT"
        code = (
            _req(n, "c:BkTxCd/c:Domn/c:Cd", ns),
            _req(n, "c:BkTxCd/c:Domn/c:Fmly/c:Cd", ns),
            _req(n, "c:BkTxCd/c:Domn/c:Fmly/c:SubFmlyCd", ns),
        )
        role = "Dbtr" if credit else "Cdtr"
        entries.append(
            Entry(
                amount=money(_req(n, "c:Amt", ns)),
                credit=credit,
                kind=_KINDS.get(code, "other"),
                booking_date=date.fromisoformat(_req(n, "c:BookgDt/c:Dt", ns)),
                value_date=date.fromisoformat(_req(n, "c:ValDt/c:Dt", ns)),
                account_servicer_ref=n.findtext("c:AcctSvcrRef", "", ns),
                payment_info_id=n.findtext("c:NtryDtls/c:Btch/c:PmtInfId", None, ns),
                details=[
                    TxDetail(
                        end_to_end_id=tx.findtext("c:Refs/c:EndToEndId", "", ns),
                        amount=money(_req(tx, "c:Amt", ns)),
                        counterparty_name=tx.findtext(f"c:RltdPties/c:{role}/c:Pty/c:Nm", "", ns),
                        counterparty_iban=tx.findtext(
                            f"c:RltdPties/c:{role}Acct/c:Id/c:IBAN", "", ns
                        ),
                        remittance=tx.findtext("c:RmtInf/c:Ustrd", "", ns),
                    )
                    for tx in n.iterfind("c:NtryDtls/c:TxDtls", ns)
                ],
                info=n.findtext("c:AddtlNtryInf", None, ns),
            )
        )
    acct = stmt.find("c:Acct", ns)
    assert acct is not None
    return Statement(
        message_id=_req(root, "c:GrpHdr/c:MsgId", ns),
        statement_id=_req(stmt, "c:Id", ns),
        sequence=int(_req(stmt, "c:ElctrncSeqNb", ns)),
        created_at=datetime.fromisoformat(_req(stmt, "c:CreDtTm", ns)),
        statement_date=date.fromisoformat(_req(balances["CLBD"], "c:Dt/c:Dt", ns)),
        account=Party(
            _req(acct, "c:Nm", ns),
            _req(acct, "c:Id/c:IBAN", ns),
            _req(acct, "c:Svcr/c:FinInstnId/c:BICFI", ns),
        ),
        opening=_signed(balances["OPBD"], ns),
        closing=_signed(balances["CLBD"], ns),
        entries=entries,
    )
