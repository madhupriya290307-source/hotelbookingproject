DREAMSTAY HOTEL BOOKING MANAGEMENT SYSTEM
==========================================
Final Completed Project - Installation & Run Guide

REQUIREMENTS
------------
- Python 3.10 or higher (tested with Python 3.11)
- Packages listed in requirements.txt:
  - Django >= 5.2, < 5.3
  - Pillow >= 11.0

INSTALLATION & RUNNING
----------------------
1. Extract this ZIP file to a folder on your computer.
2. Open a terminal / Command Prompt inside the extracted `DreamStayHotel` folder (where `manage.py` is located).
3. (Optional but recommended) Create and activate a virtual environment:
     Windows (PowerShell):
       python -m venv venv
       .\venv\Scripts\Activate.ps1
     macOS / Linux:
       python3 -m venv venv
       source venv/bin/activate
4. Install required packages:
     pip install -r requirements.txt
5. Verify database migrations (the existing database `db.sqlite3` is already included and preserved with all existing customer accounts, bookings, rooms, food items, orders, transport bookings, reviews, and refunds):
     python manage.py migrate
6. Start the Django development server:
     python manage.py runserver
7. Open your browser and visit:
     http://127.0.0.1:8000/

NOTE: Do NOT delete or reset `db.sqlite3` if you want to keep all existing accounts and booking history.

KEY FEATURES & UPDATES INCLUDED
-------------------------------
1. Separate Customer Dashboard (/dashboard/)
   - Customer profile summary & edit profile link
   - Booking counts: Total, Pending, Confirmed, Cancelled, Completed, Food Orders, Transport Bookings, Unread Alerts
   - Complete Room Booking History with Booking ID, assigned Room #, Check-in/out dates, Guests, Payment status, and View Details button
   - Airport & Van Transportation Bookings with live status
   - Complete Food Orders history
   - Unified chronological Service History
   - Strict customer isolation (each customer sees only their own data)

2. Separate Admin Dashboard (/admin-dashboard/) - Admin Only
   - Dedicated Admin Login portal (/admin-login/) and Customer Login portal (/login/)
   - Role-based backend authorization (@admin_required returns HTTP 403 for customers)
   - Admin Dashboard link never shown in the customer sidebar or customer pages
   - Full management tabs: Overview & Reports, Room Bookings & Room Assignment, Room Availability & Pricing, Food Orders, Payments (including Pay at Hotel "Mark Paid"), Refunds & Cancels, Customers, Reviews, Contact Messages, Transport (Confirm / Reject / Complete / Cancel), and Notifications Log

3. Complete Room Booking & Confirmation Workflow
   - Select room & check availability -> Enter guest details & location -> Choose demo payment -> Booking saved as Pending -> Admin confirms & assigns an available room number -> Customer sees updated booking in My Bookings and Customer Dashboard
   - Booking details persist across logout and login

4. Booking Details & "Go to Dashboard" Button
   - Direct URL for any booking: /booking-confirmation/<booking_id>/
   - Displays Booking ID, confirmation status, assigned room number, payment status, transaction reference, check-in/out dates, and guest details
   - Prominent "Go to Dashboard" button redirecting customers directly to their Customer Dashboard

5. Payment System - Exactly 3 Options (DEMO Mode)
   - Option 1: UPI (simulated demo UPI checkout with Pay Now button, success/failure simulation)
   - Option 2: Card (simulated demo card checkout without collecting real card number/expiry/CVV, Pay Now button, success/failure simulation)
   - Option 3: Pay at Hotel (saves payment status as "Pending / Pay at Hotel" until marked Paid by admin at reception)
   - Duplicate payment submission protection on both frontend and backend
   - All payment transactions saved in the `Payment` database table linked to the booking

6. Complete Airport Van Booking (/airport-van-booking/)
   - Services: Airport Pickup, Airport Drop, Hotel Pickup, Hotel Drop, Van Service, Transportation Booking, Local Travel
   - Vehicles: Sedan (up to 4), SUV (up to 6), Van (up to 15 passengers)
   - Captures pickup/drop locations, date, time, passenger count, contact number, and optional notes/flight number
   - Linked to customer account; visible in Customer Dashboard with live status
   - Admin can Confirm, Reject, Complete, or Cancel requests with automatic customer notifications

7. Enhanced AI Assistant
   - Properly sized floating chat window (navy & gold DreamStay theme)
   - Larger multi-line message textarea (Enter to send, Shift+Enter for newline)
   - Working Send button, Clear conversation button, animated loading indicator, scrollable history saved in sessionStorage
   - Fast live-DB-backed FAQ responses for rooms, prices, bookings, payments, airport/van transport, food ordering, facilities, check-in/out, cancellations/refunds, and contact info
   - Optional OpenAI (OPENAI_API_KEY) or Ollama (OLLAMA_ENABLED=1) integration supported via environment variables

8. Registration & Login Fixes
   - Blank registration form on load (autocomplete disabled + no-store cache headers + safe JS reset against browser autofill)
   - Unique username & email enforcement with clear duplicate-account messages
   - Logout preserves all accounts and bookings; login never creates new accounts

RUNNING AUTOMATED TESTS
-----------------------
To run the full test suite:
     python manage.py test booking --verbosity=2
