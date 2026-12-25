DREAMSTAY HOTEL - ROOM SEARCH AND BOOKING FLOW

FLOW
1. On the home page, enter check-in, check-out, guests and rooms.
2. Click CHECK AVAILABILITY. The separate availability page opens.
3. The availability page lists room types that have at least the requested number of rooms available for every night in the selected stay. If none match, it displays a message and lets the guest change the search.
4. Click Select room to open guest booking details. The selected dates, guest count, room count and room type are carried forward.
5. The booking view validates availability again before saving the booking, then opens payment.

RUN
1. Extract this folder.
2. Open a terminal in the folder containing manage.py.
3. Run:
   py -m pip install -r requirements.txt
   py manage.py migrate
   py manage.py check
   py manage.py runserver
4. Open http://127.0.0.1:8000/

NOTES
- Availability is based on Room records in the database and overlapping pending/confirmed Booking records.
- If your database has no Room records, add room inventory through Django admin before searching.
- The payment view in this project is a demo flow; it does not charge a real card unless separately integrated with a payment provider.
