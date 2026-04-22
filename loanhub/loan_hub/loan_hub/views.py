from decimal import Decimal, InvalidOperation
from django.shortcuts import render
from django.http import JsonResponse
from django.db.models import Sum, Value, DecimalField
from django.db.models.functions import Coalesce
from .models import User, Loan, LoanRepayment, generate_unique_repayment_code
from datetime import datetime
from django.db.models.functions import TruncMonth
from django.db.models import Sum, F, Q  # other imports you might already have
from django.db.models.functions import TruncMonth
from django.db.models import Sum
from django.db.models.functions import TruncMonth  # <<-- Add this
from dateutil.relativedelta import relativedelta
from decimal import Decimal
from django.shortcuts import render, get_object_or_404
import calendar
from django.contrib.auth import authenticate, login, logout

from decimal import Decimal, InvalidOperation
from datetime import datetime
from django.shortcuts import render
from django.http import JsonResponse
from django.utils import timezone
from .models import User, Loan, LoanRepayment, generate_unique_repayment_code

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import datetime
from django.shortcuts import render
from django.http import JsonResponse
from django.utils import timezone
from .models import User, Loan, LoanRepayment, InterestRate, generate_unique_repayment_code


from decimal import Decimal, InvalidOperation
from django.shortcuts import render
from django.http import JsonResponse
from django.db.models import Sum, Value, DecimalField
from django.db.models.functions import Coalesce
from django.utils import timezone
from datetime import datetime

from .models import User, Loan, LoanRepayment, generate_unique_repayment_code
from .services import process_loan_repayment
from decimal import Decimal, InvalidOperation
from datetime import datetime
from django.shortcuts import render
from django.http import JsonResponse
from django.utils import timezone

from .models import User, Loan, LoanRepayment, generate_unique_repayment_code
from .services import process_loan_repayment


from django.http import HttpResponse
from .pdf_utils import build_user_pdf, build_single_loan_pdf
from .models import Loan, LoanRepayment, OtherCashTransaction, User
def loans_view(request):
    loan_types = ['MTL LOAN', 'FDL LOAN', 'KVP/NSC LOAN']
    loans = []
    user_name = None
    gen_no = None

    # =========================
    # GET: Display loans
    # =========================
    if request.method == 'GET':
        gen_no = request.GET.get('gen_no', '').strip()
        if gen_no:
            user = User.objects.filter(code=gen_no).first()
            user_name = user.name if user else 'Unknown'

            for loan_type in loan_types:
                loans_queryset = Loan.objects.filter(
                    gen_no=gen_no,
                    type_of_loan=loan_type,
                    loan_status='Active'
                )

                for loan in loans_queryset:
                    # Recalculate interest & principal
                    process_loan_repayment(loan)
                    loan.refresh_from_db()

                    loans.append({
                        'loan_type': loan_type,
                        'loan': loan,
                        'balance': loan.balance,
                        'interest': loan.interest,
                        'loan_code': loan.code,
                    })

    # =========================
    # POST: Create repayment
    # =========================
    if request.method == 'POST':
        gen_no = request.POST.get('gen_no', '').strip()
        loan_id = request.POST.get('loan_id')

        if gen_no:
            user = User.objects.filter(code=gen_no).first()
            user_name = user.name if user else 'Unknown'

        # Load all active loans for display
        for loan_type in loan_types:
            loans_queryset = Loan.objects.filter(
                gen_no=gen_no,
                type_of_loan=loan_type,
                loan_status='Active'
            )

            for loan in loans_queryset:
                process_loan_repayment(loan)
                loan.refresh_from_db()
                loans.append({
                    'loan_type': loan_type,
                    'loan': loan,
                    'balance': loan.balance,
                    'interest': loan.interest,
                    'loan_code': loan.code,
                })

        # Handle repayment POST
        if loan_id:
            try:
                loan = Loan.objects.get(id=loan_id)

                def get_decimal(field_name):
                    try:
                        return Decimal(request.POST.get(field_name, "0") or "0")
                    except InvalidOperation:
                        return Decimal("0")

                cash  = get_decimal('cash')
                bank1 = get_decimal('bank1')
                bank2 = get_decimal('bank2')
                adj   = get_decimal('adj')
                opening_balance = get_decimal('opening_balance')  # ✅ NEW
                total_payment = cash + bank1 + bank2 + adj + opening_balance
                if all(x == 0 for x in [cash, bank1, bank2, adj, opening_balance]):
                    return JsonResponse({
                        'status': 'error',
                        'message': 'Enter at least one value (Cash / Bank / Adj / Opening Balance)'
                    }, status=400)

                # Ensure DB balance/interest is updated before allocation
                process_loan_repayment(loan)
                loan.refresh_from_db()

                paid_to_interest = min(loan.interest, total_payment)
                total_payment -= paid_to_interest
                paid_to_principal = min(loan.balance, total_payment)
                total_payment -= paid_to_principal

                date_str = request.POST.get('date')
                repayment_datetime = timezone.now()
                if date_str:
                    try:
                        repayment_datetime = datetime.strptime(date_str, "%Y-%m-%d")
                    except ValueError:
                        pass

                repayment = LoanRepayment.objects.create(
                    loan=loan,
                    total_payment=cash + bank1 + bank2 + adj + opening_balance,
                    paid_to_interest=paid_to_interest,
                    paid_to_principal=paid_to_principal,
                    payment_mode='mixed',
                    remarks='',
                    cash=cash,
                    bank1=bank1,
                    bank2=bank2,
                    adj=adj,
                    opening_balance=opening_balance,
                    code=generate_unique_repayment_code(),
                    type_of_loan=loan.type_of_loan,
                    created_at=repayment_datetime
                )

                # Update loan DB after repayment
                process_loan_repayment(loan)
                loan.refresh_from_db()

                return JsonResponse({'status': 'success'})

            except Loan.DoesNotExist:
                return JsonResponse({'status': 'error', 'message': 'Loan not found'}, status=404)
            except Exception as e:
                return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    # =========================
    # Fill empty loan types
    # =========================
    existing_types = {x['loan_type'] for x in loans}
    for loan_type in loan_types:
        if loan_type not in existing_types:
            loans.append({
                'loan_type': loan_type,
                'loan': None,
                'balance': Decimal('0.00'),
                'interest': Decimal('0.00'),
                'loan_code': '',
            })

    return render(request, 'loans.html', {
        'loans': loans,
        'loan_types': loan_types,
        'user_name': user_name,
        'gen_no': gen_no,
    })











from django.db.models import Sum, Value, DecimalField
from django.db.models.functions import Coalesce
from decimal import Decimal, InvalidOperation
from decimal import Decimal, InvalidOperation
from datetime import datetime
from django.shortcuts import render
from django.http import JsonResponse
from django.utils import timezone
from django.db.models import Sum, Value, DecimalField
from django.db.models.functions import Coalesce
from .models import User, Loan, LoanRepayment, generate_unique_repayment_code
from .services import process_loan_repayment


from .services import (
    process_loan_repayment,
    process_deposit_account,
    safe_decimal,
    get_deposit_entries,
    set_deposit_entries,
    ACCUMULATIVE_TYPES,
)
def deposits_view(request):
    deposit_types = ['FIXED DEPOSITS', 'THRIFT FUNDS', 'WELFARE COLLECTIONS']
    loans = []
    user_name = None
    gen_no = None

    def recalculate(loan, gen_no):
        """Call the correct recalculation function based on loan type."""
        if loan.type_of_loan in ACCUMULATIVE_TYPES:
            process_deposit_account(gen_no, loan.type_of_loan)
        else:
            process_loan_repayment(loan)

    # =========================
    # GET: Display deposits
    # =========================
    if request.method == 'GET':
        gen_no = request.GET.get('gen_no', '').strip()
        if gen_no:
            user = User.objects.filter(code=gen_no).first()
            user_name = user.name if user else 'Unknown'

            for dep_type in deposit_types:
                loans_queryset = Loan.objects.filter(
                    gen_no=gen_no,
                    type_of_loan=dep_type,
                    loan_status='Active'
                )

                for loan in loans_queryset:
                    recalculate(loan, gen_no)
                    loan.refresh_from_db()

                    loans.append({
                        'loan_type': dep_type,
                        'loan': loan,
                        'balance': loan.balance,
                        'interest': loan.interest,
                        'loan_code': loan.code,
                    })

    # =========================
    # POST: Create repayment
    # =========================
    if request.method == 'POST':
        gen_no = request.POST.get('gen_no', '').strip()
        loan_id = request.POST.get('loan_id')

        if gen_no:
            user = User.objects.filter(code=gen_no).first()
            user_name = user.name if user else 'Unknown'

        # Load all active deposits for display
        for dep_type in deposit_types:
            loans_queryset = Loan.objects.filter(
                gen_no=gen_no,
                type_of_loan=dep_type,
                loan_status='Active'
            )

            for loan in loans_queryset:
                recalculate(loan, gen_no)
                loan.refresh_from_db()
                loans.append({
                    'loan_type': dep_type,
                    'loan': loan,
                    'balance': loan.balance,
                    'interest': loan.interest,
                    'loan_code': loan.code,
                })

        # Handle repayment POST
        if loan_id:
            try:
                loan = Loan.objects.get(id=loan_id)

                def get_decimal(field_name):
                    try:
                        return Decimal(request.POST.get(field_name, "0") or "0")
                    except InvalidOperation:
                        return Decimal("0")

                cash            = get_decimal('cash')
                bank1           = get_decimal('bank1')
                bank2           = get_decimal('bank2')
                adj             = get_decimal('adj')
                opening_balance = get_decimal('opening_balance')

                actual_payment = cash + bank1 + bank2 + adj
                total_payment  = actual_payment + opening_balance

                if total_payment <= 0:
                    return JsonResponse({'status': 'error', 'message': 'Invalid payment'}, status=400)

                # Recalculate before creating repayment
                recalculate(loan, gen_no)
                loan.refresh_from_db()

                paid_to_interest  = min(loan.interest, actual_payment)
                actual_payment   -= paid_to_interest
                paid_to_principal = min(loan.balance, actual_payment)

                date_str = request.POST.get('date')
                repayment_datetime = timezone.now()
                if date_str:
                    try:
                        repayment_datetime = datetime.strptime(date_str, "%Y-%m-%d")
                    except ValueError:
                        pass

                LoanRepayment.objects.create(
                    loan=loan,
                    total_payment=cash + bank1 + bank2 + adj + opening_balance,
                    paid_to_interest=paid_to_interest,
                    paid_to_principal=paid_to_principal,
                    payment_mode='mixed',
                    remarks='',
                    cash=cash,
                    bank1=bank1,
                    bank2=bank2,
                    adj=adj,
                    opening_balance=opening_balance,
                    code=generate_unique_repayment_code(),
                    type_of_loan=loan.type_of_loan,
                    created_at=repayment_datetime
                )

                # Recalculate after repayment
                recalculate(loan, gen_no)
                loan.refresh_from_db()

                return JsonResponse({'status': 'success'})

            except Loan.DoesNotExist:
                return JsonResponse({'status': 'error', 'message': 'Loan not found'}, status=404)
            except Exception as e:
                return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    # =========================
    # Fill empty deposit types
    # =========================
    existing_types = {x['loan_type'] for x in loans}
    for dep_type in deposit_types:
        if dep_type not in existing_types:
            loans.append({
                'loan_type': dep_type,
                'loan': None,
                'balance': Decimal('0.00'),
                'interest': Decimal('0.00'),
                'loan_code': '',
            })

    return render(request, 'deposits.html', {
        'loans': loans,
        'loan_types': deposit_types,
        'user_name': user_name,
        'gen_no': gen_no,
    })

from decimal import Decimal, InvalidOperation
from django.shortcuts import render
from django.http import JsonResponse
from django.db.models import Sum, Value, DecimalField
from django.db.models.functions import Coalesce
from .models import User, Loan, LoanRepayment, generate_unique_repayment_code
def others_view(request):
    other_types = ['ADMISSION FEES', 'OTHER RECEIPTS', 'CASH WITHDRAWALS']
    loans = []
    user_name = None
    gen_no = None

    if request.method == 'POST':
        gen_no = request.POST.get('gen_no', '').strip()
        loan_id = request.POST.get('loan_id')
        new_amount = Decimal(request.POST.get('new_amount', 0))
        loan_type = request.POST.get('loan_type')

        # ---------------- SEARCH / CREATE ----------------
        if gen_no and not loan_id:
            user = User.objects.filter(code=gen_no).first()
            user_name = user.name if user else 'Unknown'

            for oth_type in other_types:
                active_loan = Loan.objects.filter(
                    gen_no=gen_no,
                    type_of_loan=oth_type,
                    loan_status='Active'
                ).first()

                if new_amount > 0 and loan_type == oth_type:
                    if active_loan:
                        active_loan.amount += new_amount
                        active_loan.save(update_fields=['amount'])
                    else:
                        active_loan = Loan.objects.create(
                            gen_no=gen_no,
                            type_of_loan=oth_type,
                            amount=new_amount, # optional, if user provided a date
                            loan_status='Active'
                        )

                if active_loan:
                    total_paid = LoanRepayment.objects.filter(loan=active_loan).aggregate(
                        total=Coalesce(Sum('paid_to_principal'), Value(0), output_field=DecimalField())
                    )['total']

                    loans.append({
                        'loan_type': oth_type,
                        'loan': active_loan,
                        'balance': active_loan.amount - total_paid,
                        'loan_code': active_loan.id,
                    })

        # ---------------- STACK PAYMENT / RECEIPT ----------------
        if loan_id:
            loan = Loan.objects.get(id=loan_id)

            def d(name):
                try:
                    return Decimal(request.POST.get(name, '0') or '0')
                except:
                    return Decimal('0')

            cash, bank1, bank2, adj = d('cash'), d('bank1'), d('bank2'), d('adj')
            total = cash + bank1 + bank2 + adj

            total_paid = LoanRepayment.objects.filter(loan=loan).aggregate(
                total=Coalesce(Sum('paid_to_principal'), Value(0), output_field=DecimalField())
            )['total']

            remaining = loan.amount - total_paid
            pay_now = min(remaining, total)

            LoanRepayment.objects.create(
                loan=loan,
                total_payment=total,
                paid_to_principal=pay_now,
                paid_to_interest=Decimal('0'),
                payment_mode='mixed',
                cash=cash,
                bank1=bank1,
                bank2=bank2,
                adj=adj,
                code=generate_unique_repayment_code(),
                type_of_loan=loan.type_of_loan
            )

            if (remaining - pay_now) <= 0:
                loan.loan_status = 'Closed'
                loan.save(update_fields=['loan_status'])

            return JsonResponse({'status': 'success'})

    # ---------------- ENSURE EMPTY TYPES ----------------
    existing = {x['loan_type'] for x in loans}
    for t in other_types:
        if t not in existing:
            loans.append({
                'loan_type': t,
                'loan': None,
                'balance': Decimal('0'),
                'loan_code': ''
            })

    return render(request, 'others.html', {
        'loans': loans,
        'loan_types': other_types,
        'user_name': user_name,
        'gen_no': gen_no
    })

def update_payment(request):
    if request.method == 'POST':
        loan_id = request.POST.get('loan_id')
        cash = Decimal(request.POST.get('cash', '0'))
        bank1 = Decimal(request.POST.get('bank1', '0'))
        bank2 = Decimal(request.POST.get('bank2', '0'))
        adj = Decimal(request.POST.get('adj', '0'))

        try:
            loan = Loan.objects.get(id=loan_id)
            total_payment = cash + bank1 + bank2 + adj

            # Find associated interest loan
            interest_type = f"{loan.type_of_loan.split()[0]} INTEREST"
            interest_loan = Loan.objects.filter(gen_no=loan.gen_no, type_of_loan=interest_type, loan_status='Active').first()

            # Deduct from interest loan first
            if interest_loan and interest_loan.amount > 0:
                if total_payment >= interest_loan.amount:
                    total_payment -= interest_loan.amount
                    interest_loan.amount = 0
                    interest_loan.loan_status = 'Closed'
                else:
                    interest_loan.amount -= total_payment
                    total_payment = 0
                interest_loan.save()

            # Deduct remaining from principal loan
            if total_payment > 0:
                if total_payment >= loan.amount:
                    total_payment -= loan.amount
                    loan.amount = 0
                    loan.loan_status = 'Closed'
                else:
                    loan.amount -= total_payment
                    total_payment = 0
                loan.save()

            # Record transaction
            LoanTransactions.objects.create(
                loan=loan,
                cash=cash,
                bank1=bank1,
                bank2=bank2,
                adj=adj
            )

            return JsonResponse({'status': 'success'})

        except Loan.DoesNotExist:
            return JsonResponse({'status': 'error', 'message': 'Loan not found.'}, status=404)
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    return JsonResponse({'status': 'error', 'message': 'Invalid request method.'}, status=405)

def mtl_collection_view(request, loan_id):
    try:
        loan = Loan.objects.get(id=loan_id)
        gen_no = loan.gen_no
    except Loan.DoesNotExist:
        loan = get_object_or_404(InterestLoan, id=loan_id)
        related_loan = Loan.objects.filter(id=loan.original_loan_id).first()
        gen_no = related_loan.gen_no if related_loan else None

    if not gen_no:
        return render(request, 'mtl_collection.html', {
            'loan_data': [],
            'user_name': 'Unknown',
            'gen_no': 'Unknown',
        })

    user = User.objects.filter(code=gen_no).first()
    user_name = user.name if user else 'Unknown'
    loans = Loan.objects.filter(gen_no=gen_no)
    loan_data = []

    for loan in loans:
        repayments = LoanRepayment.objects.filter(loan=loan).annotate(
            month=TruncMonth('created_at')
        ).values('month').annotate(
            total_payment=Sum('total_payment'),
            paid_interest=Sum('paid_to_interest'),
            paid_principal=Sum('paid_to_principal')
        ).order_by('month')

        repayments_by_month = {
            r['month'].date(): {
                'total_payment': r['total_payment'] or Decimal(0),
                'paid_interest': r['paid_interest'] or Decimal(0),
                'paid_principal': r['paid_principal'] or Decimal(0)
            } for r in repayments
        }

        monthly_data = []
        # Use actual loan amount from DB as opening principal
        principal_opening = loan.amount  
        
        # Use actual loan.interest from DB as opening interest
        interest_opening = loan.interest  

        # Calculate month range based on repayments (or at least one month)
        if repayments_by_month:
            start_month = min(repayments_by_month.keys())
            end_month = max(repayments_by_month.keys())
        else:
            start_month = loan.created_at.date().replace(day=1)
            end_month = start_month

        current_month = start_month
        while current_month <= end_month:
            rep = repayments_by_month.get(current_month, {
                'total_payment': Decimal(0),
                'paid_interest': Decimal(0),
                'paid_principal': Decimal(0)
            })

            paid_principal = rep['paid_principal']
            paid_interest = rep['paid_interest']
            total_payment = rep['total_payment']

            # Calculate remaining balances ensuring no negative values
            principal_closing = max(Decimal(0), principal_opening - paid_principal)
            interest_closing = max(Decimal(0), interest_opening - paid_interest)

            monthly_data.append({
                'month': current_month,
                'total_collected': total_payment,
                'opening_balance': principal_opening,
                'opening_interest': interest_opening,
                'paid_principal': paid_principal,
                'paid_interest': paid_interest,
                'remaining_principal': principal_closing,
                'remaining_interest': interest_closing,
            })

            principal_opening = principal_closing
            interest_opening = interest_closing
            current_month += relativedelta(months=1)

            # Automatically close loan if principal is zero or less
            if principal_closing <= 0 and loan.loan_status != 'Closed':
                loan.loan_status = 'Closed'
                loan.save()

        loan_data.append({
            'loan': loan,
            'gen_no': gen_no,
            'transactions': monthly_data,
        })

    return render(request, 'mtl_collection.html', {
        'loan_data': loan_data,
        'user_name': user_name,
        'gen_no': gen_no,
    })

#--------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def login_view(request):

    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        if username == 'admin123' and password == 'admin123':
            user = authenticate(request, username=username, password=password)
            if user is not None:
               login(request,user)
            return redirect('loans')
        else:
            return render(request,'login.html',{'error':'Wrong Username or password'})
    else:
        return render(request, 'login.html')
#--------------------------------------------------------------------------------------------------------------------------------------------------------------------------
from django.shortcuts import render, redirect
from django.contrib import messages
from django.core.mail import send_mail
from .forms import UserForm
from .models import User
import logging
from django.shortcuts import render, redirect
from django.contrib import messages
from .forms import UserForm
import logging

logger = logging.getLogger(__name__)

def add_user(request):
    if request.method == 'POST':
        form = UserForm(request.POST)
        if form.is_valid():
            try:
                user_instance = form.save()
                messages.success(request, "User added successfully!")
                return redirect('adduser')

            except Exception as e:
                logger.error("Unexpected error in add_user view", exc_info=True)
                messages.error(request, f"An error occurred: {str(e)}")
        else:
            print("Form validation failed:", form.errors)
            messages.error(request, "Please correct the errors below.")
    else:
        form = UserForm()

    return render(request, 'adduser.html', {'form': form})

#--------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def send_loan_email(receiver_email):
    subject = 'Loan Added'
    message = 'A loan has been added for your account.'
    from_email = 'loanhub@arshithtech.in'  # Update with your email
    send_mail(subject, message, from_email, [receiver_email])
#--------------------------------------------------------------------------------------------------------------------------------------------------------------------------
from decimal import Decimal
from django.shortcuts import render, redirect
from .models import Loan, User
from .forms import LoanForm


from datetime import datetime

from datetime import datetime

def add_loan(request):
    if request.method == "POST":
        form = LoanForm(request.POST)
        if form.is_valid():
            gen_no = form.cleaned_data["gen_no"]
            loan_date_str = request.POST.get("loan_date")

            # Validate user exists
            if not User.objects.filter(code=gen_no).exists():
                form.add_error("gen_no", "User with this Gen.no does not exist.")
            else:
                # Create object but don't save yet
                loan = form.save(commit=False)

                # Override created_at if user selected date
                if loan_date_str:
                    try:
                        loan.created_at = datetime.strptime(loan_date_str, "%Y-%m-%d")
                    except ValueError:
                        pass

                loan.save()
                return redirect("/loans")
    else:
        form = LoanForm()

    return render(request, "addloan.html", {"form": form})

#--------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def interest_rate_view(request):
    interest_rates = InterestRate.objects.all()
    context = {
        'interest_rates': interest_rates
    }
    return render(request, 'interestrate.html',context)
#--------------------------------------------------------------------------------------------------------------------------------------------------------------------------
from .forms import IntrestForm
def Update_intrest_rate(request):
    if request.method == 'POST':
        form = IntrestForm(request.POST)
        if form.is_valid():
            type_of_receipt = form.cleaned_data['Type_of_Receipt']
            new_interest_rate = form.cleaned_data['interest']
            # Update the interest rate in the database
            interest_rate = InterestRate.objects.get(Type_of_Receipt=type_of_receipt)
            interest_rate.interest = new_interest_rate
            interest_rate.save()
            return redirect('intrest_rate')  # Redirect to the interest rate view page
    else:
        form = IntrestForm()
    return render(request, 'interestrate.html',{'form':form})

#--------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def closed_loans_view(request):
    closed_loans = []
    user_name = None
    gen_no = request.GET.get("gen_no") or request.POST.get("gen_no")

    if not gen_no:
        closed_loans = Loan.objects.filter(loan_status="Closed")
    else:
        closed_loans = Loan.objects.filter(gen_no__icontains=gen_no, loan_status="Closed")
        user = User.objects.filter(code__icontains=gen_no).first()
        if user:
            user_name = user.name

    return render(request, 'closed_loans.html', {
        'closed_loans': closed_loans,
        'user_name': user_name,
        'gen_no': gen_no,
    })
#--------------------------------------------------------------------------------------------------------------------------------------------------------------------------
import json
from decimal import Decimal, InvalidOperation
from datetime import datetime
from django.shortcuts import render
from django.utils import timezone
from .models import Loan, LoanRepayment

SWAP_LOAN_TYPES      = ['FIXED DEPOSITS', 'THRIFT FUNDS', 'WELFARE COLLECTIONS']
EXPAND_SOURCE_TYPES  = ['THRIFT FUNDS', 'WELFARE COLLECTIONS']   # expand source entries


def safe_decimal(value):
    try:
        return Decimal(str(value or 0).strip() or '0')
    except Exception:
        return Decimal('0')


class SourceEntry:
    """
    Represents a single deposit entry from a Loan's source JSON field.
    Mimics the attribute interface the template expects for a receipt row.
    """
    def __init__(self, loan, entry):
        date_str = entry.get('date', '')
        try:
            naive_dt = datetime.strptime(date_str, '%Y-%m-%d')
            self.created_at = timezone.make_aware(naive_dt)
        except Exception:
            self.created_at = loan.created_at

        breakdown           = entry.get('breakdown', {})
        self.cash           = breakdown.get('cash',           '0')
        self.online         = breakdown.get('online',         '0')
        self.bank1          = breakdown.get('bank1',          '0')
        self.bank2          = breakdown.get('bank2',          '0')
        self.adj            = breakdown.get('adj',            '0')
        self.opening_balance = breakdown.get('opening_balance', '0')
        self.amount         = entry.get('amount', '0')

        # Keep reference to original loan so template can access loan.gen_no etc.
        self.loan           = loan
        self.gen_no         = loan.gen_no
        self.name           = loan.name
        self.code           = loan.code or str(loan.id)
        self.type_of_loan   = loan.type_of_loan


