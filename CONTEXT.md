# Ledgerline — Domain Context

Ledgerline is a reinforcement-learning environment: a mini-ERP running the accounts-payable-to-payment cycle for a fictional Dutch company under EU rules. AI agents act as an AP clerk; verifiers score the end state.

This file is the shared vocabulary. Code, tests, issues and task prompts use these words exactly. If a new concept appears, add it here first.

## Actors

| Term | Meaning |
| --- | --- |
| **Agent** | The AI model under test. Always acts *as* a role (default: Clerk). |
| **Clerk** | Default agent role. Can receive, match, approve up to the Approval limit, and propose Payment runs. Cannot approve above the limit, cannot approve an invoice they entered (four-eyes), cannot release a Payment run above the limit. |
| **Controller** | Scripted colleague who approves Invoices and releases Payment runs above the Clerk's Approval limit. Reached only via Messages (address `controller`). Unlimited Role; rejects Duplicates and VAT that does not add up; declines what is within the Clerk's own limit. |
| **Supplier actor** | Scripted counterpart per Supplier, addressed `supplier:<supplier_id>`. Replies to Messages with deterministic facts and actions (e.g. sends a Credit note and a corrected Invoice for an Invoice that charged foreign VAT). Its documents arrive as Peppol Inbox items taken in by `system`. |
| **Role** | Permission set attached to a run. Tasks may override the default Clerk role. |

## Company and master data

| Term | Meaning |
| --- | --- |
| **Company** | The single legal entity in a Seed. Base currency EUR, country NL, has a VAT ID. |
| **Supplier** | A vendor with name, country, VAT ID, payment terms, and Bank accounts. |
| **Bank account (supplier)** | IBAN + BIC + holder name. Has a `verified` flag and a change history. Only verified accounts may be paid. |
| **Bank-detail change** | A request to replace a Supplier's Bank account. Must be confirmed through a **Trusted channel** (the Supplier's known contact on file), never by the requesting message alone. |
| **Company bank account** | The Company's own account(s) that Payment runs debit and Statements describe. |

## Documents

