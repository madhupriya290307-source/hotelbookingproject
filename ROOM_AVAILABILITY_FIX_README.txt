DreamStay Hotel - Room Availability Flow Update

What changed:
- The existing check-availability page now checks room inventory for each night of the requested stay.
- The result appears on a separate page with a clear available/unavailable message.
- When available, Continue Booking opens the guest details form with the room and dates filled in.
- Booking submission re-checks availability before creating the pending booking and opening the existing payment flow.
- Existing models, migrations, URL names, and unrelated views were left in place.

No database migration is required for these changes.

Run locally:
1. Extract this ZIP.
2. Open a terminal in the folder containing manage.py.
3. Activate your own virtual environment.
4. Install dependencies if needed: pip install -r requirements.txt
5. Run: python manage.py check
6. Run: python manage.py runserver

Notes:
- The ZIP excludes the bundled venv and Python cache files; these are machine-specific and should not be copied between environments.
- Availability is calculated from Room rows marked available=True and pending/confirmed Booking rows.
- For production, use a database transaction/locking strategy at booking creation time to protect against two users booking the final room simultaneously.