def cash_book(request):
    # ── Fetch raw querysets ──────────────────────────────────────────────────
    transactions = list(
        LoanRepayment.objects.select_related('loan').order_by('-created_at', '-id')
    )
    payments = list(
        Loan.objects.all().order_by('-created_at', '-id')
    )

    # ── CashEntry rows ───────────────────────────────────────────────────────
    cash_entries = CashEntry.objects.all().order_by('-datetime')

    class CashBookEntry:
        def __init__(self, cash_entry):
            raw_amount   = Decimal(cash_entry.amount)
            self.amount  = abs(raw_amount)
            t            = cash_entry.type_of_cash
            self.cash            = self.amount if t == "Cash"           else Decimal('0')
            self.bank1           = self.amount if t == "Bank1"          else Decimal('0')
            self.bank2           = self.amount if t == "Bank2"          else Decimal('0')
            self.adj             = self.amount if t == "Adjustment"     else Decimal('0')
            self.opening_balance = self.amount if t == "opening balance" else Decimal('0')
            self.type_of_loan    = cash_entry.type_of_loan
            self.loan            = type('LoanObj', (), {
                'id':           cash_entry.code,
                'type_of_loan': cash_entry.type_of_loan,
            })()
            self.remarks    = cash_entry.remarks
            self.code       = cash_entry.code
            self.created_at = cash_entry.datetime
            self.is_negative = raw_amount < 0

    for entry in cash_entries:
        cb = CashBookEntry(entry)
        if cb.is_negative:
            payments.append(cb)
        elif entry.type_of_cash in SWAP_LOAN_TYPES:
            payments.append(cb)
        else:
            transactions.append(cb)

    # ── Swap logic ───────────────────────────────────────────────────────────
    new_transactions, new_payments = [], []

    for t in transactions:
        loan_type = getattr(t.loan, 'type_of_loan', None) if hasattr(t, 'loan') else None
        (new_payments if loan_type in SWAP_LOAN_TYPES else new_transactions).append(t)

    for p in payments:
        if hasattr(p, 'loan'):
            loan_type = getattr(p.loan, 'type_of_loan', None)
        else:
            loan_type = getattr(p, 'type_of_loan', None)
        (new_transactions if loan_type in SWAP_LOAN_TYPES else new_payments).append(p)

    transactions = new_transactions
    payments     = new_payments

    # ── OtherCashTransaction ─────────────────────────────────────────────────
    transactions.extend(OtherCashTransaction.objects.filter(transaction_type='RECEIPT'))
    payments.extend(OtherCashTransaction.objects.filter(transaction_type='PAYMENT'))

    # ── Expand THRIFT / WELFARE source entries into individual rows ──────────
    expanded_transactions = []
    for t in transactions:
        # Determine if this is a Loan with expandable source
        loan_type = getattr(t, 'type_of_loan', None)
        if loan_type is None and hasattr(t, 'loan'):
            loan_type = getattr(t.loan, 'type_of_loan', None)

        if (
            loan_type in EXPAND_SOURCE_TYPES
            and isinstance(t, Loan)           # only raw Loan objects carry source
            and getattr(t, 'source', None)
        ):
            try:
                entries = json.loads(t.source)
                for entry in entries:
                    expanded_transactions.append(SourceEntry(t, entry))
                continue                       # skip the original single-row loan
            except Exception:
                pass                           # fall through and keep original row

        expanded_transactions.append(t)

    transactions = expanded_transactions

    # ── Sort ─────────────────────────────────────────────────────────────────
    transactions.sort(
    key=lambda x: x.created_at.replace(tzinfo=None) if x.created_at else None,
    reverse=True
)
    payments.sort(key=lambda x: x.created_at, reverse=True)

    # ── Helpers ──────────────────────────────────────────────────────────────
    def get_adj(obj):
        return safe_decimal(obj.adj) if hasattr(obj, 'adj') else Decimal('0')

    def get_total(obj):
        return (
            safe_decimal(getattr(obj, 'cash',            0)) +
            safe_decimal(getattr(obj, 'bank1',           0)) +
            safe_decimal(getattr(obj, 'bank2',           0)) +
            get_adj(obj) +
            safe_decimal(getattr(obj, 'opening_balance', 0))
        )

    # ── Totals ───────────────────────────────────────────────────────────────
    transactions_totals = {
        'total_cash':            sum(safe_decimal(getattr(t, 'cash',            0)) for t in transactions),
        'total_bank1':           sum(safe_decimal(getattr(t, 'bank1',           0)) for t in transactions),
        'total_bank2':           sum(safe_decimal(getattr(t, 'bank2',           0)) for t in transactions),
        'total_adj':             sum(get_adj(t)                                     for t in transactions),
        'total_opening_balance': sum(safe_decimal(getattr(t, 'opening_balance', 0)) for t in transactions),
    }

    payments_totals = {
        'total_cash':            sum(safe_decimal(getattr(p, 'cash',            0)) for p in payments),
        'total_bank1':           sum(safe_decimal(getattr(p, 'bank1',           0)) for p in payments),
        'total_bank2':           sum(safe_decimal(getattr(p, 'bank2',           0)) for p in payments),
        'total_adj':             sum(get_adj(p)                                     for p in payments),
        'total_opening_balance': sum(safe_decimal(getattr(p, 'opening_balance', 0)) for p in payments),
        'total_amount':          sum(get_total(p)                                   for p in payments),
    }

    receipts_totals = {
        'cash':  transactions_totals['total_cash'],
        'bank1': transactions_totals['total_bank1'],
        'bank2': transactions_totals['total_bank2'],
        'adj':   transactions_totals['total_adj'],
    }
    payments_totals_cards = {
        'cash':  payments_totals['total_cash'],
        'bank1': payments_totals['total_bank1'],
        'bank2': payments_totals['total_bank2'],
        'adj':   payments_totals['total_adj'],
    }

    receipts_opening = transactions_totals['total_opening_balance']
    payments_opening = payments_totals['total_opening_balance']

    withdrawals = {
        'cash':            receipts_totals['cash']  - payments_totals_cards['cash'],
        'bank1':           receipts_totals['bank1'] - payments_totals_cards['bank1'],
        'bank2':           receipts_totals['bank2'] - payments_totals_cards['bank2'],
        'adj':             receipts_totals['adj']   - payments_totals_cards['adj'],
        'opening_balance': receipts_opening         - payments_opening,
    }

    total_receipts = sum(transactions_totals.values())
    total_payments = payments_totals['total_amount']
    available_balance = total_receipts - total_payments

    return render(request, 'cash_book.html', {
        'transactions':          transactions,
        'payments':              payments,
        'transactions_totals':   transactions_totals,
        'payments_totals':       payments_totals,
        'available_balance':     available_balance,
        'withdrawals':           withdrawals,
    })
from datetime import datetime
def loan_transactions_detail(request, loan_id, month):
    # Get the loan object (from either Loan or InterestLoan)
    try:
        loan = Loan.objects.get(id=loan_id)
    except Loan.DoesNotExist:
        loan = get_object_or_404(InterestLoan, id=loan_id)

    # Parse the month
    selected_month = month + '-01'
    try:
        month_date = datetime.strptime(selected_month, '%Y-%m-%d')
        month_name = calendar.month_name[month_date.month]
        year = month_date.year
    except ValueError:
        return HttpResponseBadRequest("Invalid month format.")

    # Get repayments for the selected loan and month
    repayments = LoanRepayment.objects.filter(
        loan=loan,
        created_at__year=month[:4],
        created_at__month=month[5:]
    )

    if request.method == 'POST':
        for repayment in repayments:
            save_button = f"save_{repayment.code}"
            delete_button = f"delete_{repayment.code}"

            # Handle deletion
            if delete_button in request.POST:
                repayment.delete()
                return redirect('loan_transactions_detail', loan_id=loan_id, month=month)

            # Handle update/save
            if save_button in request.POST:
                def get_decimal(field_name, default):
                    try:
                        return Decimal(request.POST.get(field_name, default).strip() or default)
                    except (InvalidOperation, TypeError):
                        return Decimal(default)

                cash = get_decimal(f"cash_{repayment.code}", '0')
                bank1 = get_decimal(f"bank1_{repayment.code}", '0')
                bank2 = get_decimal(f"bank2_{repayment.code}", '0')
                adj = get_decimal(f"adj_{repayment.code}", '0')
                total_payment = cash + bank1 + bank2 + adj

                # Calculate remaining principal and interest
                previous = LoanRepayment.objects.filter(
                    loan=loan
                ).exclude(id=repayment.id).aggregate(
                    total_paid_principal=Sum('paid_to_principal'),
                    total_paid_interest=Sum('paid_to_interest')
                )

                total_paid_principal = previous['total_paid_principal'] or Decimal('0')
                total_paid_interest = previous['total_paid_interest'] or Decimal('0')

                loan_amount = loan.amount or Decimal('0')
                loan_interest = loan.interest or Decimal('0')

                remaining_principal = loan_amount - total_paid_principal
                remaining_interest = loan_interest - total_paid_interest

                paid_to_interest = min(remaining_interest, total_payment)
                leftover = total_payment - paid_to_interest
                paid_to_principal = min(remaining_principal, leftover)

                # Save updated repayment
                repayment.cash = cash
                repayment.bank1 = bank1
                repayment.bank2 = bank2
                repayment.adj = adj
                repayment.total_payment = total_payment
                repayment.paid_to_interest = paid_to_interest
                repayment.paid_to_principal = paid_to_principal
                repayment.save()

                return redirect('loan_transactions_detail', loan_id=loan_id, month=month)

    # Prepare transaction data for the template
    transaction_data = []
    for r in repayments:
        transaction_data.append({
            'total_payment': r.total_payment,
            'paid_to_interest': r.paid_to_interest,
            'paid_to_principal': r.paid_to_principal,
            'payment_mode': r.payment_mode,
            'remarks': r.remarks,
            'created_at': r.created_at,
            'cash': r.cash,
            'bank1': r.bank1,
            'bank2': r.bank2,
            'adj': r.adj,
            'code': r.code,
        })

    return render(request, 'loan_transactions_detail.html', {
        'loan': loan,
        'transactions': transaction_data,
        'month': f"{month_name} {year}",
    })


#------------------------------------------------------------------------------------------------------------------------------------------------------------------------
from datetime import datetime
from datetime import datetime
from django.http import JsonResponse
from django.db import IntegrityError
from decimal import Decimal, InvalidOperation
from django.db import IntegrityError
from datetime import datetime
from django.http import JsonResponse
from django.http import JsonResponse

# def submit_new_table(request):
#     if request.method == 'POST':

#         gen_no = request.POST.get('gen_no', '').strip()
#         loan_type = request.POST.get('Loan Type', '').strip()
#         amount = request.POST.get('Amount')
#         cash = request.POST.get('Cash')
#         online = request.POST.get('Online')
#         bank1 = request.POST.get('Bank1')
#         bank2 = request.POST.get('Bank2')
#         adj = request.POST.get('Adj')
#         opening_balance = request.POST.get('opening_balance')
#         loan_date_str = request.POST.get('date')
#         ref = request.POST.get('ref', '').strip()

#         if not gen_no or not loan_type or not amount:
#             return JsonResponse({'status': 'error', 'message': 'Required fields are missing.'}, status=400)

#         user = User.objects.filter(code=gen_no).first()
#         if not user:
#             return JsonResponse({'status': 'error', 'message': 'User not found.'}, status=404)

#         def to_decimal(val):
#             try:
#                 return Decimal(str(val).strip())
#             except Exception:
#                 return Decimal("0")

#         amt             = to_decimal(amount)
#         cash            = to_decimal(cash)
#         bank1           = to_decimal(bank1)
#         bank2           = to_decimal(bank2)
#         adj             = to_decimal(adj)
#         opening_balance = to_decimal(opening_balance)
#         total_amount    = amt

#         # =========================
#         # 🔥 REF DUPLICATE CHECK
#         # =========================
#         if ref:
#             if Loan.objects.filter(code=ref).exists():
#                 return JsonResponse({
#                     'status': 'error',
#                     'message': f'Reference "{ref}" already exists. Please use a different one.'
#                 }, status=400)

#         # =========================
#         # 🔥 CREATE NEW LOAN
#         # =========================
#         loan_data = {
#             'gen_no':          gen_no,
#             'name':            user.name,
#             'amount':          total_amount,
#             'cash':            str(cash),
#             'online':          online,
#             'bank1':           str(bank1),
#             'bank2':           str(bank2),
#             'adj':             str(adj),
#             'opening_balance': opening_balance,
#             'type_of_loan':    loan_type,
#         }

#         form = LoanForm(loan_data)

#         if not form.is_valid():
#             return JsonResponse({'status': 'error', 'message': 'Form invalid'}, status=400)

#         loan = form.save(commit=False)

#         if ref:
#             loan.code = ref

#         if loan_date_str:
#             try:
#                 loan.created_at = datetime.strptime(loan_date_str, "%Y-%m-%d")
#             except ValueError:
#                 pass

#         loan.interest = 0

#         try:
#             loan.save()
#         except IntegrityError as e:
#             error_str = str(e).lower()
#             if 'unique' in error_str or 'duplicate' in error_str:
#                 return JsonResponse({
#                     'status': 'error',
#                     'message': f'Reference "{ref}" was just taken by another entry. Please try a different one.'
#                 }, status=409)
#             raise

#         send_loan_email(user.Email)

#         return JsonResponse({'status': 'success', 'message': 'New loan created'})

#     return JsonResponse({'status': 'error', 'message': 'Invalid request'}, status=405)


def search_user_codes(request):
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        term = request.GET.get('term', '')
        if term:
            # Normalize the input by removing spaces and converting to lower case
            normalized_term = term.replace(" ", "").lower()

            # Search in User model for code
            users = User.objects.filter(code__icontains=normalized_term)
            if users.exists():
                user_code_name = list(users.values('code', 'name'))
                return JsonResponse(user_code_name, safe=False)  # Return user code and name

            # Search in Loan model for code
            loans = Loan.objects.filter(code__icontains=normalized_term)
            if loans.exists():
                # If loan is found, get the gen_no and find users associated with that gen_no
                gen_no = list(loans.values_list('gen_no', flat=True))
                
                # Find users by the found gen_no
                users = User.objects.filter(code__in=gen_no)  # Adjust field as necessary
                if users.exists():
                    user_code_name = list(users.values('code', 'name'))
                    return JsonResponse(user_code_name, safe=False)  # Return user code and name

                return JsonResponse([], safe=False)
            # Search in User model for name with normalized check
            users_by_name = User.objects.filter(
                Q(name__icontains=normalized_term)
            )
            if users_by_name.exists():
                user_code_name_by_name = list(users_by_name.values('code', 'name'))
                return JsonResponse(user_code_name_by_name, safe=False)  # Return user code and name by name
            
            # Search InterestLoan for loan codes associated with original loans
            interest_loans = InterestLoan.objects.filter(code__icontains=normalized_term)
            if interest_loans.exists():
                # Assuming `original_loan` is a ForeignKey to Loan
                loan_ids = interest_loans.values_list('original_loan', flat=True)
                loans_with_gen_no = Loan.objects.filter(id__in=loan_ids).values_list('gen_no', flat=True)
                
                # Find users by the found gen_no
                users = User.objects.filter(code__in=list(loans_with_gen_no))  # Adjust field as necessary
                if users.exists():
                    user_code_name = list(users.values('code', 'name'))
                    return JsonResponse(user_code_name, safe=False)  # Return user code and name

                return JsonResponse([], safe=False)

        return JsonResponse([], safe=False)  # Return an empty list if no matches are found
    return JsonResponse({'error': 'Invalid request'}, status=400)

# from decimal import Decimal, ROUND_HALF_UP, ROUND_DOWN
# from django.db.models import F
# from .models import Loan, InterestRate

# EXCLUDED_TYPES = ['ADMISSION FEES', 'OTHER RECEIPTS', 'CASH WITHDRAWALS']
# def update_loans_interest():
#     print("DAILY INTEREST JOB STARTED")

#     loans = Loan.objects.filter(
#         loan_status='Active'
#     ).exclude(type_of_loan__in=EXCLUDED_TYPES)

#     print("Loans found:", loans.count())

#     for loan in loans:
#         loan_amount = loan.amount
#         if not loan_amount:
#             continue

#         try:
#             rate_obj = InterestRate.objects.get(
#                 Type_of_Receipt=loan.type_of_loan
#             )
#             annual_rate = Decimal(rate_obj.interest) / Decimal('100')
#         except InterestRate.DoesNotExist:
#             print("Rate missing for:", loan.type_of_loan)
#             continue

#         daily_interest = loan_amount * annual_rate / Decimal('365')

#         if daily_interest % 1 == Decimal('0.50'):
#             daily_interest = daily_interest.quantize(
#                 Decimal('1'), rounding=ROUND_DOWN
#             )
#         else:
#             daily_interest = daily_interest.quantize(
#                 Decimal('1'), rounding=ROUND_HALF_UP
#             )

#         print(f"Loan {loan.id} → interest added = {daily_interest}")

#         Loan.objects.filter(pk=loan.pk).update(
#             interest=F('interest') + daily_interest
#         )

#     print("DAILY INTEREST JOB FINISHED")




from decimal import Decimal, ROUND_HALF_UP, ROUND_DOWN
from django.db.models import F
from .models import Loan, InterestRate
from decimal import Decimal, ROUND_HALF_UP, ROUND_DOWN
from django.db.models import F
from django.db.models.functions import Coalesce
from django.utils import timezone

EXCLUDED_TYPES = ['ADMISSION FEES', 'OTHER RECEIPTS', 'CASH WITHDRAWALS']

def update_loans_interest():
    print("DAILY INTEREST JOB STARTED")

    now = timezone.now()  # current datetime

    loans = Loan.objects.filter(
        loan_status='Active'
    ).exclude(type_of_loan__in=EXCLUDED_TYPES)

    print("Loans found:", loans.count())

    for loan in loans:
        print("\n--- Loan", loan.id, "---")
        print("Amount:", loan.amount)
        print("Type:", repr(loan.type_of_loan))
        print("Interest so far:", loan.interest)
        print("Created at:", loan.created_at)

        # Skip loans whose created_at is in the future
        if loan.created_at > now:
            print(f"⛔ Skipped: loan {loan.gen_no} is a future loan")
            continue

        if not loan.amount:
            print("⛔ Skipped: amount is empty")
            continue

        try:
            rate_obj = InterestRate.objects.get(
                Type_of_Receipt=loan.type_of_loan
            )
            print("✅ Rate found:", rate_obj.interest)
            annual_rate = Decimal(rate_obj.interest) / Decimal('100')
        except InterestRate.DoesNotExist:
            print("⛔ Rate missing for:", repr(loan.type_of_loan))
            continue

        daily_interest = loan.amount * annual_rate / Decimal('365')
        print("Raw daily interest:", daily_interest)

        fractional = daily_interest % 1
        if fractional == Decimal('0.5'):
            daily_interest = daily_interest.quantize(Decimal('1'), rounding=ROUND_DOWN)
        else:
            daily_interest = daily_interest.quantize(Decimal('1'), rounding=ROUND_HALF_UP)

        print("Final interest added:", daily_interest)

        # Update interest safely
        Loan.objects.filter(pk=loan.pk).update(
            interest=Coalesce(F('interest'), Decimal('0')) + daily_interest
        )

    print("DAILY INTEREST JOB FINISHED")



import time
from decimal import Decimal
from threading import Thread
from django.db import connection
from django.db.models import F
from .models import Loan

EXCLUDED_TYPES = ['ADMISSION FEES', 'OTHER RECEIPTS', 'CASH WITHDRAWALS']

def table_exists(table_name):
    """Check if table exists in the database"""
    return table_name in connection.introspection.table_names()
def home(request):
    entries = InterestLoan.objects.all()
    return render(request, 'home.html', {'entries': entries})
from django.shortcuts import render, redirect
from django.contrib import messages
from .models import AddCash

def add_cash_view(request):
    if request.method == 'POST':
        amount = request.POST.get('amount')
        type_of_cash = request.POST.get('type_of_cash')
        remarks = request.POST.get('remarks', '')

        # validation
        if not amount or not type_of_cash:
            messages.error(request, "Amount and Type are required.")
            return redirect('add_cash')

        try:
            amount = float(amount)
        except ValueError:
            messages.error(request, "Amount must be a valid number.")
            return redirect('add_cash')

        # save
        AddCash.objects.create(
            amount=amount,
            type_of_cash=type_of_cash,
            remarks=remarks
        )

        messages.success(request, "Cash entry added successfully!")
        return redirect('add_cash')

    return render(request, 'add_cash.html')

from django.shortcuts import render, redirect
from django.contrib import messages
from .models import AddCash

def add_cash_view(request):
    if request.method == 'POST':
        amount = request.POST.get('amount')
        type_of_cash = request.POST.get('type_of_cash')
        remarks = request.POST.get('remarks', '')

        # validation
        if not amount or not type_of_cash:
            messages.error(request, "Amount and Type are required.")
            return redirect('add_cash')

        try:
            amount = float(amount)
        except ValueError:
            messages.error(request, "Amount must be a valid number.")
            return redirect('add_cash')

        # save
        AddCash.objects.create(
            amount=amount,
            type_of_cash=type_of_cash,
            remarks=remarks
        )

        messages.success(request, "Cash entry added successfully!")
        return redirect('add_cash')

    # fetch all entries
    cash_entries = AddCash.objects.all().order_by('-datetime')  # latest first
    return render(request, 'add_cash.html', {"cash_entries": cash_entries})

def reports_view(request):
    # Your logic to fetch report data
    users = User.objects.all().order_by('name')  # Fetch all users
    context = {}
    return render(request, 'reports.html', context)

import csv

from decimal import Decimal
from django.shortcuts import render
from django.http import HttpResponse
from django.utils.timezone import localtime
from openpyxl import Workbook
from .models import User, Loan, LoanRepayment

# Categories
LOAN_REPAYMENTS = ['MTL LOAN', 'FDL LOAN', 'KVP/NSC LOAN']
DEPOSIT_REPAYMENTS = ['FIXED DEPOSITS', 'THRIFT FUNDS', 'WELFARE COLLECTIONS']
OTHER_RECEIPTS = ['ADMISSION FEES', 'OTHER RECEIPTS', 'CASH WITHDRAWALS']

def safe_decimal(value):
    try:
        return Decimal(value or 0)
    except:
        return Decimal(0)

# ---------------- REPORTS PAGE ----------------
def reports_view(request):
    users = User.objects.all().order_by('name')
    return render(request, 'reports.html', {'users': users})

# ---------------- DOWNLOAD USERS ----------------
from datetime import datetime
from django.http import HttpResponse
from openpyxl import Workbook
from .models import User

def download_users(request):
    users = User.objects.all()
    wb = Workbook()
    ws = wb.active
    ws.title = "Users"

    ws.append(["ID", "Name", "Mobile", "Email", "Code", "Age", "Bank Account 1", "IFSC 1", "Bank Account 2", "IFSC 2"])

    for u in users:
        ws.append([
            u.id, u.name, u.Mobile, u.Email, 
            u.code, u.Age, 
            u.AccountNo1, u.IFSCcode, 
            u.AccountNo2, u.IFSCcode2
        ])

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename=users_{timestamp}.xlsx'

    wb.save(response)
    return response


# ---------------- DOWNLOAD GENERAL RECEIPTS ----------------
from datetime import datetime
from django.http import HttpResponse
from openpyxl import Workbook
from django.utils.timezone import localtime

def download_receipts(request):
    records = Loan.objects.filter(
        type_of_loan__in=LOAN_REPAYMENTS + DEPOSIT_REPAYMENTS + OTHER_RECEIPTS
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "Receipts"

    ws.append(["ID", "User", "Type", "Cash", "Bank1", "Bank2", "Adjustment", "Amount", "Date"])

    for r in records:
        date_val = localtime(r.created_at).replace(tzinfo=None)
        ws.append([
            r.id,
            r.name,
            r.type_of_loan,
            safe_decimal(r.cash),
            safe_decimal(r.bank1),
            safe_decimal(r.bank2),
            safe_decimal(r.adj),
            safe_decimal(r.amount),
            date_val
        ])

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )

    # FIXED HERE ↓↓↓
    response['Content-Disposition'] = (
        f'attachment; filename=payments_{datetime.now().strftime("%Y%m%d_%H%M%S")}.xlsx'
    )

    wb.save(response)
    return response

# ---------------- DOWNLOAD GENERAL PAYMENTS ----------------
from datetime import datetime
from django.http import HttpResponse
from openpyxl import Workbook
from django.utils.timezone import localtime

def download_payments():
    records = LoanRepayment.objects.all().select_related('loan')

    wb = Workbook()
    ws = wb.active
    ws.title = "Payments"

    ws.append([
        "ID", "User", "Type", "Cash", "Bank1", "Bank2",
        "Adjustment", "Total Payment", "Date"
    ])

    for r in records:
        date_val = localtime(r.created_at).replace(tzinfo=None)
        ws.append([
            r.id,
            r.loan.name,
            r.loan.type_of_loan,
            safe_decimal(r.cash),
            safe_decimal(r.bank1),
            safe_decimal(r.bank2),
            safe_decimal(r.adj),
            safe_decimal(r.total_payment),
            date_val
        ])

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )

    # FIXED HERE ↓↓↓
    response['Content-Disposition'] = (
        f'attachment; filename=reciepts_{datetime.now().strftime("%Y%m%d_%H%M%S")}.xlsx'
    )

    wb.save(response)
    return response

# ---------------- DOWNLOAD USER-SPECIFIC REPORT ----------------
from decimal import Decimal
from django.http import HttpResponse
from django.utils.timezone import localtime
from openpyxl import Workbook
from datetime import datetime  # ✅ Use this style
from .models import User, Loan, LoanRepayment

# Categories
LOAN_REPAYMENTS = ['MTL LOAN', 'FDL LOAN', 'KVP/NSC LOAN']
DEPOSIT_REPAYMENTS = ['FIXED DEPOSITS', 'THRIFT FUNDS', 'WELFARE COLLECTIONS']
OTHER_RECEIPTS = ['ADMISSION FEES', 'OTHER RECEIPTS', 'CASH WITHDRAWALS']

def safe_decimal(value):
    try:
        return Decimal(value or 0)
    except:
        return Decimal(0)

