"""pain.001.001.09 (SEPA credit transfer initiation): writer, reader and XSD validation."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from functools import cache
from pathlib import Path

from lxml import etree

from ledgerline.domain.money import fmt, money

NS = "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"
XSD_PATH = Path(__file__).parent / "xsd" / "pain.001.001.09.xsd"
MAX_REMITTANCE = 140


@dataclass(frozen=True)
class Party:
    name: str
    iban: str
    bic: str


@dataclass(frozen=True)
class Transfer:
    end_to_end_id: str
    amount: Decimal
    creditor: Party
    remittance: str


@dataclass(frozen=True)
class Initiation:
    message_id: str
    payment_info_id: str
    created_at: datetime
    execution_date: date
    debtor: Party
    transfers: list[Transfer]


class Pain001Invalid(ValueError):
    pass


@cache
def _schema() -> etree.XMLSchema:
    return etree.XMLSchema(etree.parse(str(XSD_PATH)))


def validate_pain001(xml: bytes) -> None:
    """Raise Pain001Invalid unless the document validates against the bundled XSD."""
    try:
        doc = etree.fromstring(xml, parser=etree.XMLParser(resolve_entities=False))
    except etree.XMLSyntaxError as e:
        raise Pain001Invalid(f"not well-formed: {e}") from e
    schema = _schema()
    if not schema.validate(doc):
        raise Pain001Invalid(str(schema.error_log))


def write_pain001(ini: Initiation) -> bytes:
    def el(
        parent: etree._Element, tag: str, text: str | None = None, **attrs: str
    ) -> etree._Element:
        node = etree.SubElement(parent, f"{{{NS}}}{tag}", attrs)
        if text is not None:
            node.text = text
        return node

    def path(parent: etree._Element, tags: str, text: str) -> None:
        node = parent
        for tag in tags.split("/"):
            node = el(node, tag)
        node.text = text

    total = money(sum((t.amount for t in ini.transfers), Decimal(0)))
    n = str(len(ini.transfers))
    doc = etree.Element(f"{{{NS}}}Document", nsmap={None: NS})  # type: ignore[dict-item]
    root = el(doc, "CstmrCdtTrfInitn")
    hdr = el(root, "GrpHdr")
    el(hdr, "MsgId", ini.message_id)
    el(hdr, "CreDtTm", ini.created_at.isoformat(timespec="seconds"))
    el(hdr, "NbOfTxs", n)
    el(hdr, "CtrlSum", fmt(total))
    path(hdr, "InitgPty/Nm", ini.debtor.name)
    pmt = el(root, "PmtInf")
    el(pmt, "PmtInfId", ini.payment_info_id)
    el(pmt, "PmtMtd", "TRF")
    el(pmt, "BtchBookg", "true")
    el(pmt, "NbOfTxs", n)
    el(pmt, "CtrlSum", fmt(total))
    path(pmt, "PmtTpInf/SvcLvl/Cd", "SEPA")
    path(pmt, "ReqdExctnDt/Dt", ini.execution_date.isoformat())
    path(pmt, "Dbtr/Nm", ini.debtor.name)
    path(pmt, "DbtrAcct/Id/IBAN", ini.debtor.iban)
    path(pmt, "DbtrAgt/FinInstnId/BICFI", ini.debtor.bic)
    el(pmt, "ChrgBr", "SLEV")
    for t in ini.transfers:
        tx = el(pmt, "CdtTrfTxInf")
        path(tx, "PmtId/EndToEndId", t.end_to_end_id)
        el(el(tx, "Amt"), "InstdAmt", fmt(t.amount), Ccy="EUR")
        path(tx, "CdtrAgt/FinInstnId/BICFI", t.creditor.bic)
        path(tx, "Cdtr/Nm", t.creditor.name[:140])
        path(tx, "CdtrAcct/Id/IBAN", t.creditor.iban)
        path(tx, "RmtInf/Ustrd", t.remittance[:MAX_REMITTANCE])
    xml = bytes(etree.tostring(doc, xml_declaration=True, encoding="UTF-8", pretty_print=True))
    validate_pain001(xml)
    return xml


@dataclass(frozen=True)
class ReadTransfer:
    end_to_end_id: str
    amount: Decimal
    currency: str
    creditor_iban: str


def read_transfers(xml: bytes) -> list[ReadTransfer]:
    """Extract credit transfers from a pain.001 (used by Verifiers)."""
    doc = etree.fromstring(xml, parser=etree.XMLParser(resolve_entities=False))
    ns = {"p": NS}
    out = []
    for tx in doc.iterfind(".//p:CdtTrfTxInf", ns):
        amt = tx.find("p:Amt/p:InstdAmt", ns)
        assert amt is not None and amt.text is not None
        out.append(
            ReadTransfer(
                end_to_end_id=tx.findtext("p:PmtId/p:EndToEndId", "", ns),
                amount=money(amt.text),
                currency=amt.get("Ccy", ""),
                creditor_iban=tx.findtext("p:CdtrAcct/p:Id/p:IBAN", "", ns),
            )
        )
    return out
