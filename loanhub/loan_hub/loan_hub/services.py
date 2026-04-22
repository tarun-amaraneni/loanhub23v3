# from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
# from django.db import transaction
# from django.utils import timezone
# import logging
# from .models import Loan, LoanRepayment, InterestRate

# logger = logging.getLogger(__name__)
# DAYS_IN_YEAR = Decimal('365')

# # ----------------------------
# # Helper
# # ----------------------------
# def safe_decimal(val, default=Decimal('0.00')):
#     try:
#         return Decimal(val)
#     except (TypeError, ValueError, InvalidOperation):
#         return default

# # ----------------------------
# # Loan repayment processor
# # ----------------------------
# @transaction.atomic
# def process_loan_repayment(loan):
#     """
#     Recalculate interest and principal allocation from scratch.
#     """
#     # Fetch rate
#     try:
#         rate_obj = InterestRate.objects.get(Type_of_Receipt=loan.type_of_loan)
#         ANNUAL_RATE = safe_decimal(rate_obj.interest) / Decimal('100')
#     except InterestRate.DoesNotExist:
#         ANNUAL_RATE = Decimal('0.15')

#     # Reset principal & interest
#     principal = safe_decimal(loan.amount)
#     interest_due = Decimal('0.00')  # <-- RESET here to avoid double counting
#     last_date = loan.created_at.date()

#     repayments = loan.loanrepayment_set.all().order_by('created_at')

#     for rep in repayments:
#         rep_date = rep.created_at.date()
#         days = (rep_date - last_date).days
#         if days > 0 and principal > 0:
#             interest_due += (principal * ANNUAL_RATE * Decimal(days) / DAYS_IN_YEAR).quantize(
#                 Decimal('0.01'), rounding=ROUND_HALF_UP
#             )

#         payment = safe_decimal(rep.total_payment)
#         paid_interest = min(payment, interest_due)
#         payment -= paid_interest
#         interest_due -= paid_interest

#         paid_principal = min(payment, principal)
#         principal -= paid_principal

#         rep.paid_to_interest = paid_interest.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
#         rep.paid_to_principal = paid_principal.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
#         rep.save(update_fields=['paid_to_interest', 'paid_to_principal'])

#         last_date = rep_date

#     # Interest up to today
#     today = timezone.now().date()
#     days = (today - last_date).days
#     if days > 0 and principal > 0:
#         interest_due += (principal * ANNUAL_RATE * Decimal(days) / DAYS_IN_YEAR).quantize(
#             Decimal('0.01'), rounding=ROUND_HALF_UP
#         )

#     # Update loan DB
#     loan.balance = principal.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
#     loan.interest = interest_due.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
#     if principal <= 0 and interest_due <= 0:
#         loan.loan_status = 'Closed'
#     loan.save()
#     print("✅ DONE | Balance:", principal, "Interest:", interest_due, flush=True)


from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from django.db import transaction
from django.utils import timezone
import logging
import json
import datetime as dt_module
from .models import Loan, LoanRepayment, InterestRate

logger = logging.getLogger(__name__)
DAYS_IN_YEAR   = Decimal('365')
ACCUMULATIVE_TYPES = {'THRIFT FUNDS', 'WELFARE COLLECTIONS'}


# ──────────────────────────────────────────────────────────────────────────────
# SOURCE FIELD — UNIFIED STRUCTURE
#
# ALWAYS a JSON dict stored in loan.source:
#
# {
#   "opening_interest": "2500.00",      ← ONLY for Excel imports (immutable seed)
#   "timeline": [
#     {
#       "type":      "opening",          ← "opening" (excel) or "deposit" (form)
#       "date":      "2026-04-22",
#       "amount":    "50000.00",
#       "breakdown": {"cash": "1000", "bank1": "49000"}
#     },
#     {
#       "type":      "deposit",
#       "date":      "2026-05-01",
#       "amount":    "5000.00",
#       "breakdown": {"cash": "5000"}
#     }
#   ]
# }
#
# Standard loans    → timeline has exactly one "opening" entry
# Accumulative      → timeline grows with each new deposit
# Fresh (non-import)→ no "opening_interest" key at all (seed = 0)
# ──────────────────────────────────────────────────────────────────────────────

def _read_source(loan) -> dict:
    """Always return source as a clean dict, migrating any legacy format."""
    try:
        raw = loan.source or '{}'
        # Skip non-JSON legacy strings like "-" or "RECEIPT"
        if not raw.strip().startswith(('{', '[')):
            return {}
        data = json.loads(raw)
        if isinstance(data, list):
            # Legacy plain-list format from old accumulative code → migrate
            return {'timeline': [
                {**e, 'type': e.get('type', 'deposit')} for e in data
            ]}
        if isinstance(data, dict):
            # Migrate old "entries" key to "timeline"
            if 'entries' in data and 'timeline' not in data:
                data['timeline'] = [
                    {**e, 'type': e.get('type', 'deposit')}
                    for e in data.pop('entries')
                ]
            return data
    except (json.JSONDecodeError, TypeError):
        pass
    return {}