def download_user_report(request):
    if request.method != "POST":
        return HttpResponse("Invalid request")

    user_id = request.POST.get('user')
    category = request.POST.get('category')

    if not user_id or not category:
        return HttpResponse("User and category are required")

    # Get user object
    try:
        user_obj = User.objects.get(id=user_id)
    except User.DoesNotExist:
        return HttpResponse("User not found")

    records = []

    # Filter records based on category
    if category == 'loan_repayments':
        records = LoanRepayment.objects.filter(
            loan__name=user_obj.name,
            loan__type_of_loan__in=LOAN_REPAYMENTS
        ).select_related('loan')

    elif category == 'deposit_repayments':
        records = LoanRepayment.objects.filter(
            loan__name=user_obj.name,
            loan__type_of_loan__in=DEPOSIT_REPAYMENTS
        ).select_related('loan')

    elif category == 'other_receipts':
        records = Loan.objects.filter(
            name=user_obj.name,
            type_of_loan__in=OTHER_RECEIPTS
        )

    # Create Excel workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "User Report"

    # Header
    ws.append([
        "ID", "User", "Type", "Cash", "Bank1", "Bank2", "Adjustment", "Amount/Total Payment", "Date"
    ])

    # Add data rows
    for r in records:
        date_val = localtime(r.created_at).replace(tzinfo=None)
        if hasattr(r, 'loan'):  # LoanRepayment
            ws.append([
                r.id,
                r.loan.name,
                r.loan.type_of_loan,
                safe_decimal(r.cash),
                safe_decimal(r.bank1),
                safe_decimal(r.bank2),
                safe_decimal(r.adj),
                safe_decimal(r.total_payment),
                date_val
            ])
        else:  # Loan (Other Receipts)
            ws.append([
                r.id,
                r.name,
                r.type_of_loan,
                safe_decimal(r.cash),
                safe_decimal(r.bank1),
                safe_decimal(r.bank2),
                safe_decimal(r.adj),
                safe_decimal(r.amount),
                date_val
            ])

    # Prepare HTTP response
    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    filename = f"user_report_{user_obj.name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    response['Content-Disposition'] = f'attachment; filename={filename}'

    wb.save(response)
    return response

from decimal import Decimal
from django.db.models import Sum, Value, DecimalField
from django.db.models.functions import Coalesce
from .models import Loan, LoanRepayment, OtherCashTransaction, User


# Safe decimal conversion
def safe_decimal(value):
    try:
        return Decimal(value or 0)
    except Exception:
        return Decimal('0')

from decimal import Decimal
from django.shortcuts import render
from django.db.models import Sum, Value, DecimalField
from django.db.models.functions import Coalesce
from .models import User, Loan, LoanRepayment, OtherCashTransaction

def safe_decimal(val):
    """Convert safely to Decimal."""
    try:
        return Decimal(val or 0)
    except:
        return Decimal(0)

def reports_view(request):
    # ===================== CATEGORY SETUP =====================
    LOAN_TYPES = ['MTL LOAN', 'FDL LOAN', 'KVP/NSC LOAN']
    DEPOSIT_TYPES = ['FIXED DEPOSITS', 'THRIFT FUNDS', 'WELFARE COLLECTIONS']
    OTHER_TYPES = ['ADMISSION FEES', 'OTHER RECEIPTS', 'SALARY PAID', 'OFFICE EXPENSES', 'OTHER PAYMENTS']

    # ===================== FETCH ALL DATA =====================
    loans_qs = Loan.objects.filter(type_of_loan__in=LOAN_TYPES).order_by('gen_no', 'id')
    deposits_qs = Loan.objects.filter(type_of_loan__in=DEPOSIT_TYPES).order_by('gen_no', 'id')
    transactions_qs = OtherCashTransaction.objects.all().order_by('-id')

    # ===================== FETCH BALANCES DIRECTLY FROM DB =====================
    def fetch_rows(qs):
        """Fetch balance directly from DB instead of computing from repayments"""
        rows = []
        for loan in qs:
            rows.append({
                'id': loan.id,
                'gen_no': loan.gen_no,
                'name': loan.name,
                'ref': loan.code or '',
                'type': loan.type_of_loan,
                'amount': safe_decimal(loan.amount),
                'interest': safe_decimal(loan.interest),
                'balance': safe_decimal(loan.balance),  # <-- fetch directly from DB
                'created_at': getattr(loan, 'created_at', None),
                'status': loan.loan_status or 'Active',  # directly from DB
            })
        return rows

    loans = fetch_rows(loans_qs)
    deposits = fetch_rows(deposits_qs)

    # ===================== OTHER TRANSACTIONS =====================
    user_map = {u.code: u.name for u in User.objects.all()}

    others = []
    for txn in transactions_qs:
        others.append({
            'id': txn.id,
            'gen_no': txn.gen_no,
            'name': user_map.get(txn.gen_no, 'Unknown'),
            'type_of_loan': txn.type_of_loan,
            'ref': txn.code or '',
            'amount': safe_decimal(txn.amount),
            'created_at': txn.created_at,
        })

    return render(request, 'reports.html', {
        'LOAN_TYPES': LOAN_TYPES,
        'DEPOSIT_TYPES': DEPOSIT_TYPES,
        'OTHER_TYPES': OTHER_TYPES,
        'loans': loans,
        'deposits': deposits,
        'others': others,
    })


from django.shortcuts import render
from .models import User

def download_reports(request):
    users = User.objects.all().order_by('name')  # fetch all users
    return render(request, 'download_reports.html', {'users': users})


from django.shortcuts import render, redirect
from django.contrib import messages
from .models import CashEntry
import random
from datetime import datetime
from decimal import Decimal
import random

def cash_entry_view(request):
    if request.method == "POST":
        amount = request.POST.get("amount")
        type_of_cash = request.POST.get("type_of_cash")
        remarks = request.POST.get("remarks", "")
        transfer_date = request.POST.get("transfer_date")

        if amount and type_of_cash:

            if transfer_date:
                dt = datetime.strptime(transfer_date, "%Y-%m-%d")
            else:
                dt = datetime.now()

            last_entry = CashEntry.objects.filter(code__startswith='CA').order_by('-id').first()

            if last_entry and last_entry.code:
                last_number = int(last_entry.code.replace('CA', ''))
                new_number = last_number + 1
            else:
                new_number = 1

            code = f"CA{str(new_number).zfill(4)}"
            CashEntry.objects.create(
                amount=Decimal(amount),
                type_of_cash=type_of_cash,
                remarks=remarks,
                code=code,
                datetime=dt,
                type_of_loan="AddCash"
            )

            # messages.success(request, f"Amount added successfully! Code: {code}")
            return redirect("cash_entry")

        else:
            messages.error(request, "Please fill all required fields.")

    cash_entries = CashEntry.objects.all().order_by("-datetime")
    return render(request, "add_cash.html", {"cash_entries": cash_entries})
# today

from decimal import Decimal
from django.shortcuts import render
from django.db.models import Sum, Value, DecimalField
from django.db.models.functions import Coalesce
from .models import Loan, LoanRepayment


def safe_decimal(value):
    try:
        return Decimal(value or 0)
    except:
        return Decimal('0')


def download_reports_view(request):

    # CATEGORIES
    LOAN_TYPES = ['MTL LOAN', 'FDL LOAN', 'KVP/NSC LOAN']
    DEPOSIT_TYPES = ['FIXED DEPOSITS', 'THRIFT FUNDS', 'WELFARE COLLECTIONS']
    OTHER_TYPES = ['ADMISSION FEES', 'OTHER RECEIPTS', 'CASH WITHDRAWALS']

    # Get selected type from GET
    selected_type = request.GET.get("type")       # ex: ?type=MTL LOAN

    rows = []
    summary = {"interest": 0, "payments": 0, "deposits": 0}

    if selected_type:
        loans = Loan.objects.filter(type_of_loan=selected_type).order_by("gen_no")

        for loan in loans:
            agg = LoanRepayment.objects.filter(loan=loan).aggregate(
                paid_principal=Coalesce(Sum("paid_to_principal"), Value(0), output_field=DecimalField()),
                paid_interest=Coalesce(Sum("paid_to_interest"), Value(0), output_field=DecimalField()),
                deposits=Coalesce(Sum("deposits"), Value(0), output_field=DecimalField())
            )

            paid_principal = safe_decimal(agg["paid_principal"])
            paid_interest = safe_decimal(agg["paid_interest"])
            deposits = safe_decimal(agg["deposits"])

            interest_remaining = loan.interest - paid_interest
            principal_remaining = loan.amount - paid_principal

            rows.append({
                "loan": loan,
                "principal_remaining": principal_remaining,
                "interest_remaining": interest_remaining,
                "total_payments": paid_principal + paid_interest,
                "total_deposits": deposits
            })

            # Build summary cards
            summary["interest"] += interest_remaining
            summary["payments"] += paid_principal + paid_interest
            summary["deposits"] += deposits

    context = {
        "LOAN_TYPES": LOAN_TYPES,
        "DEPOSIT_TYPES": DEPOSIT_TYPES,
        "OTHER_TYPES": OTHER_TYPES,

        "selected_type": selected_type,
        "rows": rows,
        "summary": summary,
    }

    return render(request, "download_reports.html", context)


from django.shortcuts import render
from django.http import HttpResponse
import xlsxwriter
from .models import Loan, LoanRepayment
from decimal import Decimal

SWAP_LOAN_TYPES = ['FIXED DEPOSITS', 'THRIFT FUNDS', 'WELFARE COLLECTIONS']

def safe_decimal(value):
    try:
        return Decimal(value or 0)
    except:
        return Decimal(0)

def download_reports(request):
    # Fetch all transactions (LoanRepayment)
    transactions = list(LoanRepayment.objects.select_related('loan').order_by('-created_at', '-id'))
    # Fetch all payments (Loan)
    payments = list(Loan.objects.all().order_by('-created_at', '-id'))

    # ---------------- Swap Logic ----------------
    new_transactions, new_payments = [], []
    for t in transactions:
        loan_type = t.loan.type_of_loan
        if loan_type in SWAP_LOAN_TYPES:
            new_payments.append(t)
        else:
            new_transactions.append(t)

    for p in payments:
        if p.type_of_loan in SWAP_LOAN_TYPES:
            new_transactions.append(p)
        else:
            new_payments.append(p)

    transactions = new_transactions
    payments = new_payments

    return render(request, 'download_reports.html', {
        'transactions': transactions,
        'payments': payments,
    })

def get_loan_type(obj):
    """Return loan type from Loan or LoanRepayment safely."""
    if hasattr(obj, "loan"):          # LoanRepayment
        return obj.loan.type_of_loan
    if hasattr(obj, "type_of_loan"):  # Loan
        return obj.type_of_loan
    return "-"

def get_amount(obj):
    """Return amount safely."""
    if hasattr(obj, "amount"):
        return obj.amount
    if hasattr(obj, "total_payment"):
        return obj.total_payment
    return 0
    
from django.http import HttpResponse
import xlsxwriter
from .models import Loan, LoanRepayment

SWAP_LOAN_TYPES = ['FIXED DEPOSITS', 'THRIFT FUNDS', 'WELFARE COLLECTIONS']

def safe_decimal(value):
    """Convert value to Decimal safely, treating invalid strings as 0."""
    from decimal import Decimal, InvalidOperation
    try:
        return Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return Decimal('0')

def get_loan_type(obj):
    """Safely return loan type from Loan or LoanRepayment."""
    if hasattr(obj, "loan"):  # LoanRepayment
        return getattr(obj.loan, "type_of_loan", "-")
    return getattr(obj, "type_of_loan", "-")  # Loan

def download_payments(request, loan_type=None):
    loan_type_filter = request.GET.get("type", loan_type)

    payments = list(Loan.objects.all().order_by('-created_at', '-id'))
    transactions = list(LoanRepayment.objects.select_related('loan').order_by('-created_at', '-id'))

    new_transactions, new_payments = [], []

    # Swap logic
    for t in transactions:
        lt = get_loan_type(t)
        if lt in SWAP_LOAN_TYPES:
            new_payments.append(t)
        else:
            new_transactions.append(t)

    for p in payments:
        lt = get_loan_type(p)
        if lt in SWAP_LOAN_TYPES:
            new_transactions.append(p)
        else:
            new_payments.append(p)

    payments = new_payments

    # Apply loan_type filter
    if loan_type_filter:
        loan_type_filter = loan_type_filter.upper()
        payments = [p for p in payments if get_loan_type(p).upper() == loan_type_filter]

    response = HttpResponse(content_type='application/vnd.ms-excel')
    response['Content-Disposition'] = f'attachment; filename="payments_{loan_type_filter or "all"}.xlsx"'

    workbook = xlsxwriter.Workbook(response, {'in_memory': True})
    ws = workbook.add_worksheet("Payments")

    headers = ['Date', 'Code', 'Loan Type', 'Cash', 'Bank1', 'Bank2', 'Adjustment', 'Amount']
    for col, h in enumerate(headers):
        ws.write(0, col, h)

    for row_num, p in enumerate(payments, 1):
        ws.write(row_num, 0, p.created_at.strftime('%d-%m-%Y'))
        ws.write(row_num, 1, getattr(p, 'code', getattr(p, 'loan_id', '-')))
        ws.write(row_num, 2, get_loan_type(p))
        ws.write(row_num, 3, safe_decimal(getattr(p, 'cash', 0)))
        ws.write(row_num, 4, safe_decimal(getattr(p, 'bank1', 0)))
        ws.write(row_num, 5, safe_decimal(getattr(p, 'bank2', 0)))
        ws.write(row_num, 6, safe_decimal(getattr(p, 'adj', 0)))
        # Use total_payment if LoanRepayment doesn't have 'amount'
        ws.write(row_num, 7, safe_decimal(getattr(p, 'amount', getattr(p, 'total_payment', 0))))

    workbook.close()
    return response

def download_receipts(request, loan_type=None):
    loan_type_filter = request.GET.get("type", loan_type)

    transactions = list(LoanRepayment.objects.select_related('loan').order_by('-created_at', '-id'))
    payments = list(Loan.objects.all().order_by('-created_at', '-id'))

    new_transactions, new_payments = [], []

    # Swap logic
    for t in transactions:
        lt = get_loan_type(t)
        if lt in SWAP_LOAN_TYPES:
            new_payments.append(t)
        else:
            new_transactions.append(t)

    for p in payments:
        lt = get_loan_type(p)
        if lt in SWAP_LOAN_TYPES:
            new_transactions.append(p)
        else:
            new_payments.append(p)

    transactions = new_transactions

    # Apply loan_type filter
    if loan_type_filter:
        loan_type_filter = loan_type_filter.upper()
        transactions = [t for t in transactions if get_loan_type(t).upper() == loan_type_filter]

    response = HttpResponse(content_type='application/vnd.ms-excel')
    response['Content-Disposition'] = f'attachment; filename="receipts_{loan_type_filter or "all"}.xlsx"'

    workbook = xlsxwriter.Workbook(response, {'in_memory': True})
    ws = workbook.add_worksheet("Receipts")

    headers = ['Date', 'Loan Id', 'Loan Type', 'Cash', 'Bank1', 'Bank2', 'Adjustment']
    for col, h in enumerate(headers):
        ws.write(0, col, h)

    for row_num, t in enumerate(transactions, 1):
        ws.write(row_num, 0, t.created_at.strftime('%d-%m-%Y'))
        ws.write(row_num, 1, getattr(t, 'loan_id', '-'))
        ws.write(row_num, 2, get_loan_type(t))
        ws.write(row_num, 3, safe_decimal(getattr(t, 'cash', 0)))
        ws.write(row_num, 4, safe_decimal(getattr(t, 'bank1', 0)))
        ws.write(row_num, 5, safe_decimal(getattr(t, 'bank2', 0)))
        ws.write(row_num, 6, safe_decimal(getattr(t, 'adj', 0)))

    workbook.close()
    return response
# from decimal import Decimal
# from django.shortcuts import render
# from django.db.models import Sum, Value, DecimalField
# from django.db.models.functions import Coalesce
# from .models import Loan, LoanRepayment


# # --------------------------------------------------
# # CONSTANTS
# # --------------------------------------------------

# SWAP_LOAN_TYPES = ['FIXED DEPOSITS', 'THRIFT FUNDS', 'WELFARE COLLECTIONS']


# # --------------------------------------------------
# # HELPERS
# # --------------------------------------------------

# def fmt(dt):
#     if dt:
#         return dt.strftime("%Y-%m-%d %H:%M:%S")
#     return "-"


# def safe_decimal(value):
#     try:
#         return Decimal(value or 0)
#     except:
#         return Decimal('0')


# def normalize_type(t):
#     if not t:
#         return ""
#     return t.upper().replace(" ", "_").replace("/", "_").replace("-", "_")


# def get_loan_type(obj):
#     if hasattr(obj, "loan") and obj.loan:
#         t = obj.loan.type_of_loan
#     else:
#         t = getattr(obj, "type_of_loan", "-")

#     return normalize_type(t)


# # --------------------------------------------------
# # CASH BOOK LOGIC
# # --------------------------------------------------

# def cash_book_swap_logic():
#     """
#     Correct classification:
#     - LoanRepayment = ALWAYS RECEIPT
#     - Loan = ALWAYS PAYMENT
#     - Swap only the 3 deposit types
#     """

#     repayments = list(
#         LoanRepayment.objects.select_related('loan')
#         .order_by('-created_at', '-id')
#     )

#     loans = list(
#         Loan.objects.all()
#         .order_by('-created_at', '-id')
#     )

#     payments = []
#     receipts = []

#     for r in repayments:
#         loan_type = r.loan.type_of_loan if r.loan else ""
#         if loan_type in SWAP_LOAN_TYPES:
#             payments.append(r)
#         else:
#             receipts.append(r)

#     for l in loans:
#         loan_type = l.type_of_loan
#         if loan_type in SWAP_LOAN_TYPES:
#             receipts.append(l)
#         else:
#             payments.append(l)

#     return payments, receipts


# # --------------------------------------------------
# # MAIN VIEW
# # --------------------------------------------------

# def reports_list_view(request):
#     report_type = normalize_type(request.GET.get('type', ''))
#     view_mode = request.GET.get('view', 'all')

#     LOAN_TYPES = ['MTL LOAN', 'FDL LOAN', 'KVP/NSC LOAN']
#     DEPOSIT_TYPES = ['FIXED DEPOSITS', 'THRIFT FUNDS', 'WELFARE COLLECTIONS']
#     OTHER_TYPES = ['ADMISSION FEES', 'OTHER RECEIPTS', 'CASH WITHDRAWALS']

#     ALL_TYPES = LOAN_TYPES + DEPOSIT_TYPES + OTHER_TYPES
#     type_map = {normalize_type(t): t for t in ALL_TYPES}

#     if report_type not in type_map:
#         return render(request, 'reports_list.html', {
#             'error': f"Unknown report type: {report_type}"
#         })

#     selected_type = type_map[report_type]
#     rows = []

#     payments, receipts = cash_book_swap_logic()

#     # --------------------------------------------------
#     # PAYMENTS VIEW
#     # --------------------------------------------------
#     if view_mode == 'payments':

#         filtered = [p for p in payments if get_loan_type(p) == report_type]

#         for p in filtered:
#             adj = safe_decimal(getattr(p, "adj", 0))

#             if hasattr(p, "loan") and p.loan:
#                 ln = p.loan
#                 rows.append({
#                     'loan_id': ln.id,
#                     'gen_no': ln.gen_no,
#                     'name': ln.name,
#                     'ref': ln.code,
#                     'cash': safe_decimal(getattr(p, "cash", 0)),
#                     'opening_balance': safe_decimal(getattr(p, "opening_balance", 0)),
#                     'bank1': safe_decimal(getattr(p, "bank1", 0)),
#                     'bank2': safe_decimal(getattr(p, "bank2", 0)),
#                     'adjustment': adj,
#                     'created_at': fmt(getattr(p, "created_at", None)),
#                 })
#             else:
#                 rows.append({
#                     'loan_id': p.id,
#                     'gen_no': getattr(p, "gen_no", "-"),
#                     'name': getattr(p, "name", "-"),
#                     'ref': getattr(p, "code", "-"),
#                     'cash': safe_decimal(getattr(p, "cash", 0)),
#                     'opening_balance': safe_decimal(getattr(p, "opening_balance", 0)),
#                     'bank1': safe_decimal(getattr(p, "bank1", 0)),
#                     'bank2': safe_decimal(getattr(p, "bank2", 0)),
#                     'adjustment': adj,
#                     'created_at': fmt(getattr(p, "created_at", None)),
#                 })

#     # --------------------------------------------------
#     # RECEIPTS VIEW
#     # --------------------------------------------------
#     elif view_mode == 'receipts':

#         filtered = [r for r in receipts if get_loan_type(r) == report_type]

#         for r in filtered:
#             adj = safe_decimal(getattr(r, "adj", 0))

#             if hasattr(r, "loan") and r.loan:
#                 ln = r.loan
#                 rows.append({
#                     'loan_id': ln.id,
#                     'gen_no': ln.gen_no,
#                     'name': ln.name,
#                     'ref': ln.code,
#                     'cash': safe_decimal(getattr(r, "cash", 0)),
#                     'opening_balance': safe_decimal(getattr(r, "opening_balance", 0)),
#                     'bank1': safe_decimal(getattr(r, "bank1", 0)),
#                     'bank2': safe_decimal(getattr(r, "bank2", 0)),
#                     'adjustment': adj,
#                     'created_at': fmt(getattr(r, "created_at", None)),
#                 })
#             else:
#                 rows.append({
#                     'loan_id': r.id,
#                     'gen_no': getattr(r, "gen_no", "-"),
#                     'name': getattr(r, "name", "-"),
#                     'ref': getattr(r, "code", "-"),
#                     'cash': safe_decimal(getattr(r, "cash", 0)),
#                     'opening_balance': safe_decimal(getattr(r, "opening_balance", 0)),
#                     'bank1': safe_decimal(getattr(r, "bank1", 0)),
#                     'bank2': safe_decimal(getattr(r, "bank2", 0)),
#                     'adjustment': adj,
#                     'created_at': fmt(getattr(r, "created_at", None)),
#                 })

#     # --------------------------------------------------
#     # DEFAULT VIEW (ALL GEN NO)
#     # --------------------------------------------------
#     else:
#         loans_qs = Loan.objects.filter(
#             type_of_loan=selected_type
#         ).order_by('gen_no', 'id')

#         for loan in loans_qs:

#             if selected_type in OTHER_TYPES:
#                 rows.append({
#                     'loan_id': loan.id,
#                     'gen_no': loan.gen_no,
#                     'name': loan.name,
#                     'ref': loan.code,
#                     'balance': safe_decimal(getattr(loan, "amount", 0)),
#                     'interest': None,
#                     'created_at': fmt(getattr(loan, "created_at", None)),
#                 })
#             else:
#                 rows.append({
#                     'loan_id': loan.id,
#                     'gen_no': loan.gen_no,
#                     'name': loan.name,
#                     'ref': loan.code,
#                     'balance': safe_decimal(getattr(loan, "balance", 0)),
#                     'interest': safe_decimal(getattr(loan, "interest", 0)),
#                     'created_at': fmt(getattr(loan, "created_at", None)),
#                 })

#     return render(request, 'reports_list.html', {
#         'report_type': selected_type,
#         'rows': rows,
#         'is_loan_or_deposit': selected_type not in OTHER_TYPES,
#         'view_mode': view_mode,
#     })

from django.http import HttpResponse
import csv
from decimal import Decimal
from .models import Loan, LoanRepayment

def safe_decimal(value):
    try:
        return Decimal(value or 0)
    except:
        return Decimal('0')

def download_report_view(request, report_type, view_mode):
    search_term = request.GET.get('search', '').lower()
    rows = []

    if view_mode == 'all':
        loans = Loan.objects.all()
        for loan in loans:
            ref_value = getattr(loan, 'type_of_loan', '')
            row = {
                'gen_no': getattr(loan, 'gen_no', ''),
                'name': getattr(loan, 'name', ''),
                'ref': ref_value,
                'balance': safe_decimal(getattr(loan, 'balance', 0)),
                'interest': safe_decimal(getattr(loan, 'interest', 0)),
            }
            if search_term in row['name'].lower() or search_term in str(row['ref']).lower():
                rows.append(row)

    elif view_mode == 'receipts':
        repayments = LoanRepayment.objects.filter(total_payment__gt=0)
        for r in repayments:
            row = {
                'gen_no': getattr(r.loan, 'gen_no', ''),
                'name': getattr(r.loan, 'name', ''),
                'ref': getattr(r.loan, 'type_of_loan', ''),
                'cash': safe_decimal(r.cash),
                'bank1': safe_decimal(r.bank1),
                'bank2': safe_decimal(r.bank2),
                'adjustment': safe_decimal(r.adj),
            }
            if search_term in row['name'].lower() or search_term in str(row['ref']).lower():
                rows.append(row)

    else:  # payments
        repayments = LoanRepayment.objects.filter(paid_to_principal__gt=0)
        for r in repayments:
            row = {
                'gen_no': getattr(r.loan, 'gen_no', ''),
                'name': getattr(r.loan, 'name', ''),
                'ref': getattr(r.loan, 'type_of_loan', ''),
                'cash': safe_decimal(r.cash),
                'bank1': safe_decimal(r.bank1),
                'bank2': safe_decimal(r.bank2),
                'adjustment': safe_decimal(r.adj),
            }
            if search_term in row['name'].lower() or search_term in str(row['ref']).lower():
                rows.append(row)

    # Generate CSV
    response = HttpResponse(content_type='text/csv')
    filename = f"{report_type}_{view_mode}.csv"
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    writer = csv.writer(response)

    if view_mode == 'all':
        writer.writerow(['Gen No', 'Name', 'Ref', 'Balance', 'Interest'])
        for row in rows:
            writer.writerow([row['gen_no'], row['name'], row['ref'], row['balance'], row['interest']])
    else:
        writer.writerow(['Gen No', 'Name', 'Ref', 'Cash', 'Bank1', 'Bank2', 'Adjustment'])
        for row in rows:
            writer.writerow([row['gen_no'], row['name'], row['ref'], row['cash'], row['bank1'], row['bank2'], row['adjustment']])

    return response

