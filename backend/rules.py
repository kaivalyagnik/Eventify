import calendar
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc
MAX_MONEY = Decimal('9999999999.99')
RULES = {'conference': (3, 6, 0), 'music': (1, 2, 0), 'sports': (1, 2, 0), 'seminar': (0, 1, 14), 'workshop': (0, 1, 21)}
POLICY = 'EVENTIFY-REFUND-1'
PAYMENT_METHODS = {'upi': 'UPI', 'card': 'Debit/Credit Card'}

class Problem(Exception):
    def __init__(self, message, status=400):
        self.message, self.status = message, status
        super().__init__(message)

def require(condition, message, status=400):
    if not condition:
        raise Problem(message, status)

def now():
    return datetime.now(UTC).replace(tzinfo=None)

def date_value(value):
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        require(dt.tzinfo is not None, 'Send dates with their timezone.')
        return dt.astimezone(UTC).replace(tzinfo=None)
    except (ValueError, TypeError):
        raise Problem('Enter a valid date and time.')

def money(value, minimum=Decimal('0')):
    try:
        result = Decimal(str(value))
        require(result.is_finite() and minimum <= result <= MAX_MONEY and result.as_tuple().exponent >= -2,
                'Enter an amount within 0–9,999,999,999.99 with at most two decimal places.')
        return result.quantize(Decimal('.01'))
    except InvalidOperation:
        raise Problem('Enter a valid amount.')

def integer(value, low=1, high=9999999999):
    require(not isinstance(value, bool), 'Enter a whole number.')
    try:
        number = Decimal(str(value))
        require(number.is_finite() and number == number.to_integral_value() and low <= number <= high, 'Whole number outside allowed range.')
        return int(number)
    except InvalidOperation:
        raise Problem('Enter a whole number.')

def text(value, size, required=True):
    result = str(value or '').strip()
    require((bool(result) or not required) and len(result.encode('utf-8')) <= size, f'Enter text within {size} bytes.')
    return result or None

def birth_date(value, today=None):
    if value is None or value == '':
        return None
    require(isinstance(value,str), 'Enter a valid date of birth.')
    try:
        born = datetime.strptime(value, '%Y-%m-%d').date()
    except ValueError:
        raise Problem('Enter a valid date of birth.')
    today = today or datetime.now(IST).date()
    age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    require(born >= datetime(1900,1,1).date(), 'Date of birth must be on or after 01/01/1900.')
    require(age >= 18, 'You must be at least 18 years old.')
    return datetime.combine(born, datetime.min.time())

def shift_months(value, months):
    number = value.year * 12 + value.month - 1 + months
    year, month = divmod(number, 12)
    month += 1
    return value.replace(year=year, month=month, day=min(value.day, calendar.monthrange(year, month)[1]))

def schedule(category, start, end, opens=None, clock=None, existing=False):
    clock = clock or now()
    key = next((name for name in RULES if name in category.lower()), None)
    require(key, 'Choose Conferences, Music, Sports, Seminars or Workshops.')
    months, ideal, days = RULES[key]
    latest = shift_months(start, -months) if months else start - timedelta(days=days)
    default = max(shift_months(start, -ideal), (clock + timedelta(minutes=1)).replace(second=0, microsecond=0))
    opening = opens or default
    closing = start - timedelta(hours=24)
    require(start > clock and end > start, 'Event must start in the future and end after it starts.')
    require((existing or clock <= opening) and opening <= latest and opening < closing, 'Event starts too soon for the required booking window.')
    return opening, closing

def refund_rate(start, requested):
    seconds = (start - requested).total_seconds()
    return 100 if seconds >= 7*86400 else 75 if seconds >= 3*86400 else 50 if seconds >= 86400 else 0

def refund_amount(paid, rate):
    return (Decimal(paid) * rate / 100).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)

def allocate(total, prices):
    cents = int(money(total)*100)
    weights = [int(money(p)*100) for p in prices]
    denominator = sum(weights)
    result, previous, cumulative = [], 0, 0
    for index, weight in enumerate(weights):
        cumulative += weight
        target = cents if index == len(weights)-1 else (int((Decimal(cents)*cumulative/denominator).quantize(Decimal('1'), rounding=ROUND_HALF_UP)) if denominator else 0)
        result.append(Decimal(target-previous)/100)
        previous = target
    return result
