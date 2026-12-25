# DreamStay Hotel & Resort — Completed Management System

A full-stack Django hotel booking & management web application suitable for a BCA final-year project.

## Key Features Included

### 1. Restored Floating AI Assistant ("Need Help?")
- Positioned at the bottom-right corner across all website pages.
- Luxury navy & gold expandable chat window with close button, quick-topic chips, message input, and Send button.
- Works immediately out of the box via a **live database-backed hotel FAQ engine**, plus optional **OpenAI API** (`OPENAI_API_KEY`) and **local Ollama** (`OLLAMA_ENABLED=1`) support.
- See `AI_ASSISTANT_SETUP.txt` for details.

### 2. Separate Role-Based Login System
- Clicking **Login** in the sidebar displays **Customer Login** and **Admin Login**.
- **Register** remains available for new customers (with duplicate username/email prevention and password validation).
- Customer accounts are completely isolated — customers can only see their own bookings, orders, refunds, notifications, and profile.
- **Admin Login** (`/admin-login/`) strictly allows authorized staff/superusers only; normal customer accounts are blocked.
- No hardcoded admin credentials exist in HTML or JavaScript.

### 3. Dedicated Admin Dashboard (`/admin-dashboard/`)
Only accessible to authorized administrators (`is_staff` / `is_superuser`). Includes:
- **Overview & Revenue Reports** (monthly bar chart, KPI cards, hotel snapshot)
- **Room Bookings & Assignment** (view customer location, confirm/reject, assign available room numbers with conflict checking, check-in, check-out)
- **Room Availability & Pricing** (toggle availability, update prices, add new rooms)
- **Food Order Management** (view customer's assigned room number, ordered items, update preparation/delivery & payment status)
- **Refunds & Cancellations** (approve/process with transaction reference or reject with reason)
- **Registered Customers** (view accounts, phone, saved location, booking/order counts)
- **Customer Reviews & Ratings** (view & moderate reviews)
- **Contact Messages** (read, mark read/unread, delete)
- **Transport Requests** (manage airport pickup/drop/van bookings)
- **Notifications Log** (history of alerts sent to guests)

### 4. End-to-End Workflows
- **Booking & Check-In**: Register/Login → Check Availability → Enter Details & Location → Payment → Admin Confirms & Assigns Room → Customer Sees Assigned Room & Notification → Customer Checks In.
- **Food Ordering**: Confirmed/Checked-in guest with assigned room → Add Dishes to Cart → Checkout (auto-linked to assigned room) → Payment → Admin Updates Kitchen/Delivery Status → Customer Tracks Live Status.
- **Cancellation & Refunds**: Cancel Pending/Confirmed booking → Paid bookings automatically create a `BookingRefund` request → Admin Approves/Rejects → Customer tracks live status on `/refund-status/<booking_id>/`.
- **Customer Location Storage**: Stored permanently in `Booking.location` in SQLite and displayed across booking confirmation, booking history, dashboard, cancellation, refund tracking, and Admin Dashboard.

## How to Run Locally

```powershell
# 1. Open terminal in the DreamStayHotel folder (where manage.py is)
python -m pip install -r requirements.txt

# 2. Apply migrations (safe — preserves all existing records)
python manage.py migrate

# 3. Verify project configuration
python manage.py check

# 4. (Optional) Create a new admin account
python manage.py createsuperuser

# 5. Start the development server
python manage.py runserver
```

Then open **http://127.0.0.1:8000/** in your browser.

- Customer Login: `/login/`
- Admin Login: `/admin-login/`
- Customer Register: `/register/`
- Admin Dashboard: `/admin-dashboard/`
- Django Admin: `/admin/`

## Optional Environment Variables
- `DJANGO_SECRET_KEY`: Set a strong secret key in production.
- `DJANGO_DEBUG`: `True` (local) / `False` (production).
- `DJANGO_ALLOWED_HOSTS`: Comma-separated hostnames.
- `OPENAI_API_KEY` / `OPENAI_MODEL`: Enable OpenAI replies in the AI Assistant.
- `OLLAMA_ENABLED=1` / `OLLAMA_BASE_URL` / `OLLAMA_MODEL`: Enable local Ollama replies.