import json
from datetime import datetime
from django.http import HttpResponse
from openpyxl import Workbook

def download_receipts_dynamic(request):
    if request.method != 'POST':
        return HttpResponse(status=400)
    data = json.loads(request.body or '{}')
    rows = data.get('rows', [])

    wb = Workbook()
    ws = wb.active
    ws.title = "Receipts"
    ws.append(["Date", "Loan Id", "Loan Type", "Cash", "Bank 1", "Bank 2", "Adjustment"])

    for row in rows:
        ws.append(row)

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename=receipts_{datetime.now().strftime("%Y%m%d_%H%M%S")}.xlsx'
    wb.save(response)
    return response


def download_payments_dynamic(request):
    if request.method != 'POST':
        return HttpResponse(status=400)
    data = json.loads(request.body or '{}')
    rows = data.get('rows', [])

    wb = Workbook()
    ws = wb.active
    ws.title = "Payments"
    ws.append(["Date", "Loan Id", "Loan Type", "Cash", "Bank 1", "Bank 2", "Adjustment"])

    for row in rows:
        ws.append(row)

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename=payments_{datetime.now().strftime("%Y%m%d_%H%M%S")}.xlsx'
    wb.save(response)
    return response

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

@csrf_exempt
def user_search(request):
    q = request.GET.get('q', '').strip()

    users = User.objects.filter(code__icontains=q).values('code','name')[:10]

    return JsonResponse(list(users), safe=False)

from decimal import Decimal
from django.shortcuts import render
from django.utils import timezone
from openpyxl import load_workbook
from uuid import uuid4
from .models import User, Loan, CashEntry

# ---------------- UTILITY FUNCTIONS ----------------
def clean(v): 
    return str(v).strip() if v not in [None, "", " "] else ""

def num(v):
    try: 
        return Decimal(v) if v not in [None, "", " "] else Decimal("0.00")
    except: 
        return Decimal("0.00")

from django.http import HttpResponse
from openpyxl import Workbook


def download_sample_excel(request):
    """
    Generate a sample Excel file with sheets:
    Users, Loans, Deposits, Others
    aligned exactly with upload logic.
    """

    wb = Workbook()

    # ================= USERS =================
    ws_users = wb.active
    ws_users.title = "Users"
    ws_users.append(["Gen No", "Name", "Mobile", "Address"])

    # ================= LOANS =================
    ws_loans = wb.create_sheet("Loans")
    ws_loans.append([
        "Name",
        "Type of Loan",
        "Cash",
        "Bank1",
        "Bank2",
        "Adjustment",
        "Interest",
        "Balance",
        "Code"
    ])

    # ================= DEPOSITS =================
    ws_deposits = wb.create_sheet("Deposits")
    ws_deposits.append([
        "Name",
        "Type of Loan",
        "Cash",
        "Bank1",
        "Bank2",
        "Adjustment",
        "Interest",
        "Balance",
        "Code"
    ])

    # ================= OTHERS =================
    ws_others = wb.create_sheet("Others")
    ws_others.append([
        "Name",
        "Transaction Type",
        "Type of Loan",
        "Cash",
        "Bank1",
        "Bank2",
        "Code"
    ])
    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = "attachment; filename=LoanHub_Sample.xlsx"

    wb.save(response)
    return response

from django.http import HttpResponse
import pandas as pd
from .models import LoanRepayment, CashEntry   # change if different

def download_reports_payments(request):
    payments = LoanRepayment.objects.all().values()   # filter later if needed
    df = pd.DataFrame(payments)

    response = HttpResponse(content_type='application/vnd.ms-excel')
    response['Content-Disposition'] = 'attachment; filename="Payments_Report.xlsx"'
    df.to_excel(response, index=False)
    return response


def download_reports_receipts(request):
    receipts = CashEntry.objects.all().values()   # filter later if needed
    df = pd.DataFrame(receipts)

    response = HttpResponse(content_type='application/vnd.ms-excel')
    response['Content-Disposition'] = 'attachment; filename="Receipts_Report.xlsx"'
    df.to_excel(response, index=False)
    return response

from django.contrib.auth import logout
from django.shortcuts import redirect

def logout_view(request):
    logout(request)
    return redirect('login')  # redirect to your login page

from django.http import JsonResponse
from .models import User

def search_user(request):
    q = request.GET.get('q', '').strip()
    
    if q.upper() == 'LH' or q == '':
        users = User.objects.all()  # return all users
    else:
        users = User.objects.filter(name__icontains=q) | User.objects.filter(code__icontains=q)

    user_list = [{'code': u.code, 'name': u.name} for u in users]
    return JsonResponse(user_list, safe=False)


# views.py
from django.http import JsonResponse
from .models import User

from django.http import JsonResponse
from django.db.models import Q
from .models import User

def search_user_codes(request):
    query = request.GET.get("q") or request.GET.get("term") or ""

    if query.lower() == "lh" or query.strip() == "":
        # Show all users when input clicked or query is 'lh'
        users = User.objects.all().order_by("code")[:200]  # limit to 200 for safety
    else:
        # Filter by code OR name
        users = User.objects.filter(
            Q(code__icontains=query) | Q(name__icontains=query)
        ).order_by("code")[:200]  # limit for performance

    data = [{"code": u.code, "name": u.name} for u in users]
    return JsonResponse(data, safe=False)

from django.http import JsonResponse
from .models import User

def all_users(request):
    users = User.objects.values('code', 'name')
    return JsonResponse(list(users), safe=False)

from decimal import Decimal
from django.shortcuts import render
def cash_withdrawals(request):

    # ------------------ Base data ------------------
    transactions = list(
        LoanRepayment.objects.select_related('loan').order_by('-created_at', '-id')
    )

    payments = list(
        Loan.objects.all().order_by('-created_at', '-id')
    )

    # ------------------ CashEntry (SAME AS cash_book) ------------------
    cash_entries = CashEntry.objects.all().order_by('-datetime')

    class CashBookEntry:        
        def __init__(self, cash_entry):
            raw_amount = Decimal(cash_entry.amount)
            self.amount = abs(raw_amount)

            self.cash = self.amount if cash_entry.type_of_cash == "Cash" else Decimal('0')
            self.bank1 = self.amount if cash_entry.type_of_cash == "Bank1" else Decimal('0')
            self.bank2 = self.amount if cash_entry.type_of_cash == "Bank2" else Decimal('0')
            self.adj = self.amount if cash_entry.type_of_cash == "Adjustment" else Decimal('0')
            # ✅ ADD THIS
            self.opening_balance = self.amount if cash_entry.type_of_cash == "opening balance" else Decimal('0')
        
            self.type_of_loan = cash_entry.type_of_loan
            self.loan = type('LoanObj', (object,), {
                'id': cash_entry.code,
                'type_of_loan': cash_entry.type_of_loan
            })()

            self.created_at = cash_entry.datetime
            self.is_negative = raw_amount < 0

    for entry in cash_entries:
        cb_entry = CashBookEntry(entry)

        if cb_entry.is_negative:
            payments.append(cb_entry)
        elif entry.type_of_cash in SWAP_LOAN_TYPES:
            payments.append(cb_entry)
        else:
            transactions.append(cb_entry)

    # ------------------ Swap Logic (SAME AS cash_book) ------------------
    new_transactions, new_payments = [], []

    for t in transactions:
        loan_type = getattr(t.loan, 'type_of_loan', None)
        if loan_type in SWAP_LOAN_TYPES:
            new_payments.append(t)
        else:
            new_transactions.append(t)

    for p in payments:
        if hasattr(p, 'loan'):
            loan_type = getattr(p.loan, 'type_of_loan', None)
        else:
            loan_type = getattr(p, 'type_of_loan', None)

        if loan_type in SWAP_LOAN_TYPES:
            new_transactions.append(p)
        else:
            new_payments.append(p)

    transactions = new_transactions
    payments = new_payments

    # ------------------ OtherCashTransaction ------------------
    other_receipts = list(
        OtherCashTransaction.objects.filter(transaction_type='RECEIPT')
    )

    other_payments = list(
        OtherCashTransaction.objects.filter(transaction_type='PAYMENT')
    )

    transactions.extend(other_receipts)
    payments.extend(other_payments)

    # ------------------ Helpers ------------------
    def safe_decimal(value):
        try:
            return Decimal(value or 0)
        except:
            return Decimal(0)

    def get_adj(obj):
        return safe_decimal(obj.adj) if hasattr(obj, 'adj') else Decimal('0')

    # ------------------ Totals ------------------
    receipts_totals = {
        'cash': sum(safe_decimal(getattr(t, 'cash', 0)) for t in transactions),
        'bank1': sum(safe_decimal(getattr(t, 'bank1', 0)) for t in transactions),
        'bank2': sum(safe_decimal(getattr(t, 'bank2', 0)) for t in transactions),
        'adj': sum(get_adj(t) for t in transactions),
        # ✅ ADD THIS
        'opening_balance': sum(safe_decimal(getattr(t, 'opening_balance', 0)) for t in transactions),
    }

    payments_totals = {
        'cash': sum(safe_decimal(getattr(p, 'cash', 0)) for p in payments),
        'bank1': sum(safe_decimal(getattr(p, 'bank1', 0)) for p in payments),
        'bank2': sum(safe_decimal(getattr(p, 'bank2', 0)) for p in payments),
        'adj': sum(get_adj(p) for p in payments),
        # ✅ ADD THIS
        'opening_balance': sum(safe_decimal(getattr(p, 'opening_balance', 0)) for p in payments),
    }

    # ------------------ Withdrawals ------------------
    withdrawals = {
        'cash': receipts_totals['cash'] - payments_totals['cash'],
        'bank1': receipts_totals['bank1'] - payments_totals['bank1'],
        'bank2': receipts_totals['bank2'] - payments_totals['bank2'],
        'adj': receipts_totals['adj'] - payments_totals['adj'],
        # ✅ ADD THIS
        'opening_balance': receipts_totals['opening_balance'] - payments_totals['opening_balance'],
    }

    cash_entries = CashEntry.objects.all().order_by('-datetime')

    return render(request, 'cash_withdrawals.html', {
        'withdrawals': withdrawals,
        'cash_entries': cash_entries
    })
from decimal import Decimal
from django.shortcuts import redirect
from django.utils import timezone
from django.contrib import messages
from django.db.models import Max
import re
from datetime import datetime
from .models import CashEntry


def cash_transfer(request):
    if request.method == "POST":

        from_acc = request.POST.get("from_account")
        to_acc = request.POST.get("to_account")
        amount = Decimal(request.POST.get("amount"))

        # ✅ get selected date
        transfer_date = request.POST.get("transfer_date")

        if transfer_date:
            transfer_datetime = datetime.strptime(transfer_date, "%Y-%m-%d")
        else:
            transfer_datetime = timezone.now()

        if from_acc == to_acc:
            messages.error(request, "From and To cannot be same")
            return redirect("cash_withdrawals")

        # 🔹 FIND LAST TR CODE
        last_tr = CashEntry.objects.filter(
            code__startswith="TR"
        ).aggregate(max_code=Max("code"))["max_code"]

        if last_tr:
            last_num = int(re.findall(r'TR(\d{4})', last_tr)[0])
            next_num = last_num + 1
        else:
            next_num = 1

        serial = str(next_num).zfill(4)
        base_code = f"TR{serial}"

        # ---- FROM ACCOUNT (NEGATIVE) ----
        CashEntry.objects.create(
            code=f"{base_code}-DR",
            type_of_cash=from_acc,
            amount=-amount,
            remarks="Transfer",
            datetime=transfer_datetime,   # ✅ saved selected date
            type_of_loan="Transfer"
        )

        # ---- TO ACCOUNT (POSITIVE) ----
        CashEntry.objects.create(
            code=f"{base_code}-CR",
            type_of_cash=to_acc,
            amount=amount,
            remarks="Transfer",
            datetime=transfer_datetime,   # ✅ saved selected date
            type_of_loan="Transfer"
        )

        messages.success(request, f"Transfer completed ({base_code})")

    return redirect("cash_withdrawals")
# from django.http import JsonResponse
# from decimal import Decimal
# from .models import OtherCashTransaction

# def others(request):
#     if request.method == "POST":
#         try:
#             gen_no = request.POST.get('gen_no')
#             transaction_type = request.POST.get('transaction_type')
#             type_of_loan = request.POST.get('type_of_loan')

#             if not gen_no or not transaction_type or not type_of_loan:
#                 return JsonResponse({
#                     'status': 'error',
#                     'message': 'Missing required fields'
#                 })

#             cash  = Decimal(request.POST.get('cash', '0') or '0')
#             bank1 = Decimal(request.POST.get('bank1', '0') or '0')
#             bank2 = Decimal(request.POST.get('bank2', '0') or '0')

#             amount = cash + bank1 + bank2  # ✅ calculated once

#             OtherCashTransaction.objects.create(
#                 gen_no=gen_no,
#                 transaction_type=transaction_type,
#                 type_of_loan=type_of_loan,
#                 cash=cash,
#                 bank1=bank1,
#                 bank2=bank2,
#                 amount=amount,  # ✅ saved in DB
#             )

#             return JsonResponse({
#                 'status': 'success',
#                 'message': 'Transaction saved successfully'
#             })

#         except Exception as e:
#             print("OTHER CASH ERROR:", e)
#             return JsonResponse({
#                 'status': 'error',
#                 'message': str(e)
#             })

#     return JsonResponse({
#         'status': 'error',
#         'message': 'Invalid request'
#     })



from decimal import Decimal
from datetime import datetime, time
from django.http import JsonResponse
from django.shortcuts import render
from .models import User, OtherCashTransaction


def others(request):
    gen_no = None
    user_name = None

    # ---------- GET USER (NON-AJAX FORM SUBMIT) ----------
    if request.method == 'POST' and 'gen_no' in request.POST and not request.headers.get('x-requested-with'):
        gen_no = request.POST.get('gen_no')
        user = User.objects.filter(code=gen_no).first()
        user_name = user.name if user else None

    # ---------- ADD RECEIPT / PAYMENT (AJAX) ----------
    if request.method == 'POST' and request.headers.get('x-requested-with') == 'XMLHttpRequest':

        def d(val):
            try:
                return Decimal(val or 0)
            except:
                return Decimal('0')

        data = request.POST
        gen_no = data.get('gen_no')

        # 🔍 FETCH USER BY GEN NO
        user = User.objects.filter(code=gen_no).first()
        user_name = user.name if user else None

        # ✅ Parse user-selected date
        date_str = data.get('date')
        if not date_str:
            return JsonResponse({'status': 'error', 'message': 'Please select a date'})

        try:
            created_at = datetime.combine(
                datetime.strptime(date_str, "%Y-%m-%d").date(),
                time.min
            )
        except ValueError:
            return JsonResponse({'status': 'error', 'message': 'Invalid date format'})

        # ---------- CREATE TRANSACTION ----------
        txn = OtherCashTransaction.objects.create(
            transaction_type=data.get('transaction_type'),  # RECEIPT / PAYMENT
            gen_no=gen_no,
            name=user_name,              # ✅ AUTO-FILLED NAME
            type_of_loan=data.get('type_of_loan'),
            cash=d(data.get('cash')),
            bank1=d(data.get('bank1')),
            bank2=d(data.get('bank2')),
            created_at=created_at
        )

        return JsonResponse({
            'status': 'success',
            'name': user_name,
            'amount': str(txn.amount)
        })

    # ---------- PAGE RENDER ----------
    return render(request, 'others.html', {
        'gen_no': gen_no,
        'user_name': user_name,
    })



from decimal import Decimal
from django.shortcuts import render
from django.http import JsonResponse
from .models import OtherCashTransaction, User


from decimal import Decimal
from datetime import datetime
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from .models import User, OtherCashTransaction

from decimal import Decimal
from datetime import datetime, time
from django.http import JsonResponse
from django.shortcuts import render
from .models import User, OtherCashTransaction
def others(request):

    gen_no = None
    user_name = None

    # =====================================================
    # ✅ NEW: SUPPORT DASHBOARD GO TO (?gen_no=)
    # =====================================================
    if request.method == 'GET':
        gen_no = request.GET.get('gen_no', '').strip()
        if gen_no:
            user = User.objects.filter(code=gen_no).first()
            user_name = user.name if user else None

    # ---------- GET USER (EXISTING - UNCHANGED) ----------
    if request.method == 'POST' and 'gen_no' in request.POST and not request.headers.get('x-requested-with'):
        gen_no = request.POST.get('gen_no')
        user = User.objects.filter(code=gen_no).first()
        user_name = user.name if user else None

    # ---------- ADD RECEIPT / PAYMENT (AJAX - UNCHANGED) ----------
    if request.method == 'POST' and request.headers.get('x-requested-with') == 'XMLHttpRequest':

        def d(val):
            try:
                return Decimal(val or 0)
            except:
                return Decimal('0')

        data = request.POST

        date_str = data.get('date')
        if not date_str:
            return JsonResponse({'status': 'error', 'message': 'Please select a date'})

        try:
            created_at = datetime.combine(
                datetime.strptime(date_str, "%Y-%m-%d").date(),
                time.min
            )
        except ValueError:
            return JsonResponse({'status': 'error', 'message': 'Invalid date format'})

        gen_no = data.get('gen_no').strip()
        user = User.objects.filter(code=gen_no).first()
        name = user.name if user else ""

        txn = OtherCashTransaction.objects.create(
            transaction_type=data.get('transaction_type'),
            gen_no=data.get('gen_no'),
            name=name,
            type_of_loan=data.get('type_of_loan'),
            cash=d(data.get('cash')),
            bank1=d(data.get('bank1')),
            bank2=d(data.get('bank2')),
            created_at=created_at
        )

        return JsonResponse({
            'status': 'success',
            'amount': str(txn.amount)
        })

    # ---------- PAGE RENDER ----------
    return render(request, 'others.html', {
        'gen_no': gen_no,
        'user_name': user_name,
    })

# from django.http import JsonResponse
# from .models import OtherCashTransaction
# from decimal import Decimal

# def save_other_cash_transaction(request):
#     if request.method == "POST":
#         gen_no = request.POST.get("gen_no")
#         transaction_type = request.POST.get("transaction_type")
#         type_of_loan = request.POST.get("type_of_loan")
#         cash = request.POST.get("cash") or '0'
#         bank1 = request.POST.get("bank1") or '0'
#         bank2 = request.POST.get("bank2") or '0'

#         try:
#             cash = Decimal(cash)
#             bank1 = Decimal(bank1)
#             bank2 = Decimal(bank2)
#         except:
#             return JsonResponse({"status":"error", "message":"Invalid input"})

#         OtherCashTransaction.objects.create(
#             gen_no=gen_no,
#             transaction_type=transaction_type,
#             type_of_loan=type_of_loan,
#             cash=cash,
#             bank1=bank1,
#             bank2=bank2
#             # amount will be calculated automatically in save()
#         )
#         return JsonResponse({"status":"success"})

#     return JsonResponse({"status":"error", "message":"Invalid request"})




from django.http import JsonResponse
from .models import OtherCashTransaction
from decimal import Decimal

from decimal import Decimal
from django.http import JsonResponse
from .models import User, OtherCashTransaction

def save_other_cash_transaction(request):
    if request.method == "POST":
        gen_no = request.POST.get("gen_no", "").strip()
        transaction_type = request.POST.get("transaction_type")
        type_of_loan = request.POST.get("type_of_loan")
        cash = request.POST.get("cash") or '0'
        bank1 = request.POST.get("bank1") or '0'
        bank2 = request.POST.get("bank2") or '0'

        try:
            cash = Decimal(cash)
            bank1 = Decimal(bank1)
            bank2 = Decimal(bank2)
        except:
            return JsonResponse({"status":"error", "message":"Invalid input"})

        # 🔹 Fetch user name
        try:
            user = User.objects.get(code=gen_no)
            name = user.name
        except User.DoesNotExist:
            name = ""
            print(f"User with code={gen_no} not found!")  # debug

        print(f"Saving transaction: gen_no={gen_no}, name={name}, type={transaction_type}")

        # 🔹 Save transaction
        OtherCashTransaction.objects.create(
            gen_no=gen_no,
            name=name,
            transaction_type=transaction_type,
            type_of_loan=type_of_loan,
            cash=cash,
            bank1=bank1,
            bank2=bank2
        )

        return JsonResponse({"status":"success", "name": name})

    return JsonResponse({"status":"error", "message":"Invalid request"})


def other_reports_table(request):
    view_mode = request.GET.get("view")  # payments / receipts

    qs = OtherCashTransaction.objects.all().order_by("-created_at")

    # ✅ filter based on card click
    if view_mode == "payments":
        qs = qs.filter(transaction_type="PAYMENT")
        report_type = "Payments"
    elif view_mode == "receipts":
        qs = qs.filter(transaction_type="RECEIPT")
        report_type = "Receipts"
    else:
        report_type = "Other Transactions"

    # ✅ map users (gen_no -> name)
    user_map = {
        u.code: u.name
        for u in User.objects.exclude(code__isnull=True)
    }

    rows = []
    for t in qs:
        rows.append({
            "gen_no": t.gen_no,
            "name": user_map.get(t.gen_no, "Unknown"),
            "ref": t.code or "",
            "cash": t.cash or 0,
            "bank1": t.bank1 or 0,
            "bank2": t.bank2 or 0,
            "adjustment": 0,  # future ready
            "created_at": t.created_at.strftime("%d-%m-%Y") if t.created_at else "",
        })

    return render(request, "other_payments_receipts.html", {
        "rows": rows,
        "report_type": report_type,
    })

from django.http import JsonResponse
from .models import OtherCashTransaction

# Fetch existing receipts with code/ref
def fetch_receipts(request):
    gen_no = request.GET.get('gen_no')
    if not gen_no:
        return JsonResponse({'status': 'error', 'message': 'Gen No required'})

    receipts = OtherCashTransaction.objects.filter(
        gen_no=gen_no,
        transaction_type='RECEIPT'
    ).order_by('-created_at', '-id')

    data = [{
        'id': r.id,  # unique ID
        'code': r.code if r.code else f'RC/{r.id}',
        'type_of_loan': r.type_of_loan,
        'cash': str(r.cash),
        'bank1': str(r.bank1),
        'bank2': str(r.bank2),
        'amount': str(r.amount),
        'created_at': r.created_at.strftime('%d-%m-%Y')  # ✅ DD-MM-YYYY
    } for r in receipts]

    return JsonResponse({
        'status': 'success',
        'receipts': data
    })

from django.http import JsonResponse
from .models import OtherCashTransaction

def fetch_payments(request):
    gen_no = request.GET.get('gen_no')
    if not gen_no:
        return JsonResponse({'status': 'error', 'message': 'Gen No required'})

    payments = OtherCashTransaction.objects.filter(
        gen_no=gen_no,
        transaction_type='PAYMENT'
    ).order_by('-created_at', '-id')

    data = [{
        'id': p.id,
        'code': p.code if p.code else f'PM/{p.id}',
        'type_of_loan': p.type_of_loan,
        'cash': str(p.cash),
        'bank1': str(p.bank1),
        'bank2': str(p.bank2),
        'amount': str(p.amount),
        'created_at': p.created_at.strftime('%d-%m-%Y')  # ✅ DD-MM-YYYY
    } for p in payments]

    return JsonResponse({
        'status': 'success',
        'payments': data
    })

# from decimal import Decimal
# from django.shortcuts import render
# from openpyxl import load_workbook
# from .models import User, Loan

# # ---------------- UTILITY FUNCTIONS ----------------
# def clean(v):
#     return str(v).strip() if v not in [None, "", " "] else ""

# def num(v):
#     try:
#         return Decimal(v) if v not in [None, "", " "] else Decimal("0.00")
#     except:
#         return Decimal("0.00")

# def normalize_gen_no(v):
#     """
#     Accepts: 1, 1.0, CN0001
#     Returns clean string or ""
#     """
#     if v in [None, "", " "]:
#         return ""

#     val = str(v).strip()
#     if val.endswith(".0"):
#         val = val[:-2]
#     return val

# # ---------------- UPLOAD EXCEL (USERS + LOANS) ----------------
# def upload_excel(request):
#     inserted = {"Users": 0, "Loans": 0}
#     updated = {"Users": 0, "Loans": 0}
#     errors = []

#     if request.method == "POST":
#         file = request.FILES.get("excel_file")
#         if not file:
#             return render(request, "upload_excel.html", {"error": "No file selected"})

#         wb = load_workbook(file, data_only=True)

#         # ================= USERS =================
#         if "Users" in wb.sheetnames:
#             ws = wb["Users"]
#             headers = [str(c.value).strip().lower().replace(" ", "_") for c in ws[1]]

#             for r, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
#                 data = dict(zip(headers, row))

#                 name = clean(data.get("name"))
#                 gen_no = normalize_gen_no(data.get("gen_no"))
#                 mobile = clean(data.get("mobile"))
#                 address = clean(data.get("address"))

#                 if not name:
#                     errors.append(f"Users row {r}: Name is required")
#                     continue

#                 try:
#                     # ---------- GEN NO PRESENT ----------
#                     if gen_no:
#                         user = User.objects.filter(code=gen_no).first()

#                         if user:
#                             # Update ONLY mutable fields
#                             user.name = name
#                             user.Mobile = mobile
#                             user.Address = address
#                             user.save(update_fields=["name", "Mobile", "Address"])
#                             updated["Users"] += 1
#                         else:
#                             # Create new user with fixed code
#                             User.objects.create(
#                                 code=gen_no,
#                                 name=name,
#                                 Mobile=mobile,
#                                 Address=address
#                             )
#                             inserted["Users"] += 1

#                     # ---------- GEN NO MISSING ----------
#                     else:
#                         # Lookup by name (case-insensitive), get first match
#                         user = User.objects.filter(name__iexact=name).order_by("id").first()

