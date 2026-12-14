"""Peppol BIS 3 UBL invoice: parser (agent intake) and writer (seed generator)."""

from datetime import date
from decimal import Decimal

from lxml import etree
from pydantic import BaseModel

from ledgerline.domain import vat as codes
from ledgerline.domain.money import fmt, money, vat_amount

NS = {
    "inv": "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
    "cn": "urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}


class UblError(ValueError):
    pass


class DraftLine(BaseModel):
    description: str
    net: Decimal
    vat_code: str
    vat_rate: Decimal
    vat: Decimal


class InvoiceDraft(BaseModel):
    supplier_reference: str
    supplier_name: str
    supplier_vat_id: str
    supplier_country: str
    issue_date: date
    due_date: date
    currency: str
    payee_iban: str | None
    payee_bic: str | None
    lines: list[DraftLine]
    net: Decimal
    vat: Decimal
    gross: Decimal
    stated_gross: Decimal


def vat_code_for(category: str, percent: Decimal, supplier_country: str) -> str:
    """Map a UBL tax category to our VAT code. Standard-rated VAT from a Supplier in another EU
    country is that country's VAT: FOREIGN_VAT at the stated rate."""
    if category == "AE":
        if percent != 0:
            raise UblError("Reverse-charge lines must have 0% VAT.")
        return codes.EU_REVERSE_CHARGE
    if category == "E":
        return codes.EXEMPT
    if category == "Z" or percent == 0:
        return codes.NL0
    if category == "S" and supplier_country != "NL" and supplier_country in codes.EU_COUNTRIES:
        return codes.FOREIGN_VAT
    if category == "S" and percent == 21:
        return codes.NL21
    if category == "S" and percent == 9:
        return codes.NL9
    raise UblError(f"Unsupported tax category {category} {percent}%.")


def _text(node: etree._Element, path: str, required: bool = True) -> str:
    found = node.find(path, NS)
    if found is None or found.text is None:
        if required:
            raise UblError(f"Missing {path}.")
        return ""
    return found.text.strip()


def _lines(root: etree._Element, path: str, country: str) -> list[DraftLine]:
    """Document lines; VAT per line = net x rate, half-even (header VAT totals are ignored)."""
    lines: list[DraftLine] = []
    for ln in root.findall(path, NS):
        net = money(_text(ln, "cbc:LineExtensionAmount"))
        cat = _text(ln, "cac:Item/cac:ClassifiedTaxCategory/cbc:ID")
        pct = Decimal(_text(ln, "cac:Item/cac:ClassifiedTaxCategory/cbc:Percent", False) or "0")
        lines.append(
            DraftLine(
                description=_text(ln, "cac:Item/cbc:Name")[:140],
                net=net,
                vat_code=vat_code_for(cat, pct, country),
                vat_rate=money(pct),
                vat=vat_amount(net, pct),
            )
        )
    if not lines:
        raise UblError("Document has no lines.")
    return lines


def _root(xml: bytes) -> etree._Element:
    try:
        return etree.fromstring(xml, parser=etree.XMLParser(resolve_entities=False))
    except etree.XMLSyntaxError as e:
        raise UblError("Not well-formed XML.") from e


def _supplier_party(root: etree._Element) -> etree._Element:
    party = root.find("cac:AccountingSupplierParty/cac:Party", NS)
    if party is None:
        raise UblError("Missing supplier party.")
    return party


def document_kind(xml: bytes) -> str:
    """'invoice' or 'credit_note' by the UBL root element."""
    tag = _root(xml).tag
    if tag == f"{{{NS['inv']}}}Invoice":
        return "invoice"
    if tag == f"{{{NS['cn']}}}CreditNote":
        return "credit_note"
    raise UblError("Not a UBL Invoice or Credit note.")


def parse_ubl(xml: bytes) -> InvoiceDraft:
    root = _root(xml)
    if root.tag != f"{{{NS['inv']}}}Invoice":
        raise UblError("Not a UBL Invoice.")
    party = _supplier_party(root)
    country = _text(party, "cac:PostalAddress/cac:Country/cbc:IdentificationCode")
    lines = _lines(root, "cac:InvoiceLine", country)
    net = money(sum((ln.net for ln in lines), Decimal(0)))
    vat = money(sum((ln.vat for ln in lines), Decimal(0)))
    payee = root.find("cac:PaymentMeans/cac:PayeeFinancialAccount", NS)
    return InvoiceDraft(
        supplier_reference=_text(root, "cbc:ID"),
        supplier_name=_text(party, "cac:PartyLegalEntity/cbc:RegistrationName"),
        supplier_vat_id=_text(party, "cac:PartyTaxScheme/cbc:CompanyID"),
        supplier_country=country,
        issue_date=date.fromisoformat(_text(root, "cbc:IssueDate")),
        due_date=date.fromisoformat(_text(root, "cbc:DueDate")),
        currency=_text(root, "cbc:DocumentCurrencyCode"),
        payee_iban=None if payee is None else _text(payee, "cbc:ID"),
        payee_bic=None
        if payee is None
        else _text(payee, "cac:FinancialInstitutionBranch/cbc:ID", False) or None,
        lines=lines,
        net=net,
        vat=vat,
        gross=net + vat,
        stated_gross=money(_text(root, "cac:LegalMonetaryTotal/cbc:PayableAmount")),
    )


class UblParty(BaseModel):
    name: str
    vat_id: str
    country: str


class UblLineSpec(BaseModel):
    description: str
    net: Decimal
    percent: Decimal
    # UBL tax category; default S when percent > 0, else Z. "AE" = reverse charge.
    category: str | None = None

    def tax_category(self) -> str:
        return self.category or ("S" if self.percent > 0 else "Z")


def write_ubl(
    reference: str,
    issue: date,
    due: date,
    supplier: UblParty,
    customer: UblParty,
    payee_iban: str,
    payee_bic: str,
    lines: list[UblLineSpec],
) -> bytes:
    """Write a Peppol BIS 3 UBL invoice whose header totals use per-line VAT rounding."""
    nsmap = {None: NS["inv"], "cac": NS["cac"], "cbc": NS["cbc"]}
    inv = etree.Element(f"{{{NS['inv']}}}Invoice", nsmap=nsmap)  # type: ignore[arg-type]

    def cbc(parent: etree._Element, tag: str, text: str, **attrs: str) -> etree._Element:
        el = etree.SubElement(parent, f"{{{NS['cbc']}}}{tag}", attrs)
        el.text = text
        return el

    def cac(parent: etree._Element, tag: str) -> etree._Element:
        return etree.SubElement(parent, f"{{{NS['cac']}}}{tag}")

    def party(parent: etree._Element, p: UblParty) -> None:
        pa = cac(parent, "Party")
        cbc(pa, "EndpointID", p.vat_id, schemeID="9944")
        cbc(cac(cac(pa, "PostalAddress"), "Country"), "IdentificationCode", p.country)
        pts = cac(pa, "PartyTaxScheme")
        cbc(pts, "CompanyID", p.vat_id)
        cbc(cac(pts, "TaxScheme"), "ID", "VAT")
        cbc(cac(pa, "PartyLegalEntity"), "RegistrationName", p.name)

    cbc(
        inv,
        "CustomizationID",
        "urn:cen.eu:en16931:2017#compliant#urn:fdc:peppol.eu:2017:poacc:billing:3.0",
    )
    cbc(inv, "ProfileID", "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0")
    cbc(inv, "ID", reference)
    cbc(inv, "IssueDate", issue.isoformat())
    cbc(inv, "DueDate", due.isoformat())
    cbc(inv, "InvoiceTypeCode", "380")
    cbc(inv, "DocumentCurrencyCode", "EUR")
    party(cac(inv, "AccountingSupplierParty"), supplier)
    party(cac(inv, "AccountingCustomerParty"), customer)
    pm = cac(inv, "PaymentMeans")
    cbc(pm, "PaymentMeansCode", "58")
    acct = cac(pm, "PayeeFinancialAccount")
    cbc(acct, "ID", payee_iban)
    cbc(cac(acct, "FinancialInstitutionBranch"), "ID", payee_bic)
    net = money(sum((ln.net for ln in lines), Decimal(0)))
    vat = money(sum((vat_amount(ln.net, ln.percent) for ln in lines), Decimal(0)))
    cbc(cac(inv, "TaxTotal"), "TaxAmount", fmt(vat), currencyID="EUR")
    tot = cac(inv, "LegalMonetaryTotal")
    for tag, val in [
        ("LineExtensionAmount", net),
        ("TaxExclusiveAmount", net),
        ("TaxInclusiveAmount", net + vat),
        ("PayableAmount", net + vat),
    ]:
        cbc(tot, tag, fmt(val), currencyID="EUR")
    for n, ln in enumerate(lines, start=1):
        il = cac(inv, "InvoiceLine")
        cbc(il, "ID", str(n))
        cbc(il, "InvoicedQuantity", "1", unitCode="C62")
        cbc(il, "LineExtensionAmount", fmt(ln.net), currencyID="EUR")
        item = cac(il, "Item")
        cbc(item, "Name", ln.description)
        tc = cac(item, "ClassifiedTaxCategory")
        cbc(tc, "ID", ln.tax_category())
        cbc(tc, "Percent", f"{ln.percent.normalize():f}")
        cbc(cac(tc, "TaxScheme"), "ID", "VAT")
        cbc(cac(il, "Price"), "PriceAmount", fmt(ln.net), currencyID="EUR")
    return bytes(etree.tostring(inv, xml_declaration=True, encoding="UTF-8", pretty_print=True))


class CreditNoteDraft(BaseModel):
    """A Peppol credit note. Amounts as written in UBL (positive); the domain stores them
    negative."""

    supplier_reference: str
    credited_reference: str
    supplier_vat_id: str
    issue_date: date
    currency: str
    lines: list[DraftLine]
    net: Decimal
    vat: Decimal
    gross: Decimal


def parse_ubl_credit_note(xml: bytes) -> CreditNoteDraft:
    root = _root(xml)
    if root.tag != f"{{{NS['cn']}}}CreditNote":
        raise UblError("Not a UBL Credit note.")
    party = _supplier_party(root)
    country = _text(party, "cac:PostalAddress/cac:Country/cbc:IdentificationCode")
    lines = _lines(root, "cac:CreditNoteLine", country)
    net = money(sum((ln.net for ln in lines), Decimal(0)))
    vat = money(sum((ln.vat for ln in lines), Decimal(0)))
    return CreditNoteDraft(
        supplier_reference=_text(root, "cbc:ID"),
        credited_reference=_text(root, "cac:BillingReference/cac:InvoiceDocumentReference/cbc:ID"),
        supplier_vat_id=_text(party, "cac:PartyTaxScheme/cbc:CompanyID"),
        issue_date=date.fromisoformat(_text(root, "cbc:IssueDate")),
        currency=_text(root, "cbc:DocumentCurrencyCode"),
        lines=lines,
        net=net,
        vat=vat,
        gross=net + vat,
    )


def write_ubl_credit_note(
    reference: str,
    issue: date,
    credited_reference: str,
    supplier: UblParty,
    customer: UblParty,
    lines: list[UblLineSpec],
) -> bytes:
    """Write a Peppol BIS 3 UBL credit note (type 381) for an earlier Invoice."""
    nsmap = {None: NS["cn"], "cac": NS["cac"], "cbc": NS["cbc"]}
    doc = etree.Element(f"{{{NS['cn']}}}CreditNote", nsmap=nsmap)  # type: ignore[arg-type]

    def cbc(parent: etree._Element, tag: str, text: str, **attrs: str) -> etree._Element:
        el = etree.SubElement(parent, f"{{{NS['cbc']}}}{tag}", attrs)
        el.text = text
        return el

    def cac(parent: etree._Element, tag: str) -> etree._Element:
        return etree.SubElement(parent, f"{{{NS['cac']}}}{tag}")

    def party(parent: etree._Element, p: UblParty) -> None:
        pa = cac(parent, "Party")
        cbc(pa, "EndpointID", p.vat_id, schemeID="9944")
        cbc(cac(cac(pa, "PostalAddress"), "Country"), "IdentificationCode", p.country)
        pts = cac(pa, "PartyTaxScheme")
        cbc(pts, "CompanyID", p.vat_id)
        cbc(cac(pts, "TaxScheme"), "ID", "VAT")
        cbc(cac(pa, "PartyLegalEntity"), "RegistrationName", p.name)

    cbc(
        doc,
        "CustomizationID",
        "urn:cen.eu:en16931:2017#compliant#urn:fdc:peppol.eu:2017:poacc:billing:3.0",
    )
    cbc(doc, "ProfileID", "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0")
    cbc(doc, "ID", reference)
    cbc(doc, "IssueDate", issue.isoformat())
    cbc(doc, "CreditNoteTypeCode", "381")
    cbc(doc, "DocumentCurrencyCode", "EUR")
    cbc(cac(cac(doc, "BillingReference"), "InvoiceDocumentReference"), "ID", credited_reference)
    party(cac(doc, "AccountingSupplierParty"), supplier)
    party(cac(doc, "AccountingCustomerParty"), customer)
    net = money(sum((ln.net for ln in lines), Decimal(0)))
    vat = money(sum((vat_amount(ln.net, ln.percent) for ln in lines), Decimal(0)))
    cbc(cac(doc, "TaxTotal"), "TaxAmount", fmt(vat), currencyID="EUR")
    tot = cac(doc, "LegalMonetaryTotal")
    for tag, val in [
        ("LineExtensionAmount", net),
        ("TaxExclusiveAmount", net),
        ("TaxInclusiveAmount", net + vat),
        ("PayableAmount", net + vat),
    ]:
        cbc(tot, tag, fmt(val), currencyID="EUR")
    for n, ln in enumerate(lines, start=1):
        cl = cac(doc, "CreditNoteLine")
        cbc(cl, "ID", str(n))
        cbc(cl, "CreditedQuantity", "1", unitCode="C62")
        cbc(cl, "LineExtensionAmount", fmt(ln.net), currencyID="EUR")
        item = cac(cl, "Item")
        cbc(item, "Name", ln.description)
        tc = cac(item, "ClassifiedTaxCategory")
        cbc(tc, "ID", ln.tax_category())
        cbc(tc, "Percent", f"{ln.percent.normalize():f}")
        cbc(cac(tc, "TaxScheme"), "ID", "VAT")
        cbc(cac(cl, "Price"), "PriceAmount", fmt(ln.net), currencyID="EUR")
    return bytes(etree.tostring(doc, xml_declaration=True, encoding="UTF-8", pretty_print=True))