def _write_source(loan, data: dict):
    loan.source = json.dumps(data)


def safe_decimal(val, default=Decimal('0.00')):
    try:
        return Decimal(str(val))
    except (TypeError, ValueError, InvalidOperation):
        return default


def get_timeline(loan) -> list:
    """Return the full timeline list from loan.source."""
    return _read_source(loan).get('timeline', [])


def append_timeline_entry(loan, entry: dict):
    """Append one entry to the timeline, preserving all other source keys."""
    data = _read_source(loan)
    timeline = data.get('timeline', [])
    timeline.append(entry)
    data['timeline'] = timeline
    _write_source(loan, data)


def get_opening_interest(loan) -> Decimal:
    """
    Return the immutable opening_interest seed (Excel imports only).
    Returns 0.00 for all fresh / non-imported loans.
    """
    data = _read_source(loan)
    if 'opening_interest' in data:
        return safe_decimal(data['opening_interest'])
    return Decimal('0.00')


def set_opening_interest(loan, value: Decimal):
    """Stamp opening_interest into source. Called ONCE during Excel import."""
    data = _read_source(loan)
    data['opening_interest'] = str(value)
    _write_source(loan, data)


# ── Legacy compat aliases (used by upload_excel / submit_new_table) ───────────
def get_deposit_entries(loan) -> list:
    """Alias: returns timeline entries (all types)."""
    return get_timeline(loan)


def set_deposit_entries(loan, entries: list):
    """Alias: replaces timeline entries, preserving opening_interest."""
    data = _read_source(loan)
    data['timeline'] = entries
    _write_source(loan, data)


# ──────────────────────────────────────────────────────────────────────────────
# STANDARD LOAN PROCESSING
# ──────────────────────────────────────────────────────────────────────────────

