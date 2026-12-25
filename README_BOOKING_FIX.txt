DREAMSTAY HOTEL — UPDATED BOOKING / AVAILABILITY FLOW

PROJECT ROOT
Open the extracted DreamStayHotel folder. manage.py is directly inside it.

WINDOWS SETUP
1. Install Python 3.11 or newer.
2. Open Command Prompt in this folder (the folder containing manage.py).
3. Run:
   py -m venv .venv
   .venv\Scripts\activate
   py -m pip install -r requirements.txt
   py manage.py migrate
   py manage.py check
   py manage.py runserver
4. Visit http://127.0.0.1:8000/

BOOKING FLOW
Rooms → Check Availability → choose check-in/check-out and guests →
if available, Continue Booking → enter guest details → Continue to Payment.
If unavailable, the page explains this and lets the guest change dates.
The booking view validates the dates and checks availability again before
creating a pending booking. It does not trust the earlier availability result.

IMPORTANT
- This is a development demo. The payment page is not connected to a real payment gateway.
- Keep a backup of db.sqlite3 before running migrations or changing seed data.
- If this is being merged into a project you already edited, copy your own changes first.
- If an error still appears, send the full red Django error page or terminal traceback;
  the exact traceback is needed to identify environment-specific problems.