#                         if user:
#                             user.Mobile = mobile
#                             user.Address = address
#                             user.save(update_fields=["Mobile", "Address"])
#                             updated["Users"] += 1
#                         else:
#                             # Create new → signal generates gen_no
#                             User.objects.create(
#                                 name=name,
#                                 Mobile=mobile,
#                                 Address=address
#                             )
#                             inserted["Users"] += 1

#                 except Exception as e:
#                     errors.append(f"Users row {r}: {e}")

#         # ================= LOANS (MTL/FDL/KVP) =================
#         if "Loans" in wb.sheetnames:
#             ws = wb["Loans"]
#             headers = [str(c.value).strip().lower().replace(" ", "_") for c in ws[1]]

#             for r, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
#                 # Skip header/junk rows
#                 if not row or not row[0] or str(row[0]).strip().upper() in ["LOANS", "NAME"]:
#                     continue

#                 data = dict(zip(headers, row))
#                 name = clean(data.get("name"))
#                 type_of_loan = clean(data.get("type_of_loan")).upper()
#                 code = clean(data.get("code"))

#                 if not name or not type_of_loan:
#                     errors.append(f"Loans row {r}: Name or type_of_loan missing")
#                     continue

#                 if type_of_loan not in ["MTL LOAN", "FDL LOAN", "KVP/NSC LOAN"]:
#                     errors.append(f"Loans row {r}: Invalid loan type '{type_of_loan}'")
#                     continue

#                 cash = num(data.get("cash"))
#                 bank1 = num(data.get("bank1"))
#                 bank2 = num(data.get("bank2"))
#                 adj = num(data.get("adjustment"))
#                 interest = num(data.get("interest"))
#                 balance = num(data.get("balance"))
#                 amount = cash + bank1 + bank2 + adj

#                 # ---------------- USER LOOKUP OR CREATE ----------------
#                 user = User.objects.filter(name__iexact=name).order_by("id").first()
#                 if not user:
#                     # Create new user → signal generates gen_no
#                     user = User.objects.create(name=name, Mobile="", Address="")

#                 # ---------------- PAYLOAD ----------------
#                 payload = {
#                     "gen_no": user.code,
#                     "name": name,
#                     "type_of_loan": type_of_loan,
#                     "amount": amount,
#                     "interest": interest,
#                     "balance": balance,
#                     "cash": str(cash),
#                     "bank1": str(bank1),
#                     "bank2": str(bank2),
#                     "adj": str(adj),
#                     "source": "-",
#                     "loan_status": "Active",
#                 }

#                 try:
#                     if code:
#                         # Update or create by literal code
#                         loan, created = Loan.objects.update_or_create(code=code, defaults=payload)
#                     else:
#                         # Create new loan → code auto-generated
#                         loan = Loan.objects.create(**payload)
#                         created = True

#                     inserted["Loans"] += int(created)
#                     updated["Loans"] += int(not created)

#                 except Exception as e:
#                     errors.append(f"Loans row {r}: {e}")

#         DEPOSIT_TYPES_ALLOWED = {
#             "FIXED DEPOSITS",
#             "THRIFT FUNDS",
#             "WELFARE COLLECTIONS",
#         }

#         if "Deposits" in wb.sheetnames:
#             ws = wb["Deposits"]
#             headers = [str(c.value).strip().lower().replace(" ", "_") for c in ws[1]]

#             for r, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):

#                 if not row or not row[0]:
#                     continue

#                 data = dict(zip(headers, row))

#                 name = clean(data.get("name"))
#                 type_of_loan = clean(data.get("type_of_loan")).upper()
#                 code = normalize_gen_no(data.get("code"))

#                 if not name or not type_of_loan:
#                     continue

#                 if type_of_loan not in DEPOSIT_TYPES_ALLOWED:
#                     continue

#                 cash = num(data.get("cash"))
#                 bank1 = num(data.get("bank1"))
#                 bank2 = num(data.get("bank2"))
#                 adj = num(data.get("adjustment"))
#                 interest = num(data.get("interest"))
#                 balance = num(data.get("balance"))

#                 amount = cash + bank1 + bank2 + adj

#                 # ---------- USER ----------
#                 user = User.objects.filter(name__iexact=name).order_by("id").first()
#                 if not user:
#                     user = User.objects.create(name=name, Mobile="", Address="")

#                 payload = {
#                     "gen_no": user.code,
#                     "name": name,
#                     "type_of_loan": type_of_loan,
#                     "amount": amount,
#                     "interest": interest,
#                     "balance": balance,
#                     "cash": str(cash),
#                     "bank1": str(bank1),
#                     "bank2": str(bank2),
#                     "adj": str(adj),
#                     "source": "RECEIPT",   # ✅ CRITICAL FIX
#                     "loan_status": "Active",
#                 }

#                 try:
#                     if code:
#                         Loan.objects.update_or_create(code=code, defaults=payload)
#                         updated["Deposits"] += 1
#                     else:
#                         Loan.objects.create(**payload)
#                         inserted["Deposits"] += 1

#                 except Exception as e:
#                     errors.append(f"Deposits row {r}: {e}")

#         if "Others" in wb.sheetnames:
#             ws = wb["Others"]

#             headers = [
#                 str(c.value).strip().lower().replace(" ", "_")
#                 if c.value else ""
#                 for c in ws[1]
#             ]

#             for r, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):

#                 # -------- SKIP EMPTY / JUNK ROWS --------
#                 if not row or not row[0]:
#                     continue

#                 first_cell = str(row[0]).strip().upper()
#                 if first_cell in ["OTHERS", "NAME"]:
#                     continue

#                 data = dict(zip(headers, row))

#                 name = clean(data.get("name"))
#                 transaction_type = clean(data.get("transaction_type")).upper()
#                 type_of_loan = clean(data.get("type_of_loan"))
#                 code = clean(data.get("code"))

#                 if not name:
#                     errors.append(f"Others row {r}: Name is required")
#                     continue

#                 if transaction_type not in ["RECEIPT", "PAYMENT"]:
#                     errors.append(
#                         f"Others row {r}: Invalid transaction type '{transaction_type}'"
#                     )
#                     continue

#                 # -------- USER LOOKUP OR CREATE --------
#                 user = User.objects.filter(name__iexact=name).order_by("id").first()
#                 if not user:
#                     user = User.objects.create(
#                         name=name,
#                         Mobile="",
#                         Address=""
#                     )

#                 cash = num(data.get("cash"))
#                 bank1 = num(data.get("bank1"))
#                 bank2 = num(data.get("bank2"))

#                 payload = {
#                     "gen_no": user.code,
#                     "transaction_type": transaction_type,
#                     "type_of_loan": type_of_loan,
#                     "cash": cash,
#                     "bank1": bank1,
#                     "bank2": bank2,
#                 }

#                 try:
#                     # -------- CASE 1: CODE PROVIDED --------
#                     if code:
#                         obj, created = OtherCashTransaction.objects.update_or_create(
#                             code=code,
#                             defaults=payload
#                         )

#                     # -------- CASE 2: CODE EMPTY --------
#                     else:
#                         # Always create new → RC / PM generated by signal
#                         obj = OtherCashTransaction.objects.create(**payload)
#                         created = True

#                     inserted["Others"] += int(created)
#                     updated["Others"] += int(not created)

#                 except Exception as e:
#                     errors.append(f"Others row {r}: {e}")


#         return render(request, "upload_excel.html", {
#             "inserted": inserted,
#             "updated": updated,
#             "errors": errors
#         })

#     return render(request, "upload_excel.html")

from django.http import JsonResponse
from .models import User

def get_user_info(request):
    gen_no = request.GET.get('gen_no')
    name = request.GET.get('name')

    if gen_no:
        try:
            user = User.objects.get(code=gen_no)
            return JsonResponse({'name': user.name})
        except User.DoesNotExist:
            return JsonResponse({'name': ''})

    if name:
        try:
            user = User.objects.get(name=name)
            return JsonResponse({'gen_no': user.code})
        except User.DoesNotExist:
            return JsonResponse({'gen_no': ''})

    return JsonResponse({})


from django.http import JsonResponse
from .models import User

def get_user_info_autocomplete(request):
    query_gen = request.GET.get('gen_no', '')
    query_name = request.GET.get('name', '')
    users = User.objects.all()

    if query_gen:
        users = users.filter(code__icontains=query_gen)
    if query_name:
        users = users.filter(name__icontains=query_name)

    results = [{'code': u.code, 'name': u.name} for u in users]
    return JsonResponse(results, safe=False)


from django.http import JsonResponse
from .models import User

def get_user_info_autocomplete(request):
    query_gen = request.GET.get('gen_no', '')
    query_name = request.GET.get('name', '')
    users = User.objects.all()
    if query_gen:
        users = users.filter(code__icontains=query_gen)
    if query_name:
        users = users.filter(name__icontains=query_name)
    results = [{'code': u.code, 'name': u.name} for u in users]
    return JsonResponse(results, safe=False)

from django.shortcuts import render
from django.http import JsonResponse
from .models import User, Loan  # replace Loan with your actual Loan model

# Your existing view stays the same (loans_view or whatever)
def loans_vew(request):
    loans = Loan.objects.all()
    users = User.objects.all()
    return render(request, 'add_loan.html', {'loans': loans, 'users': users})

# NEW: API view for Gen No dropdown
def fetch_users_dropdown(request):
    """
    API endpoint to fetch users for dropdown/autocomplete.
    Supports optional query parameter 'q' for filtering by name.
    """
    query = request.GET.get('q', '')
    users = User.objects.filter(name__icontains=query)[:50]  # limit to 50 results
    data = [{"gen_no": user.code, "name": user.name} for user in users]
    return JsonResponse(data, safe=False)

from django.http import JsonResponse
from django.views.decorators.http import require_GET
from .models import User

@require_GET
def user_autocomplete(request):
    term = request.GET.get('term', '')

    qs = User.objects.filter(name__icontains=term) | User.objects.filter(code__icontains=term)

    data = [
        {
            "label": f"{u.code} - {u.name}",
            "value": u.code,
            "name": u.name,
            "code": u.code
        }
        for u in qs[:20]
    ]

    return JsonResponse(data, safe=False)


from django.shortcuts import render, redirect, get_object_or_404
from .models import User

# LIST USERS
from django.db.models import Q
from .models import User

def users(request):
    query = request.GET.get('q')

    users = User.objects.all().order_by('name')

    if query:
        users = users.filter(
            Q(name__icontains=query) |
            Q(Mobile__icontains=query) |
            Q(code__icontains=query)
        )

    return render(request, 'users.html', {'users': users})

# ADD USER
from django.shortcuts import render, redirect
from django.contrib import messages
from .models import User

def adduser(request):
    if request.method == "POST":
        name = request.POST.get('name').strip()
        mobile = request.POST.get('Mobile').strip()
        code = request.POST.get('code')

        # ---- CHECK DUPLICATE USER ----
        if User.objects.filter(Mobile=mobile).exists():
            messages.error(request, "User with this mobile number already exists.")
            return redirect('adduser')

        if User.objects.filter(name__iexact=name, Mobile=mobile).exists():
            messages.error(request, "User already exists.")
            return redirect('adduser')

        if code and User.objects.filter(code=code).exists():
            messages.error(request, "Gen No already exists.")
            return redirect('adduser')

        # ---- CREATE USER ----
        User.objects.create(
            name=name,
            Mobile=mobile,
            code=code,
            Address=request.POST.get('Address')
        )

        messages.success(request, "User added successfully.")
        return redirect('adduser')

    return render(request, 'add_user.html')

# EDIT USER
def edit_user(request, id):
    user = get_object_or_404(User, id=id)

    if request.method == "POST":
        user.code = request.POST.get("code")
        user.name = request.POST.get("name")
        user.Mobile = request.POST.get("Mobile")
        user.Address = request.POST.get("Address")
        user.save()
        return redirect("users")

    return render(request, "edit_user.html", {"user": user})


# DELETE USER
def delete_user(request, id):
    user = get_object_or_404(User, id=id)
    user.delete()
    return redirect("users")

from django.shortcuts import render, redirect
from .models import Loan
from .forms import LoanForm  # We'll create this next

def add_loan_view(request):
    if request.method == 'POST':
        form = LoanForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('loans')  # Redirect to a list page or same page
    else:
        form = LoanForm()
    return render(request, 'add_loan.html', {'form': form})
from django.shortcuts import render, redirect
from django.utils import timezone
from decimal import Decimal, InvalidOperation
from datetime import datetime
from .models import Loan
from django.shortcuts import render, redirect
from django.utils import timezone
from decimal import Decimal, InvalidOperation
from datetime import datetime
from .models import Loan, LoanRepayment
from .services import process_loan_repayment
from .models import generate_unique_repayment_code
def loanadd(request):
    VALID_LOAN_TYPES = [
        "MTL LOAN",
        "FDL LOAN",
        "KVP/NSC LOAN",
        "THRIFT FUNDS",
        "FIXED DEPOSITS",
        "WELFARE COLLECTIONS",
    ]

    PAYMENT_TYPES = [
        "SALARY PAID",
        "OFFICE EXPENSES",
        "OTHER PAYMENTS",
    ]

    RECEIPT_TYPES = [
        "ADMISSION FEES",
        "OTHER RECEIPTS",
        "SHARE CAPITAL",
    ]

    if request.method == "POST":
        modes            = request.POST.getlist('mode[]')
        gen_nos          = request.POST.getlist('gen_no[]')
        names            = request.POST.getlist('name[]')
        types            = request.POST.getlist('loan_type[]')
        cashes           = request.POST.getlist('cash[]')
        bank1s           = request.POST.getlist('bank1[]')
        bank2s           = request.POST.getlist('bank2[]')
        adjs             = request.POST.getlist('adj[]')
        opening_balances = request.POST.getlist('opening_balance[]')
        dates            = request.POST.getlist('date[]')
        loan_ids         = request.POST.getlist('loan_id[]')

        def to_decimal(val):
            try:
                return Decimal(val or '0')
            except (InvalidOperation, TypeError):
                return Decimal('0')

        for i in range(len(gen_nos)):
            mode   = modes[i]
            gen_no = gen_nos[i].strip()

            if not mode or not gen_no:
                continue

            name      = names[i].strip()     if i < len(names)     else ""
            loan_type = types[i].strip()     if i < len(types)     else ""

            cash            = to_decimal(cashes[i])
            bank1           = to_decimal(bank1s[i])
            bank2           = to_decimal(bank2s[i])
            adj             = to_decimal(adjs[i])
            opening_balance = to_decimal(opening_balances[i]) if i < len(opening_balances) else Decimal('0')

            if mode == "issue":
                total_amount = cash + bank1 + bank2 + adj + opening_balance
            else:
                total_amount = cash + bank1 + bank2 + adj

            if total_amount <= 0:
                continue

            # ── Parse date ───────────────────────────────────────────────
            if dates[i]:
                try:
                    created_at   = datetime.strptime(dates[i], "%Y-%m-%d")
                    deposit_date = created_at.date()
                except ValueError:
                    created_at   = timezone.now()
                    deposit_date = created_at.date()
            else:
                created_at   = timezone.now()
                deposit_date = created_at.date()

            # ============================================================
            # 🟢 ISSUE NEW LOAN
            # ============================================================
            if mode == "issue":
                if not loan_type:
                    continue

                # ── Non-loan types → OtherCashTransaction ────────────────
                if loan_type not in VALID_LOAN_TYPES:
                    if loan_type in PAYMENT_TYPES:
                        transaction_type = 'PAYMENT'
                    elif loan_type in RECEIPT_TYPES:
                        transaction_type = 'RECEIPT'
                    else:
                        transaction_type = 'PAYMENT'

                    OtherCashTransaction(
                        transaction_type=transaction_type,
                        gen_no=gen_no,
                        name=name,
                        type_of_loan=loan_type,
                        cash=cash,
                        bank1=bank1,
                        bank2=bank2,
                        created_at=created_at,
                    ).save()
                    continue

                # ── Build deposit entry (same shape as submit_new_table) ──
                def build_deposit_entry():
                    entry = {
                        'date':      deposit_date.isoformat(),
                        'amount':    str(total_amount),
                        'breakdown': {}
                    }
                    if cash            > 0: entry['breakdown']['cash']            = str(cash)
                    if bank1           > 0: entry['breakdown']['bank1']           = str(bank1)
                    if bank2           > 0: entry['breakdown']['bank2']           = str(bank2)
                    if adj             > 0: entry['breakdown']['adj']             = str(adj)
                    if opening_balance > 0: entry['breakdown']['opening_balance'] = str(opening_balance)
                    return entry

                # ── Accumulative types: append to existing loan ───────────
                if loan_type in ACCUMULATIVE_TYPES:
                    existing_loan = Loan.objects.filter(
                        gen_no=gen_no,
                        type_of_loan=loan_type,
                        loan_status='Active'
                    ).order_by('created_at', 'id').first()

                    if existing_loan:
                        # Append new deposit entry to source
                        entries = get_deposit_entries(existing_loan)
                        entries.append(build_deposit_entry())
                        set_deposit_entries(existing_loan, entries)

                        existing_loan.amount = safe_decimal(existing_loan.amount) + total_amount
                        existing_loan.save()

                        process_deposit_account(gen_no, loan_type)
                        continue   # ✅ done — do NOT create a new loan

                    # No existing active loan → fall through and create first one

                # ── Standard loan OR first-ever accumulative deposit ──────
                user_loan_id = loan_ids[i].strip() if i < len(loan_ids) else ""

                loan = Loan(
                    gen_no=gen_no,
                    name=name,
                    type_of_loan=loan_type,
                    amount=total_amount,
                    cash=str(cash),
                    bank1=str(bank1),
                    bank2=str(bank2),
                    adj=str(adj),
                    opening_balance=opening_balance,
                    created_at=created_at,
                    loan_status='Active',
                )

                if user_loan_id:
                    loan.code = user_loan_id

                # For first accumulative deposit, seed source with this entry
                if loan_type in ACCUMULATIVE_TYPES:
                    loan.source = json.dumps([build_deposit_entry()])

                loan.save()
                loan.interest = Decimal('0.00')
                loan.save(update_fields=['interest'])

                if loan_type in ACCUMULATIVE_TYPES:
                    process_deposit_account(gen_no, loan_type)
                else:
                    process_loan_repayment(loan)

            # ============================================================
            # 🔵 MANAGE EXISTING LOAN (REPAYMENT)
            # ============================================================
            elif mode == "existing":
                loan_code = loan_ids[i].strip()
                if not loan_code:
                    continue

                try:
                    loan = Loan.objects.get(code=loan_code)

                    LoanRepayment.objects.create(
                        loan=loan,
                        total_payment=total_amount,
                        paid_to_interest=Decimal('0.00'),
                        paid_to_principal=Decimal('0.00'),
                        payment_mode='mixed',
                        remarks='',
                        cash=cash,
                        bank1=bank1,
                        bank2=bank2,
                        adj=adj,
                        code=generate_unique_repayment_code(),
                        type_of_loan=loan.type_of_loan,
                        created_at=created_at,
                    )

                    loan.interest = Decimal('0.00')
                    loan.save(update_fields=['interest'])
                    process_loan_repayment(loan)

                except Loan.DoesNotExist:
                    continue

        return redirect('loanadd')

    return render(request, 'loanadd.html')

from django.views.decorators.csrf import csrf_exempt
from django.db import transaction
from django.views.decorators.http import require_POST, require_GET


# @csrf_exempt
# def delete_loan(request, loan_id):
#     if request.method == 'POST':
#         try:
#             with transaction.atomic():
#                 loan = Loan.objects.get(id=loan_id)
#                 LoanRepayment.objects.filter(loan=loan).delete()
#                 loan.delete()

#             return JsonResponse({'status': 'success'})

#         except Loan.DoesNotExist:
#             return JsonResponse({'status': 'error', 'message': 'Loan not found'})
#         except Exception as e:
#             return JsonResponse({'status': 'error', 'message': str(e)})


from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django.shortcuts import get_object_or_404
from django.db import transaction

from .models import (
    Loan,
    Receipt,
    OtherCashTransaction,
    CashEntry,
    AddCash,
)

@require_POST
@transaction.atomic
def delete_loan(request):
    loan_id = request.POST.get("loan_id")

    if not loan_id:
        return JsonResponse(
            {"status": "error", "message": "Loan ID missing"},
            status=400
        )

    loan = get_object_or_404(Loan, id=loan_id)

    gen_no = loan.gen_no
    loan_type = loan.type_of_loan

    # 1️⃣ DELETE MANUAL TABLES (NO FK)
    Receipt.objects.filter(ref=gen_no).delete()

    OtherCashTransaction.objects.filter(
        gen_no=gen_no,
        type_of_loan=loan_type
    ).delete()

    CashEntry.objects.filter(
        type_of_loan=loan_type
    ).delete()

    AddCash.objects.filter(
        remarks__icontains=gen_no
    ).delete()

    # 2️⃣ DELETE LOAN (CASCADE HANDLES FK TABLES)
    loan.delete()

    return JsonResponse({"status": "success"})




from django.shortcuts import get_object_or_404, redirect, render
from .models import Loan

from django.shortcuts import get_object_or_404, redirect, render
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, date
from .models import Loan, InterestRate
def edit_loan(request, loan_id):
    loan = get_object_or_404(Loan, id=loan_id)

    if request.method == 'POST':
        loan.amount = Decimal(request.POST.get('amount', loan.amount))
        loan.interest = Decimal(request.POST.get('interest', loan.interest or 0))  # ← take from form
        loan.cash = Decimal(request.POST.get('cash', loan.cash or 0))
        loan.bank1 = request.POST.get('bank1', '-')
        loan.bank2 = request.POST.get('bank2', '-')
        loan.adj = request.POST.get('adj', '-')

        date_input = request.POST.get('date')
        if date_input:
            loan.created_at = datetime.strptime(date_input, "%Y-%m-%d")

        loan.save()
        return redirect('loans')

    # GET — just pass the loan as-is, no recalculation
    return render(request, 'edit_loan.html', {'loan': loan})

from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse
from decimal import Decimal
from .models import OtherCashTransaction
from django.views.decorators.http import require_POST


def edit_other_cash_transaction(request, id):
    transaction = get_object_or_404(OtherCashTransaction, id=id)

    if request.method == "POST":
        transaction.transaction_type = request.POST.get("transaction_type")
        transaction.type_of_loan = request.POST.get("type_of_loan")

        transaction.cash = Decimal(request.POST.get("cash", 0) or 0)
        transaction.bank1 = Decimal(request.POST.get("bank1", 0) or 0)
        transaction.bank2 = Decimal(request.POST.get("bank2", 0) or 0)

        transaction.save()  # amount auto-calculates in model

        return redirect("loans")

    return render(request, "edit_loan2.html", {
        "transaction": transaction
    })



@require_POST
def delete_other_cash(request):
    try:
        transaction_id = request.POST.get("transaction_id")
        transaction = OtherCashTransaction.objects.get(id=transaction_id)
        transaction.delete()
        return JsonResponse({"status": "success"})
    except OtherCashTransaction.DoesNotExist:
        return JsonResponse({"status": "error", "message": "Not found"}, status=404)

from django.shortcuts import render
from decimal import Decimal
from django.db.models import Sum, Value, DecimalField
from django.db.models.functions import Coalesce

from .models import Loan, LoanRepayment, OtherCashTransaction, User


# Safe decimal conversion
def safe_decimal(value):
    try:
        return Decimal(value or 0)
    except Exception:
        return Decimal('0')

from decimal import Decimal
from django.shortcuts import render
from django.db.models import Sum, Value, DecimalField
from django.db.models.functions import Coalesce


def safe_decimal(value):
    try:
        return Decimal(value or 0)
    except Exception:
        return Decimal('0')
from decimal import Decimal
from django.shortcuts import render
from django.db.models import Sum, Value, DecimalField
from django.db.models.functions import Coalesce
from .models import User, Loan, LoanRepayment, OtherCashTransaction


def safe_decimal(val):
    """Helper to safely convert to Decimal."""
    try:
        return Decimal(val or 0)
    except:
        return Decimal(0)

from decimal import Decimal
from django.shortcuts import render
from django.db.models import Sum, Value, DecimalField
from django.db.models.functions import Coalesce
from .models import User, Loan, LoanRepayment, OtherCashTransaction


def safe_decimal(val):
    """Helper to safely convert to Decimal."""
    try:
        return Decimal(val or 0)
    except:
        return Decimal(0)