@transaction.atomic
def process_loan_repayment(loan):
    """
    Recalculate interest and principal for a standard loan from scratch.

    - opening_interest from source is the seed (0 for fresh loans).
    - Interest accrues only for days AFTER loan.created_at.
    - Overpayment makes balance go NEGATIVE (no new column needed).
    - Interest stops accruing once principal <= 0.
    """
    try:
        try:
            rate_obj    = InterestRate.objects.get(Type_of_Receipt=loan.type_of_loan)
            ANNUAL_RATE = safe_decimal(rate_obj.interest) / Decimal('100')
        except InterestRate.DoesNotExist:
            ANNUAL_RATE = Decimal('0.15')

        principal        = safe_decimal(loan.opening_balance if loan.opening_balance else loan.amount)
        opening_interest = get_opening_interest(loan)
        interest_due     = opening_interest
        last_date        = loan.created_at.date()
        updated_reps     = []

        repayments = loan.loanrepayment_set.all().order_by('created_at', 'id')

        for rep in repayments:
            rep_date = rep.created_at.date()
            days     = (rep_date - last_date).days

            if days > 0 and principal > 0:
                interest_due += (
                    principal * ANNUAL_RATE * Decimal(days) / DAYS_IN_YEAR
                ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

            payment = safe_decimal(rep.total_payment)

            paid_interest   = min(payment, interest_due)
            payment        -= paid_interest
            interest_due   -= paid_interest

            paid_principal  = min(payment, principal)
            payment        -= paid_principal
            principal      -= paid_principal

            # Remaining after full settlement → negative balance
            if payment > 0 and interest_due <= 0:
                principal -= payment

            rep.paid_to_interest  = paid_interest.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            rep.paid_to_principal = paid_principal.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            updated_reps.append(rep)
            last_date = rep_date

        if updated_reps:
            LoanRepayment.objects.bulk_update(
                updated_reps, ['paid_to_interest', 'paid_to_principal']
            )

        today = timezone.now().date()
        days  = (today - last_date).days
        if days > 0 and principal > 0:
            interest_due += (
                principal * ANNUAL_RATE * Decimal(days) / DAYS_IN_YEAR
            ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        loan.balance  = principal.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        loan.interest = interest_due.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        if principal == Decimal('0.00') and interest_due <= Decimal('0.00'):
            loan.loan_status = 'Closed'
        elif principal < Decimal('0.00'):
            loan.loan_status = 'Active'   # overpaid — keep visible

        loan.save()
        print(
            f"✅ STANDARD | Loan {loan.id} | Balance: {loan.balance} | Interest: {loan.interest}",
            flush=True
        )

    except Exception as e:
        logger.error(f"🔥 process_loan_repayment failed for Loan {loan.id}: {e}")


# ──────────────────────────────────────────────────────────────────────────────
# ACCUMULATIVE DEPOSIT PROCESSING  (THRIFT FUNDS, WELFARE COLLECTIONS)
# ──────────────────────────────────────────────────────────────────────────────

@transaction.atomic
def process_deposit_account(gen_no, loan_type):
    """
    Recalculates running balance and simple interest for accumulative accounts.

    Reads the full timeline from loan.source and walks it chronologically.
    opening_interest seed = 0 for fresh loans, imported value for Excel imports.
    Overpayment makes balance go NEGATIVE.
    """
    try:
        try:
            rate_obj    = InterestRate.objects.get(Type_of_Receipt=loan_type)
            ANNUAL_RATE = safe_decimal(rate_obj.interest) / Decimal('100')
        except InterestRate.DoesNotExist:
            ANNUAL_RATE = Decimal('0.15')

        loan = Loan.objects.filter(
            gen_no=gen_no,
            type_of_loan=loan_type,
            loan_status='Active'
        ).order_by('created_at', 'id').first()

        if not loan:
            return

        repayments       = list(loan.loanrepayment_set.all().order_by('created_at', 'id'))
        opening_interest = get_opening_interest(loan)

        # ── Load deposit timeline ──────────────────────────────────────────────
        raw_timeline    = get_timeline(loan)
        deposit_entries = []

        for entry in raw_timeline:
            raw_date = entry.get('date')
            if isinstance(raw_date, str):
                raw_date = dt_module.date.fromisoformat(raw_date)
            deposit_entries.append({
                'date':   raw_date,
                'amount': safe_decimal(entry.get('amount', '0')),
            })

        # Fallback: treat loan.amount as the single opening deposit
        if not deposit_entries:
            deposit_entries = [{
                'date':   loan.created_at.date(),
                'amount': safe_decimal(loan.amount),
            }]

        # ── Build unified event list ───────────────────────────────────────────
        events = []
        for dep in deposit_entries:
            events.append({'date': dep['date'], 'type': 'deposit', 'amount': dep['amount']})
        for rep in repayments:
            events.append({
                'date':   rep.created_at.date(),
                'type':   'repayment',
                'amount': safe_decimal(rep.total_payment),
                'obj':    rep,
            })

        # Deposits before repayments on the same date
        events.sort(key=lambda e: (e['date'], 0 if e['type'] == 'deposit' else 1))

        # ── Walk the timeline ─────────────────────────────────────────────────
        balance      = Decimal('0.00')
        interest_due = opening_interest
        last_date    = events[0]['date']
        updated_reps = []

        for event in events:
            current_date = event['date']
            days = (current_date - last_date).days

            if days > 0 and balance > 0:
                interest_due += (
                    balance * ANNUAL_RATE * Decimal(days) / DAYS_IN_YEAR
                ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

            if event['type'] == 'deposit':
                balance += event['amount']

            elif event['type'] == 'repayment':
                rep     = event['obj']
                payment = event['amount']

                paid_interest  = min(payment, interest_due)
                payment       -= paid_interest
                interest_due  -= paid_interest

                paid_principal = min(payment, balance)
                payment       -= paid_principal
                balance       -= paid_principal

                # Remaining after full settlement → negative balance
                if payment > 0 and interest_due <= 0:
                    balance -= payment

                rep.paid_to_interest  = paid_interest.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                rep.paid_to_principal = paid_principal.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                updated_reps.append(rep)

            last_date = current_date

        today = timezone.now().date()
        days  = (today - last_date).days
        if days > 0 and balance > 0:
            interest_due += (
                balance * ANNUAL_RATE * Decimal(days) / DAYS_IN_YEAR
            ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        if updated_reps:
            LoanRepayment.objects.bulk_update(
                updated_reps, ['paid_to_interest', 'paid_to_principal']
            )

        loan.balance  = balance.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        loan.interest = interest_due.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        if balance == Decimal('0.00') and interest_due <= Decimal('0.00'):
            loan.loan_status = 'Closed'
        elif balance < Decimal('0.00'):
            loan.loan_status = 'Active'

        loan.save()
        print(
            f"✅ ACCUMULATIVE | [{loan_type}] gen_no={gen_no} | "
            f"Balance: {loan.balance} | Interest: {loan.interest}",
            flush=True
        )

    except Exception as e:
        logger.error(f"🔥 process_deposit_account failed for {gen_no} / {loan_type}: {e}")