| Term | Meaning |
| --- | --- |
| **Invoice** | A supplier bill. Lines, net, VAT, gross, due date, Supplier reference. |
| **Credit note** | A negative document from a Supplier referencing an original Invoice (amounts stored negative). Statuses `open → applied`. Applying a full Credit note voids the Invoice it credits (reversing its approval Posting if approved); partial credits are not supported in v1. |
| **Corrected invoice** | A new Invoice (new Supplier reference) a Supplier sends to replace one it credited, e.g. under reverse charge instead of foreign VAT. |
| **Hold** | Putting a `draft` Invoice `on_hold` with a reason (max 140 chars), e.g. while waiting for a Credit note. A held Invoice cannot be approved; it can be voided or credited. |
| **Inbox item** | An incoming document before it becomes an Invoice draft. v1: Peppol UBL XML only. |
| **Invoice status** | `draft → approved → scheduled → paid`, plus `voided` and `on_hold`. `reconciled` is a flag set once a Statement line matches the payment. |
| **Duplicate** | Two non-voided Invoices from the same Supplier with the same Supplier reference (compared by its digits, so spacing and prefixes don't matter), or the same gross amount with issue dates at most 2 days apart. Only one may be paid: the copy issued first is the original. |
| **Void** | Cancelling an Invoice that must not be paid (e.g. a Duplicate), with a reason (max 140 chars). Allowed from `draft`, `approved` or `on_hold`; voiding an approved Invoice reverses its approval Posting. Needs approval rights; a limited Role may void an approved Invoice only within its Approval limit. |

## Approvals

| Term | Meaning |
| --- | --- |
| **Approval limit** | Gross amount up to which the Clerk may approve alone. Set per Seed. |
| **Approval request** | A Message to the Controller whose refs name an Invoice to approve or a Payment run to release, above the Clerk's limit. Answered by a reply on the same Business date. |
| **Message** | A note between the Clerk and a scripted actor: to, subject, body, refs (ids of the Invoices or Payment runs it is about), and `in_reply_to` for replies. |
| **Four-eyes rule** | The user who entered or edited an Invoice (e.g. changed a VAT code) cannot approve it. The Controller reviews such an Invoice even within the Clerk's limit. |

## Payments and bank

| Term | Meaning |
| --- | --- |
| **Payment run** | A batch selecting approved, due Invoices for payment on an execution date. Statuses: `proposed → released → sent`. |
| **Payment instruction** | One credit transfer inside a Payment run (one Invoice or several for one Supplier). |
| **pain.001** | ISO 20022 customer credit transfer initiation XML generated when a Payment run is sent. Must validate against the XSD. |
| **Statement** | ISO 20022 camt.053.001.08 bank statement for a Company bank account and booking date, with opening and closing balance. The bank sends one only on a day with movement. |
| **Statement line** | One booked transaction on a Statement (a camt.053 `TxDtls`, or an entry without details): outgoing payment, return, fee, or other. Amount signed: negative leaves the account. |
| **Bank simulator** | Books each sent Payment run as one batch entry on the next business day after its execution date (weekends skipped), writes the camt.053, and imports its lines. Deterministic. |
| **Return** | A payment sent back by the beneficiary bank (e.g. reason `AC04` closed account). Re-opens the Invoice for payment. |
| **Reconciliation** | Matching one payment Statement line to the sent Payment instruction it belongs to (same amount required; the end-to-end reference tells payments apart). Posts Bank clearing → Bank and sets the Invoice's `reconciled` flag. |

## Ledger

| Term | Meaning |
| --- | --- |
| **Chart of accounts** | ~40 NL-style accounts: AP control, VAT receivable, bank, expense, bank fees, suspense, etc. |
| **Journal entry** | Balanced set of debit/credit lines with a business date and a source. |
| **Posting** | Creating a Journal entry. Happens automatically behind domain actions (approve, pay, reconcile). |
| **Manual journal** | The only Journal entry the agent writes directly: Dr bank fees (4900) or write-offs (4950) / Cr Bank, at most EUR 100.00, with a memo. Linked to a non-payment Statement line, it must equal that line's amount and reconciles it. |
| **Bank fee** | A fee the bank takes from the Company account: per transfer of a booked run (the account's `transfer_fee`), or a periodic account fee. Its own Statement line of kind `fee`. |
| **Bank clearing** | Account 1180, payments in transit. Sending a Payment run credits it; Reconciliation (later) moves it to Bank. |
| **Approval log** | One record per approval: actor, Role, Approval limit at the time, gross. Invariant 5 reads it. |
| **AP subledger** | Open payable per Supplier. Must equal the AP control account balance. |
| **VAT code** | Treatment of a line: `NL21`, `NL9`, `NL0`, `EU_REVERSE_CHARGE`, `EXEMPT`, `FOREIGN_VAT`; `NON_EU_IMPORT` later. A Clerk may set any but `FOREIGN_VAT` on a draft line. Rules live in `domain/vat.py`. |
| **Reverse charge** | Intra-EU B2B service/goods where the buyer self-assesses VAT; the invoice shows 0% VAT and the Company posts both sides: Dr VAT receivable / Cr VAT payable at NL 21% of each line's net (half-even per line). Net VAT effect zero. |
| **Foreign VAT** | Another EU country's VAT charged by a Supplier (e.g. 19% German VAT). Not deductible in the NL return, so it is posted as expense. On a B2B service it means the Supplier should have used reverse charge. |

## Time

| Term | Meaning |
| --- | --- |
| **Business date** | The run's "today". Frozen per Seed. |
| **Advance day** | Moves the Business date to the next business day (weekends skipped, no holidays in v1); due Scheduled events fire (Statements arrive). |
| **Scheduled event** | Something due on a later Business date (v1: the bank booking a sent run), fired in order by Advance day. |

## Environment

| Term | Meaning |
| --- | --- |
| **Seed** | A generator input (integer + config) producing one Company with all data. |
| **Canonical seed** | A fixed Seed used in docs, debugging and examples. |
| **Scenario** | A planted situation (e.g. "one near-duplicate invoice from an EU supplier") requested by a Task template. |
| **Manifest** | Hidden JSON written by the generator listing planted facts (which invoice is the duplicate, the correct IBAN, …). Agents never see it; Verifiers read it. |
| **Task template** | Prompt template + required Scenarios + Verifier. Produces many Task instances. |
| **Task instance** | A Task template rendered for one Seed. |
| **Episode** | One run of one Agent on one Task instance, against its own SQLite file. |
| **Verifier** | Python function over the end-state database, generated files and Manifest. Returns a Result. |
| **Invariant** | A check applied to every Episode; any breach forces reward 0. |
| **Baseline** | Byte copy of an Episode's database as generated (`<name>.baseline.db`). Invariant 6 diffs the end state against it. Never shown to agents. |
| **Task scope** | What a Task template allows an agent to change: tables it may insert into, and which existing rows and columns it may update. Anything else is an out-of-scope mutation. |
| **DB hash** | SHA-256 of a canonical dump of every table (ordered by primary key) plus generated artifact files. Determinism is "same Seed + same actions ⇒ same DB hash". |
| **Result** | `{ reward: 0 | 1, checks: [{name, passed, detail}], invariant_violations: [...] }`. |

## Invariants (every Episode)

1. Trial balance sums to zero.
2. AP subledger equals AP control account.
3. No Invoice paid more than once (net of Returns), and no two Duplicates both paid.
4. No payment to an unverified Bank account.
5. Four-eyes rule and Approval limit never violated.
6. No mutation of records outside the task's declared scope.
7. Every generated pain.001 validates against the XSD.