def dashboard(request):
    gen_no = None
    user_name = ''

    LOAN_TYPES = ['MTL LOAN', 'FDL LOAN', 'KVP/NSC LOAN']
    DEPOSIT_TYPES = ['FIXED DEPOSITS', 'THRIFT FUNDS', 'WELFARE COLLECTIONS']
    OTHER_TYPES = ['ADMISSION FEES', 'OTHER RECEIPTS', 'SALARY PAID', 'OFFICE EXPENSES', 'OTHER PAYMENTS']

    loans = []
    deposits = []
    others = []

    # ================= ONLY LOAD AFTER SEARCH =================
    if request.method == "POST":
        gen_no = request.POST.get("gen_no")

        if gen_no:
            user = User.objects.filter(code=gen_no).first()
            if user:
                user_name = user.name

            # ------------------------------------------------------
            # Fetch loans and deposits
            # ------------------------------------------------------
            loans_qs = Loan.objects.filter(gen_no=gen_no, type_of_loan__in=LOAN_TYPES).order_by('-id')[:20]
            deposits_qs = Loan.objects.filter(gen_no=gen_no, type_of_loan__in=DEPOSIT_TYPES).order_by('-id')[:20]

            def compute_rows(qs):
                """Fetch balance directly from DB instead of computing"""
                rows = []
                for loan in qs:
                    rows.append({
                        'id': loan.id,
                        'gen_no': loan.gen_no,
                        'name': loan.name,
                        'ref': loan.code or '',
                        'type': loan.type_of_loan,
                        'amount': safe_decimal(loan.amount),
                        'interest': safe_decimal(loan.interest),
                        'balance': safe_decimal(loan.balance),  # <-- directly from DB
                        'created_at': getattr(loan, 'created_at', None),
                        'status': loan.loan_status  # <-- directly from DB
                    })
                return rows

            # Compute loans
            loans = compute_rows(loans_qs)

            # Include closed loans as well (avoiding duplicates)
            closed_loans_qs = Loan.objects.filter(gen_no=gen_no, type_of_loan__in=LOAN_TYPES).order_by('-id')[:20]
            closed_loans = compute_rows(closed_loans_qs)
            loans_ids = {l['id'] for l in loans}
            for loan in closed_loans:
                if loan['id'] not in loans_ids:
                    loans.append(loan)

            # Compute deposits (same logic)
            deposits = compute_rows(deposits_qs)

            # ------------------------------------------------------
            # Other transactions
            # ------------------------------------------------------
            transactions = OtherCashTransaction.objects.filter(gen_no=gen_no).order_by('-id')[:20]
            user_map = {u.code: u.name for u in User.objects.all()}

            for txn in transactions:
                others.append({
                    'id': txn.id,
                    'gen_no': txn.gen_no,
                    'name': user_map.get(txn.gen_no, 'Unknown'),
                    'type_of_loan': txn.type_of_loan,
                    'ref': txn.code or '',
                    'amount': safe_decimal(txn.amount),
                    'created_at': txn.created_at,
                })

    return render(request, 'dashboard.html', {
        'LOAN_TYPES': LOAN_TYPES,
        'DEPOSIT_TYPES': DEPOSIT_TYPES,
        'OTHER_TYPES': OTHER_TYPES,
        'loans': loans,
        'deposits': deposits,
        'others': others,
        'gen_no': gen_no,
        'user_name': user_name,
    })



# home

from django.http import JsonResponse
from django.shortcuts import get_object_or_404

def get_loan(request, loan_id):
    loan = get_object_or_404(Loan, id=loan_id)

    data = {
        "id": loan.id,
        "amount": str(loan.amount),
        "interest": str(loan.interest),
        "cash": str(loan.cash),
        "bank1": loan.bank1,
        "bank2": loan.bank2,
        "adj": loan.adj,
        "date": loan.created_at.strftime("%Y-%m-%d"),
    }

    return JsonResponse(data)




from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, date

def update_loan(request):

    if request.method == 'POST':

        loan_id = request.POST.get('loan_id')
        loan = get_object_or_404(Loan, id=loan_id)

        loan.amount = Decimal(request.POST.get('amount', loan.amount))
        loan.cash = Decimal(request.POST.get('cash', loan.cash or 0))
        loan.bank1 = request.POST.get('bank1', '-')
        loan.bank2 = request.POST.get('bank2', '-')
        loan.adj = request.POST.get('adj', '-')

        date_input = request.POST.get('date')
        if date_input:
            loan.created_at = datetime.strptime(date_input, "%Y-%m-%d")

        today = date.today()
        start_date = loan.created_at.date() if isinstance(loan.created_at, datetime) else loan.created_at

        if start_date < today:
            try:
                rate_obj = InterestRate.objects.get(Type_of_Receipt=loan.type_of_loan)
                annual_rate = Decimal(rate_obj.interest) / Decimal('100')
                days = (today - start_date).days

                loan.interest = (
                    loan.amount * annual_rate * Decimal(days) / Decimal('365')
                ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

            except InterestRate.DoesNotExist:
                loan.interest = 0

        loan.save()

        return JsonResponse({"status": "success"})

    return JsonResponse({"status": "error"})







# 17 feb 2026
from decimal import Decimal, InvalidOperation
from django.shortcuts import render, get_object_or_404, redirect
from django.db.models import Sum
from .models import Loan, LoanRepayment

from decimal import Decimal, InvalidOperation
from django.db.models import Sum
from django.shortcuts import render, get_object_or_404, redirect
from .models import Loan, LoanRepayment



from django.shortcuts import render, get_object_or_404, redirect
from django.db.models import Sum
from decimal import Decimal, InvalidOperation
from .models import Loan, LoanRepayment

from django.shortcuts import render, get_object_or_404, redirect
from django.db.models import Sum
from decimal import Decimal, InvalidOperation
from .models import Loan, LoanRepayment
import json
from django.shortcuts import render, get_object_or_404, redirect
from django.db.models import Sum
from decimal import Decimal, InvalidOperation
from .models import Loan, LoanRepayment
import json

EXPAND_SOURCE_TYPES = ['THRIFT FUNDS', 'WELFARE COLLECTIONS']

def loan_repayment_list(request, loan_id):
    selected_loan = get_object_or_404(Loan, id=loan_id)
    loans = Loan.objects.filter(gen_no=selected_loan.gen_no).order_by('-id')

    from_date = request.GET.get('from_date')
    to_date   = request.GET.get('to_date')

    # ── Handle source-entry edits / deletes BEFORE the loan loop ────────────
    if request.method == 'POST':
        for key in request.POST:
            # DELETE a source entry:  delete_source_<loan_id>_<index>
            if key.startswith('delete_source_'):
                parts = key.split('_')          # ['delete','source','<lid>','<idx>']
                src_loan_id = int(parts[2])
                src_idx     = int(parts[3])
                src_loan    = get_object_or_404(Loan, id=src_loan_id)
                try:
                    entries = json.loads(src_loan.source)
                    entries.pop(src_idx)
                    src_loan.source = json.dumps(entries)
                    src_loan.save()
                except Exception:
                    pass
                return redirect(request.get_full_path())

            # SAVE a source entry:  save_source_<loan_id>_<index>
            if key.startswith('save_source_'):
                parts = key.split('_')          # ['save','source','<lid>','<idx>']
                src_loan_id = int(parts[2])
                src_idx     = int(parts[3])
                src_loan    = get_object_or_404(Loan, id=src_loan_id)

                def gd(name):
                    try:
                        return str(Decimal(request.POST.get(name, '0').strip() or '0'))
                    except (InvalidOperation, TypeError):
                        return '0'

                prefix = f"src_{src_loan_id}_{src_idx}"
                try:
                    entries = json.loads(src_loan.source)
                    entry   = entries[src_idx]

                    new_cash  = gd(f"cash_{prefix}")
                    new_bank1 = gd(f"bank1_{prefix}")
                    new_bank2 = gd(f"bank2_{prefix}")
                    new_adj   = gd(f"adj_{prefix}")
                    new_ob    = gd(f"ob_{prefix}")
                    new_online= gd(f"online_{prefix}")
                    new_date  = request.POST.get(f"date_{prefix}", entry.get('date',''))

                    entry['date']   = new_date
                    entry['amount'] = str(
                        Decimal(new_cash) + Decimal(new_bank1) +
                        Decimal(new_bank2) + Decimal(new_adj)  +
                        Decimal(new_ob)   + Decimal(new_online)
                    )
                    entry['breakdown'] = {
                        'cash': new_cash, 'bank1': new_bank1,
                        'bank2': new_bank2, 'adj': new_adj,
                        'opening_balance': new_ob, 'online': new_online,
                    }
                    entries[src_idx] = entry
                    src_loan.source  = json.dumps(entries)
                    src_loan.save()
                except Exception:
                    pass
                return redirect(request.get_full_path())

    loan_data = []

    for loan in loans:
        repayments = LoanRepayment.objects.filter(loan=loan).order_by('-created_at')

        if from_date:
            repayments = repayments.filter(created_at__date__gte=from_date)
        if to_date:
            repayments = repayments.filter(created_at__date__lte=to_date)

        if request.method == 'POST':
            for repayment in repayments:
                save_btn   = f"save_{repayment.code}"
                delete_btn = f"delete_{repayment.code}"

                if delete_btn in request.POST:
                    repayment.delete()
                    return redirect(request.get_full_path())

                if save_btn in request.POST:
                    def get_decimal(name):
                        try:
                            return Decimal(request.POST.get(name, '0').strip() or '0')
                        except (InvalidOperation, TypeError):
                            return Decimal('0')

                    cash            = get_decimal(f"cash_{repayment.code}")
                    bank1           = get_decimal(f"bank1_{repayment.code}")
                    bank2           = get_decimal(f"bank2_{repayment.code}")
                    adj             = get_decimal(f"adj_{repayment.code}")
                    opening_balance = get_decimal(f"opening_balance_{repayment.code}")

                    actual_payment = cash + bank1 + bank2 + adj
                    total_payment  = actual_payment + opening_balance

                    previous = LoanRepayment.objects.filter(
                        loan=loan
                    ).exclude(id=repayment.id).aggregate(
                        total_principal=Sum('paid_to_principal'),
                        total_interest=Sum('paid_to_interest')
                    )

                    total_paid_principal = previous['total_principal'] or Decimal('0')
                    total_paid_interest  = previous['total_interest']  or Decimal('0')

                    loan_amount   = loan.amount   or Decimal('0')
                    loan_interest = loan.interest or Decimal('0')

                    remaining_principal = loan_amount   - total_paid_principal
                    remaining_interest  = loan_interest - total_paid_interest

                    paid_to_interest  = min(remaining_interest,  actual_payment)
                    leftover          = actual_payment - paid_to_interest
                    paid_to_principal = min(remaining_principal, leftover)

                    repayment.cash            = cash
                    repayment.bank1           = bank1
                    repayment.bank2           = bank2
                    repayment.adj             = adj
                    repayment.opening_balance = opening_balance
                    repayment.total_payment   = total_payment
                    repayment.paid_to_interest  = paid_to_interest
                    repayment.paid_to_principal = paid_to_principal
                    repayment.save()
                    return redirect(request.get_full_path())

        totals = repayments.aggregate(
            total_cash=Sum('cash'),
            total_bank1=Sum('bank1'),
            total_bank2=Sum('bank2'),
            total_adj=Sum('adj'),
            total_opening_balance=Sum('opening_balance'),
            total_payment=Sum('total_payment'),
        )

        source_rows = []
        if loan.type_of_loan in EXPAND_SOURCE_TYPES and getattr(loan, 'source', None):
            try:
                entries = json.loads(loan.source)
                for idx, entry in enumerate(entries):       # ← track index
                    breakdown = entry.get('breakdown', {})
                    entry_date_str = entry.get('date', '')
                    if from_date and entry_date_str < from_date:
                        continue
                    if to_date and entry_date_str > to_date:
                        continue
                    source_rows.append({
                        'idx':             idx,             # ← NEW
                        'loan_id':         loan.id,         # ← NEW
                        'date':            entry_date_str,
                        'amount':          entry.get('amount', '0'),
                        'cash':            breakdown.get('cash',            '0'),
                        'bank1':           breakdown.get('bank1',           '0'),
                        'bank2':           breakdown.get('bank2',           '0'),
                        'adj':             breakdown.get('adj',             '0'),
                        'opening_balance': breakdown.get('opening_balance', '0'),
                        'online':          breakdown.get('online',          '0'),
                        'is_source':       True,
                    })
            except Exception:
                pass

        loan_data.append({
            'loan':        loan,
            'repayments':  repayments,
            'totals':      totals,
            'source_rows': source_rows,
        })

    return render(request, 'loan_repayment_list.html', {
        'loan_data':  loan_data,
        'gen_no':     selected_loan.gen_no,
        'from_date':  from_date,
        'to_date':    to_date,
    })

def loan_repayment_listd(request, loan_id):
    loan = get_object_or_404(Loan, id=loan_id)
    source = request.GET.get('source')

    # ---------------- BASE QUERY ----------------
    repayments = LoanRepayment.objects.filter(
        loan=loan
    ).order_by('-created_at')

    # ---------------- DATE FILTERS (GET) ----------------
    from_date = request.GET.get('from_date')
    to_date = request.GET.get('to_date')

    if from_date:
        repayments = repayments.filter(created_at__date__gte=from_date)

    if to_date:
        repayments = repayments.filter(created_at__date__lte=to_date)

    # ---------------- POST: EDIT / DELETE ----------------
    if request.method == 'POST':
        for repayment in repayments:
            save_btn = f"save_{repayment.code}"
            delete_btn = f"delete_{repayment.code}"

            # ---------- DELETE ----------
            if delete_btn in request.POST:
                repayment.delete()
                return redirect(
                    f"{request.path}?from_date={from_date or ''}&to_date={to_date or ''}"
                )

            # ---------- EDIT / SAVE ----------
            if save_btn in request.POST:

                def get_decimal(name):
                    try:
                        return Decimal(request.POST.get(name, '0').strip() or '0')
                    except (InvalidOperation, TypeError):
                        return Decimal('0')

                cash = get_decimal(f"cash_{repayment.code}")
                bank1 = get_decimal(f"bank1_{repayment.code}")
                bank2 = get_decimal(f"bank2_{repayment.code}")
                adj = get_decimal(f"adj_{repayment.code}")

                total_payment = cash + bank1 + bank2 + adj

                # ---------- RECALCULATE PRINCIPAL / INTEREST ----------
                previous = LoanRepayment.objects.filter(
                    loan=loan
                ).exclude(id=repayment.id).aggregate(
                    total_principal=Sum('paid_to_principal'),
                    total_interest=Sum('paid_to_interest')
                )

                total_paid_principal = previous['total_principal'] or Decimal('0')
                total_paid_interest = previous['total_interest'] or Decimal('0')

                loan_amount = loan.amount or Decimal('0')
                loan_interest = loan.interest or Decimal('0')

                remaining_principal = loan_amount - total_paid_principal
                remaining_interest = loan_interest - total_paid_interest

                paid_to_interest = min(remaining_interest, total_payment)
                leftover = total_payment - paid_to_interest
                paid_to_principal = min(remaining_principal, leftover)

                # ---------- SAVE ----------
                repayment.cash = cash
                repayment.bank1 = bank1
                repayment.bank2 = bank2
                repayment.adj = adj
                repayment.total_payment = total_payment
                repayment.paid_to_interest = paid_to_interest
                repayment.paid_to_principal = paid_to_principal
                repayment.save()

                return redirect(
                    f"{request.path}?source={source or ''}&from_date={from_date or ''}&to_date={to_date or ''}"
                )


    # ---------------- SUMMARY TOTALS ----------------
    totals = repayments.aggregate(
        total_cash=Sum('cash'),
        total_bank1=Sum('bank1'),
        total_bank2=Sum('bank2'),
        total_adj=Sum('adj')
    )

    # ---------------- RENDER ----------------
    return render(
        request,
        'loan_repayment_listd.html',
        {
            'loan': loan,
            'repayments': repayments,
            'totals': totals,
            'from_date': from_date,
            'to_date': to_date,
            'source': source,  # ✅ Add this
        }
    )

# 26

from django.shortcuts import render, get_object_or_404
from .models import Loan, LoanRepayment


def loan_transactions_view(request, loan_id):
    # Get the clicked loan first
    selected_loan = get_object_or_404(Loan, id=loan_id)

    # Get ALL loans of this user using GEN NO
    loans = Loan.objects.filter(gen_no=selected_loan.gen_no).order_by('-id')

    loan_data = []

    for loan in loans:
        repayments = LoanRepayment.objects.filter(
            loan_id=loan.id
        ).order_by('-created_at')

        loan_data.append({
            "loan": loan,
            "repayments": repayments
        })

    context = {
        "loan_data": loan_data,
        "gen_no": selected_loan.gen_no
    }

    return render(request, "loan_transactions.html", context)



from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from .models import Loan, LoanRepayment
from .pdf_utils import build_user_pdf, build_single_loan_pdf


# =====================================================
# DOWNLOAD FULL USER REPORT (ALL LOANS + ALL REPAYMENTS)
# =====================================================
# def download_user_pdf(request, gen_no):
#     """
#     Fetch complete database data:
#     GEN_NO → Loans → LoanRepayments
#     """

#     # Get all loans for this GEN_NO
#     loans = Loan.objects.filter(gen_no=gen_no).order_by("id")

#     if not loans.exists():
#         return HttpResponse("No data found for this GEN NO")

#     # Build structured data for PDF
#     loan_blocks = []

#     for loan in loans:
#         # repayments = LoanRepayment.objects.filter(
#         #     loan_id=loan.id
#         # ).order_by("date")  # change field if your date field name differs

#         repayments = LoanRepayment.objects.filter(
#     loan_id=loan.id
# ).order_by("created_at")

#         loan_blocks.append({
#             "loan": loan,
#             "repayments": repayments
#         })

#     # Create PDF response
#     response = HttpResponse(content_type="application/pdf")
#     response["Content-Disposition"] = f'attachment; filename="{gen_no}_Full_Report.pdf"'

#     # Send COMPLETE data to PDF builder
#     build_user_pdf(response, gen_no, loan_blocks)

#     return response


# =====================================================
# DOWNLOAD SINGLE LOAN REPORT (ONE LOAN + ITS REPAYMENTS)
# =====================================================
def download_loan_pdf(request, loan_id):
    """
    Fetch single loan + all its repayments
    """

    loan = get_object_or_404(Loan, id=loan_id)

    # repayments = LoanRepayment.objects.filter(
    #     loan_id=loan.id
    # ).order_by("date")

    repayments = LoanRepayment.objects.filter(
    loan_id=loan.id
).order_by("created_at")

    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="Loan_{loan.code}.pdf"'

    build_single_loan_pdf(response, loan, repayments)

    return response




def loan_repayment_listd(request, loan_id):
    loan = get_object_or_404(Loan, id=loan_id)
    source = request.GET.get('source')

    # ---------------- BASE QUERY ----------------
    repayments = LoanRepayment.objects.filter(
        loan=loan
    ).order_by('-created_at')

    # ---------------- DATE FILTERS (GET) ----------------
    from_date = request.GET.get('from_date')
    to_date = request.GET.get('to_date')

    if from_date:
        repayments = repayments.filter(created_at__date__gte=from_date)

    if to_date:
        repayments = repayments.filter(created_at__date__lte=to_date)

    # ---------------- POST: EDIT / DELETE ----------------
    if request.method == 'POST':
        for repayment in repayments:
            save_btn = f"save_{repayment.code}"
            delete_btn = f"delete_{repayment.code}"

            # ---------- DELETE ----------
            if delete_btn in request.POST:
                repayment.delete()
                return redirect(
                    f"{request.path}?from_date={from_date or ''}&to_date={to_date or ''}"
                )

            # ---------- EDIT / SAVE ----------
            if save_btn in request.POST:

                def get_decimal(name):
                    try:
                        return Decimal(request.POST.get(name, '0').strip() or '0')
                    except (InvalidOperation, TypeError):
                        return Decimal('0')

                cash = get_decimal(f"cash_{repayment.code}")
                bank1 = get_decimal(f"bank1_{repayment.code}")
                bank2 = get_decimal(f"bank2_{repayment.code}")
                adj = get_decimal(f"adj_{repayment.code}")

                total_payment = cash + bank1 + bank2 + adj

                # ---------- RECALCULATE PRINCIPAL / INTEREST ----------
                previous = LoanRepayment.objects.filter(
                    loan=loan
                ).exclude(id=repayment.id).aggregate(
                    total_principal=Sum('paid_to_principal'),
                    total_interest=Sum('paid_to_interest')
                )

                total_paid_principal = previous['total_principal'] or Decimal('0')
                total_paid_interest = previous['total_interest'] or Decimal('0')

                loan_amount = loan.amount or Decimal('0')
                loan_interest = loan.interest or Decimal('0')

                remaining_principal = loan_amount - total_paid_principal
                remaining_interest = loan_interest - total_paid_interest

                paid_to_interest = min(remaining_interest, total_payment)
                leftover = total_payment - paid_to_interest
                paid_to_principal = min(remaining_principal, leftover)

                # ---------- SAVE ----------
                repayment.cash = cash
                repayment.bank1 = bank1
                repayment.bank2 = bank2
                repayment.adj = adj
                repayment.total_payment = total_payment
                repayment.paid_to_interest = paid_to_interest
                repayment.paid_to_principal = paid_to_principal
                repayment.save()

                return redirect(
                    f"{request.path}?source={source or ''}&from_date={from_date or ''}&to_date={to_date or ''}"
                )


    # ---------------- SUMMARY TOTALS ----------------
    totals = repayments.aggregate(
        total_cash=Sum('cash'),
        total_bank1=Sum('bank1'),
        total_bank2=Sum('bank2'),
        total_adj=Sum('adj')
    )

    # ---------------- RENDER ----------------
    return render(
        request,
        'loan_repayment_listd.html',
        {
            'loan': loan,
            'repayments': repayments,
            'totals': totals,
            'from_date': from_date,
            'to_date': to_date,
            'source': source,  # ✅ Add this
        }
    )

# 26
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from .models import Loan, LoanRepayment

def loan_transactions_view(request, loan_id):

    loan = get_object_or_404(Loan, id=loan_id)
    loan_type = loan.type_of_loan

    # Get only repayments of this loan
    repayments = LoanRepayment.objects.filter(
        loan=loan
    ).order_by('-created_at', '-id')

    payments = []
    receipts = []

    # SAME swap logic as reports page
    if loan_type in SWAP_LOAN_TYPES:
        # Deposit types → Loan = receipt, Repayment = payment
        receipts.append(loan)
        payments = list(repayments)
    else:
        # Normal loans → Loan = payment, Repayment = receipt
        payments.append(loan)
        receipts = list(repayments)

    # ---------------- FORMAT PAYMENTS ----------------
    payment_data = []

    for p in payments:
        if isinstance(p, Loan):
            payment_data.append({
                "code": p.code,
                "principal": safe_decimal(p.amount),
                "interest": safe_decimal(p.interest),
                "total": safe_decimal(p.amount),
                "payment_mode": "-",
                "opening_balance": safe_decimal(getattr(p, "opening_balance", 0)),
                "cash": safe_decimal(p.cash),
                "bank1": safe_decimal(p.bank1),
                "bank2": safe_decimal(p.bank2),
                "adjustment": safe_decimal(getattr(p, "adj", 0)),
                "remarks": "-",
                "created_at": fmt(p.created_at)
            })
        else:  # LoanRepayment
            payment_data.append({
                "code": p.code,
                "principal": safe_decimal(p.paid_to_principal),
                "interest": safe_decimal(p.paid_to_interest),
                "total": safe_decimal(p.total_payment),
                "payment_mode": p.payment_mode,
                "opening_balance": safe_decimal(getattr(p, "opening_balance", 0)),
                "cash": safe_decimal(p.cash),
                "bank1": safe_decimal(p.bank1),
                "bank2": safe_decimal(p.bank2),
                "adjustment": safe_decimal(getattr(p, "adj", 0)),  # ✅ correct
                "remarks": p.remarks,
                "created_at": fmt(p.created_at)
            })

    # ---------------- FORMAT RECEIPTS ----------------
    receipt_data = []

    for r in receipts:
        if isinstance(r, Loan):
            receipt_data.append({
                "code": r.code,
                "loan_id": r.id,
                "type_of_loan": r.type_of_loan,
                "total_payment": safe_decimal(r.amount),
                "paid_to_interest": safe_decimal(r.interest),
                "paid_to_principal": safe_decimal(r.amount),
                "payment_mode": "-",
                "opening_balance": safe_decimal(getattr(r, "opening_balance", 0)),
                "cash": safe_decimal(r.cash),
                "bank1": safe_decimal(r.bank1),
                "bank2": safe_decimal(r.bank2),
                "adjustment": 0,
                "remarks": "-",
                "created_at": fmt(r.created_at)
            })
        else:  # LoanRepayment
            receipt_data.append({
                "code": r.code,
                "loan_id": r.loan.id,
                "type_of_loan": r.loan.type_of_loan,
                "total_payment": safe_decimal(r.total_payment),
                "paid_to_interest": safe_decimal(r.paid_to_interest),
                "paid_to_principal": safe_decimal(r.paid_to_principal),
                "payment_mode": r.payment_mode,
                "opening_balance": safe_decimal(getattr(r, "opening_balance", 0)),
                "cash": safe_decimal(r.cash),
                "bank1": safe_decimal(r.bank1),
                "bank2": safe_decimal(r.bank2),
                "adjustment": safe_decimal(getattr(r, "adj", 0)),  # ✅ FIXED
                "remarks": r.remarks,
                "created_at": fmt(r.created_at)
            })

    return JsonResponse({
        "payments": payment_data,
        "receipts": receipt_data
    })

from django.http import JsonResponse
from django.http import JsonResponse

def active_loans_api(request):
    gen_no = request.GET.get('gen_no')

    loans = Loan.objects.filter(
        gen_no=gen_no,
        loan_status='Active'
    ).values('code', 'type_of_loan')

    return JsonResponse(
        [
            {
                'code': loan['code'],
                'type': loan['type_of_loan']
            }
            for loan in loans
        ],
        safe=False
    )





from decimal import Decimal, InvalidOperation
from datetime import datetime
from django.utils import timezone
from django.shortcuts import redirect
from .models import Loan, LoanRepayment, generate_unique_repayment_code
from .services import process_loan_repayment

def payments_receipts_add(request):
    if request.method == "POST":
        # ========== PAYMENTS ==========
        rep_gen_nos   = request.POST.getlist('rep_gen_no[]')
        rep_names     = request.POST.getlist('rep_name[]')
        rep_loan_ids  = request.POST.getlist('rep_loan_id[]')
        rep_types     = request.POST.getlist('rep_type[]')
        rep_cashes    = request.POST.getlist('rep_cash[]')
        rep_bank1s    = request.POST.getlist('rep_bank1[]')
        rep_bank2s    = request.POST.getlist('rep_bank2[]')
        rep_adjs      = request.POST.getlist('rep_adj[]')
        rep_dates     = request.POST.getlist('rep_date[]')

        # ========== RECEIPTS ==========
        rec_gen_nos   = request.POST.getlist('rec_gen_no[]')
        rec_names     = request.POST.getlist('rec_name[]')
        rec_loan_ids  = request.POST.getlist('rec_loan_id[]')
        rec_types     = request.POST.getlist('rec_type[]')
        rec_cashes    = request.POST.getlist('rec_cash[]')
        rec_bank1s    = request.POST.getlist('rec_bank1[]')
        rec_bank2s    = request.POST.getlist('rec_bank2[]')
        rec_adjs      = request.POST.getlist('rec_adj[]')
        rec_dates     = request.POST.getlist('rec_date[]')

        def to_decimal(val):
            try:
                return Decimal(val)
            except (InvalidOperation, TypeError):
                return Decimal('0')

        # ---------- PROCESS PAYMENTS ----------
        for i in range(len(rep_gen_nos)):
            gen_no = rep_gen_nos[i].strip()
            loan_id = rep_loan_ids[i].strip()
            if not gen_no or not loan_id:
                continue

            try:
                loan = Loan.objects.get(code=loan_id)
            except Loan.DoesNotExist:
                continue

            cash  = to_decimal(rep_cashes[i])
            bank1 = to_decimal(rep_bank1s[i])
            bank2 = to_decimal(rep_bank2s[i])
            adj   = to_decimal(rep_adjs[i])
            total_payment = cash + bank1 + bank2 + adj

            if total_payment <= 0:
                continue

            date_str = rep_dates[i]
            created_at = timezone.now()
            if date_str:
                try:
                    created_at = datetime.strptime(date_str, "%Y-%m-%d")
                except ValueError:
                    pass

            # Allocate to interest first
            process_loan_repayment(loan)
            loan.refresh_from_db()
            paid_to_interest = min(loan.interest, total_payment)
            remaining = total_payment - paid_to_interest
            paid_to_principal = min(loan.balance, remaining)

            LoanRepayment.objects.create(
                loan=loan,
                total_payment=total_payment,
                paid_to_interest=paid_to_interest,
                paid_to_principal=paid_to_principal,
                payment_mode='mixed',
                remarks='Payment',
                cash=cash,
                bank1=bank1,
                bank2=bank2,
                adj=adj,
                code=generate_unique_repayment_code(),
                type_of_loan=loan.type_of_loan,
                created_at=created_at
            )

            process_loan_repayment(loan)
            loan.refresh_from_db()

        # ---------- PROCESS RECEIPTS ----------
        for i in range(len(rec_gen_nos)):
            gen_no = rec_gen_nos[i].strip()
            loan_id = rec_loan_ids[i].strip()
            if not gen_no or not loan_id:
                continue

            try:
                loan = Loan.objects.get(code=loan_id)
            except Loan.DoesNotExist:
                continue

            cash  = to_decimal(rec_cashes[i])
            bank1 = to_decimal(rec_bank1s[i])
            bank2 = to_decimal(rec_bank2s[i])
            adj   = to_decimal(rec_adjs[i])
            total_payment = cash + bank1 + bank2 + adj

            if total_payment <= 0:
                continue

            date_str = rec_dates[i]
            created_at = timezone.now()
            if date_str:
                try:
                    created_at = datetime.strptime(date_str, "%Y-%m-%d")
                except ValueError:
                    pass

            process_loan_repayment(loan)
            loan.refresh_from_db()
            paid_to_interest = min(loan.interest, total_payment)
            remaining = total_payment - paid_to_interest
            paid_to_principal = min(loan.balance, remaining)

            LoanRepayment.objects.create(
                loan=loan,
                total_payment=total_payment,
                paid_to_interest=paid_to_interest,
                paid_to_principal=paid_to_principal,
                payment_mode='mixed',
                remarks='Receipt',
                cash=cash,
                bank1=bank1,
                bank2=bank2,
                adj=adj,
                code=generate_unique_repayment_code(),
                type_of_loan=loan.type_of_loan,
                created_at=created_at
            )

            process_loan_repayment(loan)
            loan.refresh_from_db()

        return redirect('payments_receipts_add')

    return render(request, 'payments_receipts.html')




def download_user_pdf(request, gen_no, report_type):

    loans = Loan.objects.filter(gen_no=gen_no)

    if report_type == "active":
        loans = loans.filter(loan_status__iexact="active")
        filename = f"{gen_no}_Active_Loans.pdf"

    elif report_type == "closed":
        loans = loans.filter(loan_status__iexact="closed")
        filename = f"{gen_no}_Closed_Loans.pdf"

    else:
        filename = f"{gen_no}_Full_Report.pdf"

    loans = loans.order_by("id")

    if not loans.exists():
        return HttpResponse("No matching loan data found.")

    loan_blocks = []

    for loan in loans:
        repayments = LoanRepayment.objects.filter(
            loan_id=loan.id
        ).order_by("created_at")

        loan_blocks.append({
            "loan": loan,
            "repayments": repayments
        })

    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'

    build_user_pdf(response, gen_no, loan_blocks)

    return response




from django.shortcuts import get_object_or_404, redirect, render
from django.contrib import messages
from decimal import Decimal
from .models import CashEntry

def edit_cash_entry(request, id):
    entry = get_object_or_404(CashEntry, id=id)

    if request.method == "POST":
        amount = Decimal(request.POST.get("amount"))
        remarks = request.POST.get("remarks")

        code = entry.code

        # 🔥 Extract base code (TR0001)
        if "-DR" in code:
            base_code = code.replace("-DR", "")
        elif "-CR" in code:
            base_code = code.replace("-CR", "")
        else:
            base_code = None

        # ================= TRANSFER =================
        if base_code and entry.type_of_loan == "Transfer":

            dr_entry = CashEntry.objects.filter(code=f"{base_code}-DR").first()
            cr_entry = CashEntry.objects.filter(code=f"{base_code}-CR").first()

            if dr_entry and cr_entry:
                # 🔒 KEEP type same, only update amount & remarks

                dr_entry.amount = -abs(amount)
                dr_entry.remarks = remarks
                dr_entry.save()

                cr_entry.amount = abs(amount)
                cr_entry.remarks = remarks
                cr_entry.save()

                messages.success(request, f"Transfer {base_code} updated successfully ✅")

        # ================= NORMAL ENTRY =================
        else:
            entry.amount = amount
            entry.remarks = remarks
            entry.save()

            messages.success(request, "Entry updated successfully ✅")

        return redirect('cash_withdrawals')

    return render(request, 'edit_cash.html', {'entry': entry})

from django.shortcuts import get_object_or_404, redirect
from django.contrib import messages
from .models import CashEntry

def delete_cash_entry(request, id):
    if request.method == "POST":
        entry = get_object_or_404(CashEntry, id=id)

        code = entry.code  # e.g. TR0001-DR

        # 🔥 extract base code (TR0001)
        if "-DR" in code:
            base_code = code.replace("-DR", "")
        elif "-CR" in code:
            base_code = code.replace("-CR", "")
        else:
            base_code = code  # normal entry (not transfer)

        # 🔥 delete both DR & CR
        related_entries = CashEntry.objects.filter(code__startswith=base_code)

        count = related_entries.count()
        related_entries.delete()

        # messages.success(request, f"{count} linked entries deleted successfully ✅")

    return redirect('cash_withdrawals')





# today

from datetime import datetime, date
from django.http import JsonResponse
from django.db import IntegrityError
from django.utils import timezone
from decimal import Decimal, InvalidOperation
from .services import (
    process_loan_repayment,
    process_deposit_account,
    safe_decimal,
    ACCUMULATIVE_TYPES,
)
from datetime import datetime, date
from django.http import JsonResponse
from django.db import IntegrityError
from decimal import Decimal, InvalidOperation
from .services import process_loan_repayment, process_deposit_account, safe_decimal, ACCUMULATIVE_TYPES
from .services import process_loan_repayment, process_deposit_account, safe_decimal, ACCUMULATIVE_TYPES


import json
from datetime import datetime, date
from django.http import JsonResponse
from django.db import IntegrityError
from django.utils import timezone
from decimal import Decimal, InvalidOperation
from .services import (
    process_loan_repayment,
    process_deposit_account,
    safe_decimal,
    get_deposit_entries,
    set_deposit_entries,
    ACCUMULATIVE_TYPES,
)


@transaction.atomic
def submit_new_table(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Invalid request'}, status=405)

    gen_no        = request.POST.get('gen_no', '').strip()
    loan_type     = request.POST.get('Loan Type', '').strip()
    amount        = request.POST.get('Amount')
    cash          = request.POST.get('Cash')
    online        = request.POST.get('Online')
    bank1         = request.POST.get('Bank1')
    bank2         = request.POST.get('Bank2')
    adj           = request.POST.get('Adj')
    opening_bal   = request.POST.get('opening_balance')
    loan_date_str = request.POST.get('date')
    ref           = request.POST.get('ref', '').strip()

    if not gen_no or not loan_type or not amount:
        return JsonResponse({'status': 'error', 'message': 'Required fields are missing.'}, status=400)

    user = User.objects.filter(code=gen_no).first()
    if not user:
        return JsonResponse({'status': 'error', 'message': 'User not found.'}, status=404)

    def to_decimal(val):
        try:
            cleaned = str(val).strip()
            if not cleaned or cleaned == '-':
                return Decimal('0')
            return Decimal(cleaned)
        except Exception:
            return Decimal('0')

    amt           = to_decimal(amount)
    cash_d        = to_decimal(cash)
    online_d      = to_decimal(online)
    bank1_d       = to_decimal(bank1)
    bank2_d       = to_decimal(bank2)
    adj_d         = to_decimal(adj)
    opening_bal_d = to_decimal(opening_bal)

    # Parse deposit date
    deposit_date  = date.today()
    loan_datetime = timezone.now()
    if loan_date_str:
        try:
            deposit_date  = date.fromisoformat(loan_date_str)
            loan_datetime = datetime.strptime(loan_date_str, "%Y-%m-%d")
        except ValueError:
            pass

    if ref and Loan.objects.filter(code=ref).exists():
        return JsonResponse({
            'status': 'error',
            'message': f'Reference "{ref}" already exists.'
        }, status=400)

    # ── Build deposit entry with full payment breakdown ────────────────────────
    def build_deposit_entry():
        entry = {
            'date':      deposit_date.isoformat(),
            'amount':    str(amt),
            'breakdown': {}
        }
        if cash_d        > 0: entry['breakdown']['cash']            = str(cash_d)
        if online_d      > 0: entry['breakdown']['online']          = str(online_d)
        if bank1_d       > 0: entry['breakdown']['bank1']           = str(bank1_d)
        if bank2_d       > 0: entry['breakdown']['bank2']           = str(bank2_d)
        if adj_d         > 0: entry['breakdown']['adj']             = str(adj_d)
        if opening_bal_d > 0: entry['breakdown']['opening_balance'] = str(opening_bal_d)
        return entry

    # ── Accumulative types: update existing loan, never create a new one ──────
    if loan_type in ACCUMULATIVE_TYPES:
        existing_loan = Loan.objects.filter(
            gen_no=gen_no,
            type_of_loan=loan_type,
            loan_status='Active'
        ).order_by('created_at', 'id').first()

        if existing_loan:
            entries = get_deposit_entries(existing_loan)
            entries.append(build_deposit_entry())
            set_deposit_entries(existing_loan, entries)
            existing_loan.amount = safe_decimal(existing_loan.amount) + amt
            existing_loan.save()

            process_deposit_account(gen_no, loan_type)
            return JsonResponse({'status': 'success', 'message': 'Deposit added to existing account'})

        # No existing loan → fall through and create the first one below

    # ── Standard loan OR first accumulative deposit ───────────────────────────
    loan_data = {
        'gen_no':          gen_no,
        'name':            user.name,
        'amount':          amt,
        'cash':            str(cash_d),
        'online':          online,
        'bank1':           str(bank1_d),
        'bank2':           str(bank2_d),
        'adj':             str(adj_d),
        'opening_balance': opening_bal_d,
        'type_of_loan':    loan_type,
    }

    form = LoanForm(loan_data)
    if not form.is_valid():
        return JsonResponse({'status': 'error', 'message': 'Form invalid'}, status=400)

    loan = form.save(commit=False)

    if ref:
        loan.code = ref

    loan.created_at = loan_datetime
    loan.interest   = Decimal('0')

    # For first accumulative deposit, initialise source with this deposit
    if loan_type in ACCUMULATIVE_TYPES:
        loan.source = json.dumps([build_deposit_entry()])

    try:
        loan.save()
    except IntegrityError as e:
        if 'unique' in str(e).lower() or 'duplicate' in str(e).lower():
            return JsonResponse({
                'status': 'error',
                'message': f'Reference "{ref}" was just taken. Try a different one.'
            }, status=409)
        raise

    if loan_type in ACCUMULATIVE_TYPES:
        process_deposit_account(gen_no, loan_type)

    send_loan_email(user.Email)
    return JsonResponse({'status': 'success', 'message': 'New loan created'})






import json
from decimal import Decimal, InvalidOperation
from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse
from .models import Loan, LoanRepayment

REPORT_LOAN_TYPES    = ['MTL LOAN', 'FDL LOAN', 'KVP/NSC LOAN']
REPORT_DEPOSIT_TYPES = ['FIXED DEPOSITS', 'THRIFT FUNDS', 'WELFARE COLLECTIONS']
REPORT_OTHER_TYPES   = ['ADMISSION FEES', 'OTHER RECEIPTS', 'CASH WITHDRAWALS']
REPORT_ALL_TYPES     = REPORT_LOAN_TYPES + REPORT_DEPOSIT_TYPES + REPORT_OTHER_TYPES

EXPAND_SOURCE_TYPES  = ['THRIFT FUNDS', 'WELFARE COLLECTIONS']


def rpt_normalize(t):
    return t.strip().upper().replace('_', ' ')


def rpt_safe_decimal(value):
    try:
        return Decimal(str(value or '0').strip() or '0')
    except Exception:
        return Decimal('0')


def rpt_fmt(dt):
    if not dt:
        return ""
    return str(dt)[:19]


def rpt_get_loan_type(obj):
    if hasattr(obj, 'loan') and obj.loan:
        return rpt_normalize(getattr(obj.loan, 'type_of_loan', ''))
    return rpt_normalize(getattr(obj, 'type_of_loan', ''))


def rpt_cash_book_swap():
    """
    Returns (payments_list, receipts_list) mirroring cash_book swap logic.
    Prefixed rpt_ to avoid collision with the cash_book view helpers.
    """
    SWAP_TYPES = ['FIXED DEPOSITS', 'THRIFT FUNDS', 'WELFARE COLLECTIONS']

    transactions = list(
        LoanRepayment.objects.select_related('loan').order_by('-created_at', '-id')
    )
    payments = list(
        Loan.objects.all().order_by('-created_at', '-id')
    )

    for entry in CashEntry.objects.all().order_by('-datetime'):
        raw = Decimal(entry.amount)
        ab  = abs(raw)
        t   = entry.type_of_cash
        cb  = type('RptCB', (), {
            'amount':          ab,
            'cash':            ab if t == "Cash"            else Decimal('0'),
            'bank1':           ab if t == "Bank1"           else Decimal('0'),
            'bank2':           ab if t == "Bank2"           else Decimal('0'),
            'adj':             ab if t == "Adjustment"      else Decimal('0'),
            'opening_balance': ab if t == "opening balance" else Decimal('0'),
            'type_of_loan':    entry.type_of_loan,
            'loan':            type('RptL', (), {
                                   'id':           entry.code,
                                   'type_of_loan': entry.type_of_loan,
                               })(),
            'code':            entry.code,
            'created_at':      entry.datetime,
            'is_negative':     raw < 0,
        })()

        if cb.is_negative:
            payments.append(cb)
        elif t in SWAP_TYPES:
            payments.append(cb)
        else:
            transactions.append(cb)

    new_t, new_p = [], []
    for item in transactions:
        lt = getattr(item.loan, 'type_of_loan', None) if hasattr(item, 'loan') else None
        (new_p if lt in SWAP_TYPES else new_t).append(item)
    for item in payments:
        lt = (getattr(item.loan, 'type_of_loan', None)
              if hasattr(item, 'loan')
              else getattr(item, 'type_of_loan', None))
        (new_t if lt in SWAP_TYPES else new_p).append(item)

    transactions, payments = new_t, new_p
    transactions.extend(OtherCashTransaction.objects.filter(transaction_type='RECEIPT'))
    payments.extend(OtherCashTransaction.objects.filter(transaction_type='PAYMENT'))

    return payments, transactions   # (payments, receipts)


def rpt_expand_receipts(receipts, selected_type):
    """
    For THRIFT FUNDS and WELFARE COLLECTIONS, replace each Loan object
    in the receipts list with its individual source JSON entries,
    exactly like the cash_book view's SourceEntry expansion.
    """
    if selected_type not in EXPAND_SOURCE_TYPES:
        return receipts

    expanded = []
    for item in receipts:
        if isinstance(item, Loan) and getattr(item, 'source', None):
            try:
                entries = json.loads(item.source)
                for entry in entries:
                    breakdown = entry.get('breakdown', {})

                    # Build a lightweight dict mimicking what the row builder expects
                    class ExpandedRow:
                        pass

                    row = ExpandedRow()
                    row.loan        = item
                    row.gen_no      = item.gen_no
                    row.name        = item.name
                    row.code        = item.code or str(item.id)
                    row.type_of_loan = item.type_of_loan
                    row.cash           = breakdown.get('cash',            '0')
                    row.bank1          = breakdown.get('bank1',           '0')
                    row.bank2          = breakdown.get('bank2',           '0')
                    row.adj            = breakdown.get('adj',             '0')
                    row.opening_balance = breakdown.get('opening_balance','0')
                    row.amount         = entry.get('amount', '0')

                    # Parse date
                    date_str = entry.get('date', '')
                    try:
                        from datetime import datetime
                        from django.utils import timezone
                        naive_dt    = datetime.strptime(date_str, '%Y-%m-%d')
                        row.created_at = timezone.make_aware(naive_dt)
                    except Exception:
                        row.created_at = item.created_at

                    expanded.append(row)
                continue  # skip the original Loan row
            except Exception:
                pass
        expanded.append(item)

    return expanded


# ── Main report list view ─────────────────────────────────────────────────────
def reports_list_view(request):
    report_type = rpt_normalize(request.GET.get('type', ''))
    view_mode   = request.GET.get('view', 'all')

    type_map = {rpt_normalize(t): t for t in REPORT_ALL_TYPES}

    if report_type not in type_map:
        return render(request, 'reports_list.html', {
            'error': f"Unknown report type: {report_type}"
        })

    selected_type = type_map[report_type]
    is_deposit    = selected_type in REPORT_DEPOSIT_TYPES
    rows = []

    payments, receipts = rpt_cash_book_swap()

    # ── PAYMENTS VIEW ─────────────────────────────────────────────────────────
    if view_mode == 'payments':
        filtered = [p for p in payments if rpt_get_loan_type(p) == report_type]
        for p in filtered:
            ln = p.loan if hasattr(p, 'loan') and p.loan else None
            rows.append({
                'loan_id':         ln.id     if ln else getattr(p, 'id',     '-'),
                'gen_no':          ln.gen_no if ln else getattr(p, 'gen_no', '-'),
                'name':            ln.name   if ln else getattr(p, 'name',   '-'),
                'ref':             ln.code   if ln else getattr(p, 'code',   '-'),
                'cash':            rpt_safe_decimal(getattr(p, 'cash',            0)),
                'opening_balance': rpt_safe_decimal(getattr(p, 'opening_balance', 0)),
                'bank1':           rpt_safe_decimal(getattr(p, 'bank1',           0)),
                'bank2':           rpt_safe_decimal(getattr(p, 'bank2',           0)),
                'adjustment':      rpt_safe_decimal(getattr(p, 'adj',             0)),
                'created_at':      rpt_fmt(getattr(p, 'created_at', None)),
            })

    # ── RECEIPTS VIEW ─────────────────────────────────────────────────────────
    elif view_mode == 'receipts':
        filtered = [r for r in receipts if rpt_get_loan_type(r) == report_type]

        # Expand source entries for THRIFT / WELFARE
        filtered = rpt_expand_receipts(filtered, selected_type)

        for r in filtered:
            ln = r.loan if hasattr(r, 'loan') and r.loan else None
            rows.append({
                'loan_id':         ln.id     if ln else getattr(r, 'id',     '-'),
                'gen_no':          getattr(r, 'gen_no', ln.gen_no if ln else '-'),
                'name':            getattr(r, 'name',   ln.name   if ln else '-'),
                'ref':             getattr(r, 'code',   ln.code   if ln else '-'),
                'cash':            rpt_safe_decimal(getattr(r, 'cash',            0)),
                'opening_balance': rpt_safe_decimal(getattr(r, 'opening_balance', 0)),
                'bank1':           rpt_safe_decimal(getattr(r, 'bank1',           0)),
                'bank2':           rpt_safe_decimal(getattr(r, 'bank2',           0)),
                'adjustment':      rpt_safe_decimal(getattr(r, 'adj',             0)),
                'created_at':      rpt_fmt(getattr(r, 'created_at', None)),
            })

    # ── DEFAULT VIEW — one row per Loan ───────────────────────────────────────
    else:
        for loan in Loan.objects.filter(type_of_loan=selected_type).order_by('gen_no', 'id'):
            if selected_type in REPORT_OTHER_TYPES:
                rows.append({
                    'loan_id':    loan.id,
                    'gen_no':     loan.gen_no,
                    'name':       loan.name,
                    'ref':        loan.code,
                    'balance':    rpt_safe_decimal(getattr(loan, 'amount',   0)),
                    'interest':   None,
                    'created_at': rpt_fmt(getattr(loan, 'created_at', None)),
                })
            else:
                rows.append({
                    'loan_id':    loan.id,
                    'gen_no':     loan.gen_no,
                    'name':       loan.name,
                    'ref':        loan.code,
                    'balance':    rpt_safe_decimal(getattr(loan, 'balance',  0)),
                    'interest':   rpt_safe_decimal(getattr(loan, 'interest', 0)),
                    'created_at': rpt_fmt(getattr(loan, 'created_at', None)),
                })

    return render(request, 'reports_list.html', {
        'report_type':        selected_type,
        'rows':               rows,
        'is_loan_or_deposit': selected_type not in REPORT_OTHER_TYPES,
        'is_deposit':         is_deposit,
        'view_mode':          view_mode,
    })


# ── Per-loan transaction detail ───────────────────────────────────────────────
def loan_transactions_view(request, loan_id):
    loan       = get_object_or_404(Loan, id=loan_id)
    is_deposit = loan.type_of_loan in REPORT_DEPOSIT_TYPES

    receipts = []
    payments = []

    if is_deposit:
        # Expand source JSON → individual receipt rows
        try:
            source_entries = json.loads(loan.source or '[]')
        except Exception:
            source_entries = []

        for entry in source_entries:
            breakdown = entry.get('breakdown', {})
            receipts.append({
                'code':              loan.code or str(loan.id),
                'type_of_loan':      loan.type_of_loan,
                'total_payment':     entry.get('amount', '0'),
                'paid_to_interest':  '0',
                'paid_to_principal': entry.get('amount', '0'),
                'opening_balance':   breakdown.get('opening_balance', '0'),
                'cash':              breakdown.get('cash',  '0'),
                'bank1':             breakdown.get('bank1', '0'),
                'bank2':             breakdown.get('bank2', '0'),
                'adjustment':        breakdown.get('adj',   '0'),
                'created_at':        entry.get('date', ''),
            })

        # Repayments (withdrawals) → Payments panel
        for rep in LoanRepayment.objects.filter(loan=loan).order_by('created_at'):
            total = (
                rpt_safe_decimal(rep.cash)  +
                rpt_safe_decimal(rep.bank1) +
                rpt_safe_decimal(rep.bank2) +
                rpt_safe_decimal(getattr(rep, 'adj',             0)) +
                rpt_safe_decimal(getattr(rep, 'opening_balance', 0))
            )
            payments.append({
                'code':            getattr(rep, 'code', ''),
                'principal':       str(rpt_safe_decimal(rep.paid_to_principal)),
                'interest':        '0',
                'total':           str(total),
                'opening_balance': str(rpt_safe_decimal(getattr(rep, 'opening_balance', 0))),
                'cash':            str(rpt_safe_decimal(rep.cash)),
                'bank1':           str(rpt_safe_decimal(rep.bank1)),
                'bank2':           str(rpt_safe_decimal(rep.bank2)),
                'adjustment':      str(rpt_safe_decimal(getattr(rep, 'adj', 0))),
                'created_at':      rpt_fmt(rep.created_at),
            })

    else:
        # Standard loan: repayments → Receipts panel
        for rep in LoanRepayment.objects.filter(loan=loan).order_by('created_at'):
            total = (
                rpt_safe_decimal(rep.cash)  +
                rpt_safe_decimal(rep.bank1) +
                rpt_safe_decimal(rep.bank2) +
                rpt_safe_decimal(getattr(rep, 'adj',             0)) +
                rpt_safe_decimal(getattr(rep, 'opening_balance', 0))
            )
            receipts.append({
                'code':              getattr(rep, 'code', ''),
                'type_of_loan':      loan.type_of_loan,
                'total_payment':     str(total),
                'paid_to_interest':  str(rpt_safe_decimal(rep.paid_to_interest)),
                'paid_to_principal': str(rpt_safe_decimal(rep.paid_to_principal)),
                'opening_balance':   str(rpt_safe_decimal(getattr(rep, 'opening_balance', 0))),
                'cash':              str(rpt_safe_decimal(rep.cash)),
                'bank1':             str(rpt_safe_decimal(rep.bank1)),
                'bank2':             str(rpt_safe_decimal(rep.bank2)),
                'adjustment':        str(rpt_safe_decimal(getattr(rep, 'adj', 0))),
                'created_at':        rpt_fmt(rep.created_at),
            })

        # Original loan disbursement → Payments panel
        loan_total = (
            rpt_safe_decimal(loan.cash)  +
            rpt_safe_decimal(loan.bank1) +
            rpt_safe_decimal(loan.bank2) +
            rpt_safe_decimal(getattr(loan, 'adj',             0)) +
            rpt_safe_decimal(getattr(loan, 'opening_balance', 0))
        )
        payments.append({
            'code':            loan.code or str(loan.id),
            'principal':       str(rpt_safe_decimal(getattr(loan, 'amount',   0))),
            'interest':        str(rpt_safe_decimal(getattr(loan, 'interest',  0))),
            'total':           str(loan_total),
            'opening_balance': str(rpt_safe_decimal(getattr(loan, 'opening_balance', 0))),
            'cash':            str(rpt_safe_decimal(loan.cash)),
            'bank1':           str(rpt_safe_decimal(loan.bank1)),
            'bank2':           str(rpt_safe_decimal(loan.bank2)),
            'adjustment':      str(rpt_safe_decimal(getattr(loan, 'adj', 0))),
            'created_at':      rpt_fmt(loan.created_at),
        })

    return JsonResponse({
        'receipts':   receipts,
        'payments':   payments,
        'is_deposit': is_deposit,
    })





from decimal import Decimal
from django.shortcuts import render
from openpyxl import load_workbook
from .models import User, Loan, OtherCashTransaction


# ---------------- UTILITY FUNCTIONS ----------------
def clean(v):
    if v in [None, "", " "]:
        return ""
    return str(v).strip().strip("'")

def num(v):
    try:
        return Decimal(str(v).strip().strip("'")) if v not in [None, "", " "] else Decimal("0.00")
    except:
        return Decimal("0.00")

def normalize_gen_no(v):
    if v in [None, "", " "]:
        return ""
    val = str(v).strip().strip("'")
    if val.endswith(".0"):
        val = val[:-2]
    return val

def parse_headers(ws):
    return [
        str(c.value).strip().strip("'").lower().replace(" ", "_")
        for c in ws[1]
    ]


# ---------------- UPLOAD EXCEL ----------------
def upload_excel(request):
    inserted = {"Users": 0, "Loans": 0, "Deposits": 0, "Others": 0}
    updated  = {"Users": 0, "Loans": 0, "Deposits": 0, "Others": 0}
    errors   = []

    if request.method == "POST":
        file = request.FILES.get("excel_file")
        if not file:
            return render(request, "upload_excel.html", {"error": "No file selected"})

        wb = load_workbook(file, data_only=True)

        # ===================== USERS =====================
        # Columns : code | name | Mobile | Address
        # Rules   :
        #   - name is the ONLY mandatory field
        #   - code present → use as-is (update if exists, create with that code if not)
        #   - code missing → signal auto-generates on save
        if "Users" in wb.sheetnames:
            ws      = wb["Users"]
            headers = parse_headers(ws)

            for r, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
                if not any(row):
                    continue

                data    = dict(zip(headers, row))
                name    = clean(data.get("name"))
                code    = normalize_gen_no(data.get("code"))
                mobile  = clean(data.get("mobile"))
                address = clean(data.get("address"))

                if not name:
                    errors.append(f"Users row {r}: Name is required")
                    continue

                try:
                    if code:
                        # Code provided → use as-is
                        user = User.objects.filter(code=code).first()
                        if user:
                            user.name    = name
                            user.Mobile  = mobile
                            user.Address = address
                            user.save(update_fields=["name", "Mobile", "Address"])
                            updated["Users"] += 1
                        else:
                            User.objects.create(
                                code=code,
                                name=name,
                                Mobile=mobile,
                                Address=address,
                            )
                            inserted["Users"] += 1
                    else:
                        # No code → lookup by name; create if not found (signal generates CN####)
                        user = User.objects.filter(name__iexact=name).order_by("id").first()
                        if user:
                            user.Mobile  = mobile
                            user.Address = address
                            user.save(update_fields=["Mobile", "Address"])
                            updated["Users"] += 1
                        else:
                            User.objects.create(
                                name=name,
                                Mobile=mobile,
                                Address=address,
                            )
                            inserted["Users"] += 1

                except Exception as e:
                    errors.append(f"Users row {r}: {e}")

        # ===================== LOANS =====================
        # Columns : created_at | gen_no | name | code | type_of_loan | balance | interest
        # Rules   :
        #   - name is mandatory
        #   - gen_no present  → use as-is on loan record
        #   - gen_no missing  → look up user by name; create user if not found (signal → CN####)
        #   - loan code present  → update_or_create by that code
        #   - loan code missing  → create new (Loan.save() generates prefix code)
        LOAN_TYPES = {"MTL LOAN", "FDL LOAN", "KVP/NSC LOAN"}

        if "Loans" in wb.sheetnames:
            ws      = wb["Loans"]
            headers = parse_headers(ws)

            for r, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
                if not any(row):
                    continue

                data         = dict(zip(headers, row))
                name         = clean(data.get("name"))
                gen_no       = normalize_gen_no(data.get("gen_no"))
                code         = normalize_gen_no(data.get("code"))
                type_of_loan = clean(data.get("type_of_loan")).upper()
                balance      = num(data.get("balance"))
                interest     = num(data.get("interest"))

                if not name:
                    errors.append(f"Loans row {r}: Name is required")
                    continue

                if not type_of_loan:
                    errors.append(f"Loans row {r}: type_of_loan is required")
                    continue

                if type_of_loan not in LOAN_TYPES:
                    errors.append(f"Loans row {r}: Invalid loan type '{type_of_loan}'")
                    continue

                try:
                    # ---- Resolve gen_no / user ----
                    if gen_no:
                        # gen_no given → use as-is; ensure user exists
                        user = User.objects.filter(code=gen_no).first()
                        if not user:
                            user = User.objects.create(name=name, Mobile="", Address="")
                            # signal fires → user.code = CN####
                            # but gen_no was explicitly provided, so keep it as given
                    else:
                        # No gen_no → derive from user
                        user = User.objects.filter(name__iexact=name).order_by("id").first()
                        if not user:
                            user = User.objects.create(name=name, Mobile="", Address="")
                        user.refresh_from_db()   # ensure signal-generated code is loaded
                        gen_no = user.code

                    payload = {
                        "gen_no":       gen_no,
                        "name":         name,
                        "type_of_loan": type_of_loan,
                        "amount":       balance,   # amount is required; use balance as amount
                        "opening_balance":  balance,
                        "interest":     interest,
                        "loan_status":  "Active",
                        "source":       "-",
                        "is_opening_entry": True,
                    }

                    if code:
                        # Update existing loan by code
                        loan, created = Loan.objects.update_or_create(
                            code=code, defaults=payload
                        )
                    else:
                        # Create new → Loan.save() generates prefix code (MTL####, FDL####, etc.)
                        loan    = Loan.objects.create(**payload)
                        created = True

                    inserted["Loans"] += int(created)
                    updated["Loans"]  += int(not created)

                except Exception as e:
                    errors.append(f"Loans row {r}: {e}")

        # ===================== DEPOSITS =====================
        # Columns : created_at | gen_no | name | code | type_of_loan | balance | interest
        # Same gen_no / code logic as Loans; source hardcoded to RECEIPT
        DEPOSIT_TYPES = {"FIXED DEPOSITS", "THRIFT FUNDS", "WELFARE COLLECTIONS"}

        if "Deposits" in wb.sheetnames:
            ws      = wb["Deposits"]
            headers = parse_headers(ws)

            for r, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
                if not any(row):
                    continue

                data         = dict(zip(headers, row))
                name         = clean(data.get("name"))
                gen_no       = normalize_gen_no(data.get("gen_no"))
                code         = normalize_gen_no(data.get("code"))
                type_of_loan = clean(data.get("type_of_loan")).upper()
                balance      = num(data.get("balance"))
                interest     = num(data.get("interest"))

                if not name:
                    errors.append(f"Deposits row {r}: Name is required")
                    continue

                if not type_of_loan:
                    errors.append(f"Deposits row {r}: type_of_loan is required")
                    continue

                if type_of_loan not in DEPOSIT_TYPES:
                    errors.append(f"Deposits row {r}: Invalid deposit type '{type_of_loan}'")
                    continue

                try:
                    # ---- Resolve gen_no / user ----
                    if gen_no:
                        user = User.objects.filter(code=gen_no).first()
                        if not user:
                            user = User.objects.create(name=name, Mobile="", Address="")
                    else:
                        user = User.objects.filter(name__iexact=name).order_by("id").first()
                        if not user:
                            user = User.objects.create(name=name, Mobile="", Address="")
                        user.refresh_from_db()
                        gen_no = user.code

                    payload = {
                        "gen_no":       gen_no,
                        "name":         name,
                        "type_of_loan": type_of_loan,
                        "amount":       balance,   # amount is required field
                        "opening_balance":  balance,
                        "interest":     interest,
                        "source":       "RECEIPT",
                        "loan_status":  "Active",
                        "is_opening_entry": True,
                    }

                    if code:
                        _, created = Loan.objects.update_or_create(
                            code=code, defaults=payload
                        )
                    else:
                        Loan.objects.create(**payload)
                        created = True

                    inserted["Deposits"] += int(created)
                    updated["Deposits"]  += int(not created)

                except Exception as e:
                    errors.append(f"Deposits row {r}: {e}")

        # ===================== OTHERS =====================
        # Columns : transaction_type | gen_no | name | code | type_of_loan | cash | bank1 | bank2
        # Rules   :
        #   - name is mandatory
        #   - transaction_type must be RECEIPT or PAYMENT
        #   - gen_no / code same logic as above
        if "Others" in wb.sheetnames:
            ws      = wb["Others"]
            headers = parse_headers(ws)

            for r, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
                if not any(row):
                    continue

                first_cell = str(row[0]).strip().upper()
                if first_cell in ["OTHERS", "NAME"]:
                    continue

                data             = dict(zip(headers, row))
                name             = clean(data.get("name"))
                transaction_type = clean(data.get("transaction_type")).upper()
                type_of_loan     = clean(data.get("type_of_loan"))
                gen_no           = normalize_gen_no(data.get("gen_no"))
                code             = normalize_gen_no(data.get("code"))
                cash             = num(data.get("cash"))
                bank1            = num(data.get("bank1"))
                bank2            = num(data.get("bank2"))

                if not name:
                    errors.append(f"Others row {r}: Name is required")
                    continue

                if transaction_type not in ["RECEIPT", "PAYMENT"]:
                    errors.append(f"Others row {r}: Invalid transaction type '{transaction_type}'")
                    continue

                try:
                    # ---- Resolve gen_no / user ----
                    if gen_no:
                        user = User.objects.filter(code=gen_no).first()
                        if not user:
                            user = User.objects.create(name=name, Mobile="", Address="")
                    else:
                        user = User.objects.filter(name__iexact=name).order_by("id").first()
                        if not user:
                            user = User.objects.create(name=name, Mobile="", Address="")
                        user.refresh_from_db()
                        gen_no = user.code

                    payload = {
                        "gen_no":           gen_no,
                        "name":             name,
                        "transaction_type": transaction_type,
                        "type_of_loan":     type_of_loan,
                        "cash":             cash,
                        "bank1":            bank1,
                        "bank2":            bank2,
                    }

                    if code:
                        obj, created = OtherCashTransaction.objects.update_or_create(
                            code=code, defaults=payload
                        )
                    else:
                        obj     = OtherCashTransaction.objects.create(**payload)
                        created = True

                    inserted["Others"] += int(created)
                    updated["Others"]  += int(not created)

                except Exception as e:
                    errors.append(f"Others row {r}: {e}")

        return render(request, "upload_excel.html", {
            "inserted": inserted,
            "updated":  updated,
            "errors":   errors,
        })

    return render(request, "upload_excel.html")


    # views.py

import io
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from django.http import HttpResponse


def download_sample_excel(request):
    wb = Workbook()

    # ─── COMMON STYLES ───
    def header_style(color):
        return {
            "font": Font(bold=True, color="FFFFFF", name="Arial", size=10),
            "fill": PatternFill("solid", start_color=color),
            "alignment": Alignment(horizontal="center", vertical="center"),
            "border": Border(
                left=Side(style="thin", color="CCCCCC"),
                right=Side(style="thin", color="CCCCCC"),
                top=Side(style="thin", color="CCCCCC"),
                bottom=Side(style="thin", color="CCCCCC"),
            )
        }

    def data_border():
        s = Side(style="thin", color="DDDDDD")
        return Border(left=s, right=s, top=s, bottom=s)

    def apply_header(ws, cols, color):
        s = header_style(color)
        for col in range(1, cols + 1):
            c = ws.cell(row=1, column=col)
            for attr, val in s.items():
                setattr(c, attr, val)
        ws.row_dimensions[1].height = 24

    def apply_data_rows(ws, start, end, ncols):
        alt = PatternFill("solid", start_color="F5F5F5")
        for r in range(start, end + 1):
            for col in range(1, ncols + 1):
                c = ws.cell(row=r, column=col)
                c.border = data_border()
                c.alignment = Alignment(horizontal="left", vertical="center")
                if r % 2 == 0:
                    c.fill = alt
            ws.row_dimensions[r].height = 18

    def rule_row(ws, row, text, ncols, color="FF0000"):
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=ncols)
        c = ws.cell(row=row, column=1)
        c.value = text
        c.font  = Font(italic=True, color=color, name="Arial", size=9)
        c.alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[row].height = 15

    def section_title(ws, row, text, ncols, bg="1F3864"):
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=ncols)
        c = ws.cell(row=row, column=1)
        c.value = text
        c.font  = Font(bold=True, color="FFFFFF", name="Arial", size=11)
        c.fill  = PatternFill("solid", start_color=bg)
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[row].height = 28

    def set_widths(ws, widths):
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w

    # ══════════════════════════════════════════════════════
    #  SHEET 0 – READ ME
    # ══════════════════════════════════════════════════════
    ws_info = wb.active
    ws_info.title = "READ ME"
    ws_info.sheet_properties.tabColor = "C00000"

    section_title(ws_info, 1, "BULK UPLOAD — INSTRUCTIONS & RULES", 3, "1F3864")

    rules = [
        ("", "", ""),
        ("SHEET", "COLUMN", "RULE"),
        ("", "", ""),
        ("USERS",    "name",             "✅ MANDATORY — row is skipped if empty"),
        ("USERS",    "code",             "Optional. If provided → used as-is (CN0001). If blank → system auto-generates (CN0001, CN0002 …)"),
        ("USERS",    "Mobile",           "Optional. Leave blank if unknown."),
        ("USERS",    "Address",          "Optional. Leave blank if unknown."),
        ("", "", ""),
        ("LOANS",    "name",             "✅ MANDATORY — row is skipped if empty"),
        ("LOANS",    "type_of_loan",     "✅ MANDATORY — must be exactly one of:  MTL LOAN  |  FDL LOAN  |  KVP/NSC LOAN"),
        ("LOANS",    "gen_no",           "Optional. If provided → used as-is on the loan. If blank → looked up / created from name."),
        ("LOANS",    "code",             "Optional. If provided → updates that existing loan. If blank → new loan created (MTL0001, FDL0001 …)"),
        ("LOANS",    "balance",          "Optional. Inserted as opening_balance on the loan record."),
        ("LOANS",    "interest",         "Optional. Interest accrued."),
        ("LOANS",    "created_at",       "Optional. Date of loan (YYYY-MM-DD). Leave blank to use today."),
        ("", "", ""),
        ("DEPOSITS", "name",             "✅ MANDATORY — row is skipped if empty"),
        ("DEPOSITS", "type_of_loan",     "✅ MANDATORY — must be exactly one of:  FIXED DEPOSITS  |  THRIFT FUNDS  |  WELFARE COLLECTIONS"),
        ("DEPOSITS", "gen_no",           "Same rule as Loans gen_no above."),
        ("DEPOSITS", "code",             "Same rule as Loans code above. Auto-prefix: FD####, TF####, WC####"),
        ("DEPOSITS", "balance",          "Optional. Inserted as opening_balance."),
        ("DEPOSITS", "interest",         "Optional."),
        ("", "", ""),
        ("OTHERS",   "name",             "✅ MANDATORY"),
        ("OTHERS",   "transaction_type", "✅ MANDATORY — must be exactly:  RECEIPT  or  PAYMENT"),
        ("OTHERS",   "type_of_loan",     "Optional. Description of the transaction."),
        ("OTHERS",   "gen_no",           "Same rule as Loans gen_no above."),
        ("OTHERS",   "code",             "Same rule as Loans code above. Auto-prefix: RC####, PM####"),
        ("OTHERS",   "cash",             "Optional. Cash amount."),
        ("OTHERS",   "bank1",            "Optional. Bank 1 amount."),
        ("OTHERS",   "bank2",            "Optional. Bank 2 amount."),
        ("", "", ""),
        ("⚠️ GENERAL", "—", "Do NOT rename sheet tabs. Sheets must be named:  Users  |  Loans  |  Deposits  |  Others"),
        ("⚠️ GENERAL", "—", "Do NOT add extra columns. Extra columns are ignored."),
        ("⚠️ GENERAL", "—", "Do NOT change header row text. Headers must match exactly (case-insensitive)."),
        ("⚠️ GENERAL", "—", "Rows with no data are automatically skipped."),
    ]

    hrow = 4
    for col, label in enumerate(["SHEET", "COLUMN", "RULE"], start=1):
        c = ws_info.cell(hrow, col, label)
        c.fill      = PatternFill("solid", start_color="2F5496")
        c.font      = Font(bold=True, color="FFFFFF", name="Arial", size=10)
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border    = data_border()
    ws_info.row_dimensions[hrow].height = 22

    sheet_colors = {
        "USERS": "C6EFCE", "LOANS": "DDEBF7",
        "DEPOSITS": "FFF2CC", "OTHERS": "FCE4D6",
        "⚠️ GENERAL": "FFE0E0", "": "FFFFFF",
    }
    text_colors = {
        "USERS": "375623", "LOANS": "1F3864",
        "DEPOSITS": "7F6000", "OTHERS": "843C0C",
        "⚠️ GENERAL": "C00000", "": "000000",
    }

    for i, (sheet, col, rule) in enumerate(rules, start=hrow + 1):
        bg  = sheet_colors.get(sheet, "FFFFFF")
        txt = text_colors.get(sheet, "000000")
        for j, val in enumerate([sheet, col, rule], start=1):
            c = ws_info.cell(i, j, val)
            c.fill      = PatternFill("solid", start_color=bg)
            c.font      = Font(color=txt, name="Arial", size=9, bold=(j == 1 and sheet != ""))
            c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c.border    = data_border()
        ws_info.row_dimensions[i].height = 30

    ws_info.column_dimensions["A"].width = 16
    ws_info.column_dimensions["B"].width = 20
    ws_info.column_dimensions["C"].width = 80
    ws_info.freeze_panes = "A5"

    # ══════════════════════════════════════════════════════
    #  SHEET 1 – Users
    # ══════════════════════════════════════════════════════
    ws_u = wb.create_sheet("Users")
    ws_u.sheet_properties.tabColor = "375623"
    ws_u.append(["code", "name", "Mobile", "Address"])
    apply_header(ws_u, 4, "375623")

    users = [
        ("CN0001", "Ravi Kumar",   "9876543210", "Hyderabad"),
        ("CN0002", "Anita Sharma", "9123456780", "Mumbai"),
        ("",       "Suresh Babu",  "9988776655", "Chennai"),
        ("",       "Priya Nair",   "",           "Bangalore"),
        ("",       "Mohan Das",    "",           ""),
    ]
    for row in users: ws_u.append(list(row))
    apply_data_rows(ws_u, 2, len(users) + 1, 4)

    nr = len(users) + 3
    rule_row(ws_u, nr,   "★ RULES :", 4, "1F3864")
    rule_row(ws_u, nr+1, "  • name is the ONLY mandatory field.", 4)
    rule_row(ws_u, nr+2, "  • code provided (e.g. CN0001) → used as-is. If that code exists → update. If not → create with that code.", 4)
    rule_row(ws_u, nr+3, "  • code blank → system auto-generates next available CN#### code.", 4)
    rule_row(ws_u, nr+4, "  • Mobile & Address are optional.", 4)
    set_widths(ws_u, [14, 24, 16, 30])
    ws_u.freeze_panes = "A2"

    # ══════════════════════════════════════════════════════
    #  SHEET 2 – Loans
    # ══════════════════════════════════════════════════════
    ws_l = wb.create_sheet("Loans")
    ws_l.sheet_properties.tabColor = "1F3864"
    ws_l.append(["created_at", "gen_no", "name", "code", "type_of_loan", "balance", "interest"])
    apply_header(ws_l, 7, "1F3864")

    loans = [
        ("2024-01-10", "CN0001", "Ravi Kumar",   "MTL0001", "MTL LOAN",     50000, 2500),
        ("2024-02-15", "CN0002", "Anita Sharma", "",        "FDL LOAN",     75000, 3750),
        ("",           "",       "Suresh Babu",  "",        "KVP/NSC LOAN", 30000, 1500),
        ("2024-03-20", "",       "Priya Nair",   "FDL0004", "FDL LOAN",     20000,  800),
        ("",           "",       "New Member",   "",        "MTL LOAN",     10000,  500),
    ]
    for row in loans: ws_l.append(list(row))
    apply_data_rows(ws_l, 2, len(loans) + 1, 7)

    nr = len(loans) + 3
    rule_row(ws_l, nr,   "★ RULES :", 7, "1F3864")
    rule_row(ws_l, nr+1, "  • name and type_of_loan are MANDATORY.", 7)
    rule_row(ws_l, nr+2, "  • type_of_loan must be exactly:  MTL LOAN  |  FDL LOAN  |  KVP/NSC LOAN", 7, "C00000")
    rule_row(ws_l, nr+3, "  • gen_no provided → used as-is.  gen_no blank → derived from user lookup by name.", 7)
    rule_row(ws_l, nr+4, "  • code provided → updates existing loan.  code blank → new loan created. Auto-prefix: MTL####, FDL####, KVP####", 7)
    rule_row(ws_l, nr+5, "  • balance is stored as opening_balance on the record.", 7)
    set_widths(ws_l, [14, 12, 24, 12, 18, 12, 12])
    ws_l.freeze_panes = "A2"

    # ══════════════════════════════════════════════════════
    #  SHEET 3 – Deposits
    # ══════════════════════════════════════════════════════
    ws_d = wb.create_sheet("Deposits")
    ws_d.sheet_properties.tabColor = "7F6000"
    ws_d.append(["created_at", "gen_no", "name", "code", "type_of_loan", "balance", "interest"])
    apply_header(ws_d, 7, "7F6000")

    deposits = [
        ("2024-01-05", "CN0001", "Ravi Kumar",    "FD0001", "FIXED DEPOSITS",      100000, 7000),
        ("2024-02-10", "CN0002", "Anita Sharma",  "",       "THRIFT FUNDS",          20000, 1000),
        ("",           "",       "Suresh Babu",   "",       "WELFARE COLLECTIONS",    5000,  200),
        ("2024-03-01", "",       "Priya Nair",    "FD0004", "FIXED DEPOSITS",         80000, 5600),
        ("",           "",       "New Depositor", "",       "THRIFT FUNDS",           15000,  750),
    ]
    for row in deposits: ws_d.append(list(row))
    apply_data_rows(ws_d, 2, len(deposits) + 1, 7)

    nr = len(deposits) + 3
    rule_row(ws_d, nr,   "★ RULES :", 7, "1F3864")
    rule_row(ws_d, nr+1, "  • name and type_of_loan are MANDATORY.", 7)
    rule_row(ws_d, nr+2, "  • type_of_loan must be exactly:  FIXED DEPOSITS  |  THRIFT FUNDS  |  WELFARE COLLECTIONS", 7, "C00000")
    rule_row(ws_d, nr+3, "  • gen_no / code logic identical to Loans sheet.", 7)
    rule_row(ws_d, nr+4, "  • balance is stored as opening_balance on the record.", 7)
    rule_row(ws_d, nr+5, "  • source is automatically set to RECEIPT — do not add a source column.", 7)
    set_widths(ws_d, [14, 12, 24, 12, 24, 12, 12])
    ws_d.freeze_panes = "A2"

    # ══════════════════════════════════════════════════════
    #  SHEET 4 – Others
    # ══════════════════════════════════════════════════════
    ws_o = wb.create_sheet("Others")
    ws_o.sheet_properties.tabColor = "843C0C"
    ws_o.append(["transaction_type", "gen_no", "name", "code", "type_of_loan", "cash", "bank1", "bank2"])
    apply_header(ws_o, 8, "843C0C")

    others = [
        ("RECEIPT", "CN0001", "Ravi Kumar",   "RC0001", "ADMISSION FEES",   500,  0,    0),
        ("PAYMENT", "CN0002", "Anita Sharma", "",       "SALARY PAID",      0,    5000, 0),
        ("RECEIPT", "",       "Suresh Babu",  "",       "OTHER RECEIPTS",   200,  300,  0),
        ("PAYMENT", "",       "Priya Nair",   "PM0004", "OFFICE EXPENSES",  0,    0,    1500),
        ("RECEIPT", "",       "New Person",   "",       "OTHER RECEIPTS",   1000, 0,    0),
    ]
    for row in others: ws_o.append(list(row))
    apply_data_rows(ws_o, 2, len(others) + 1, 8)

    nr = len(others) + 3
    rule_row(ws_o, nr,   "★ RULES :", 8, "1F3864")
    rule_row(ws_o, nr+1, "  • name and transaction_type are MANDATORY.", 8)
    rule_row(ws_o, nr+2, "  • transaction_type must be exactly:  RECEIPT  or  PAYMENT", 8, "C00000")
    rule_row(ws_o, nr+3, "  • gen_no / code same logic as Loans. Auto-prefix: RC#### for Receipt, PM#### for Payment.", 8)
    rule_row(ws_o, nr+4, "  • amount is auto-calculated as cash + bank1 + bank2 — do not add an amount column.", 8)
    set_widths(ws_o, [18, 12, 24, 12, 22, 10, 10, 10])
    ws_o.freeze_panes = "A2"

    # ── Stream as download ──
    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)

    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = 'attachment; filename="bulk_upload_template.xlsx"'
    return response