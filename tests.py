import json
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from booking.models import (
    Booking,
    BookingRefund,
    ContactMessage,
    CustomerProfile,
    FoodCategory,
    FoodItem,
    FoodOrder,
    Hotel,
    Notification,
    OrderItem,
    Payment,
    Review,
    Room,
    TransportBooking,
)


class DreamStayCompleteTests(TestCase):
    def setUp(self):
        self.hotel = Hotel.objects.create(
            name="DreamStay Hotel",
            location="Bangalore, India",
            description="Luxury Hotel & Resort",
        )
        self.deluxe_101 = Room.objects.create(
            hotel=self.hotel, room_number="101", room_type="Deluxe Room", price=Decimal("4999.00"), available=True
        )
        self.deluxe_102 = Room.objects.create(
            hotel=self.hotel, room_number="102", room_type="Deluxe Room", price=Decimal("4999.00"), available=True
        )
        self.exec_201 = Room.objects.create(
            hotel=self.hotel, room_number="201", room_type="Executive Room", price=Decimal("5000.00"), available=True
        )
        self.suite_301 = Room.objects.create(
            hotel=self.hotel, room_number="301", room_type="Suite Room", price=Decimal("7999.00"), available=True
        )
        self.twin_401 = Room.objects.create(
            hotel=self.hotel, room_number="401", room_type="Twin Room", price=Decimal("5999.00"), available=True
        )
        self.cat = FoodCategory.objects.create(name="Indian")
        self.food = FoodItem.objects.create(
            category=self.cat,
            name="Paneer Butter Masala",
            description="Rich creamy curry",
            price=Decimal("260.00"),
            image="food/test.jpg",
            available=True,
        )
        self.admin_user = User.objects.create_superuser(
            username="hoteladmin",
            email="admin@dreamstay.com",
            password="AdminPassword123",
        )
        self.check_in = timezone.localdate() + timedelta(days=2)
        self.check_out = timezone.localdate() + timedelta(days=5)

    def _register(self, client, name, username, email, phone, password):
        return client.post(reverse("register"), {
            "name": name,
            "username": username,
            "email": email,
            "phone": phone,
            "password": password,
            "confirm_password": password,
        }, follow=True)

    def _customer_login(self, client, identifier, password):
        return client.post(reverse("login"), {
            "username": identifier,
            "password": password,
        }, follow=True)

    def _admin_login(self, client, username, password):
        return client.post(reverse("admin_login"), {
            "username": username,
            "password": password,
        }, follow=True)

    def test_01_public_pages_have_ai_assistant_and_dual_login(self):
        client = Client()
        for url_name in [
            "home", "rooms", "about", "services", "gallery",
            "restaurant", "reviews", "contact", "bangalore_guide",
            "airport_van_booking", "availability_search", "login", "admin_login", "register",
        ]:
            resp = client.get(reverse(url_name))
            self.assertEqual(resp.status_code, 200, f"Failed on {url_name}")
            self.assertContains(resp, "Need Help?")
            self.assertContains(resp, "dsAiPanel")
            self.assertContains(resp, "dsAiInput")
            self.assertContains(resp, "dsAiSend")
            self.assertContains(resp, "dsAiClose")
            self.assertContains(resp, "Customer Login")
            self.assertContains(resp, "Admin Login")
            self.assertContains(resp, "Register")

    def test_02_ai_assistant_answers_all_required_hotel_questions(self):
        client = Client()
        questions = {
            "How to book a room?": "Check Availability",
            "How can I cancel my booking?": "refund",
            "How can I check my booking status?": "My Bookings",
            "How can I order food?": "Paneer Butter Masala",
            "What are the available room types?": "Deluxe Room",
            "How can I contact the hotel?": "dreamstay@gmail.com",
            "What are the check-in and check-out details?": "2:00 PM",
            "Can I send my OTP and card number?": "never share",
        }
        for q, expected in questions.items():
            resp = client.post(
                reverse("ai_assistant_chat"),
                data=json.dumps({"messages": [{"role": "user", "content": q}]}),
                content_type="application/json",
            )
            self.assertEqual(resp.status_code, 200, f"AI failed for: {q}")
            data = resp.json()
            self.assertIn(expected.lower(), data["reply"].lower(), f"Missing '{expected}' for '{q}': {data['reply']}")

        # Empty / bad payload returns 400
        bad = client.post(reverse("ai_assistant_chat"), data="{}", content_type="application/json")
        self.assertEqual(bad.status_code, 400)

    def test_03_role_based_login_separation_and_admin_protection(self):
        cust = Client()
        admin = Client()
        anon = Client()

        # Register customer
        self._register(cust, "Asha Rao", "asha_rao", "asha@test.com", "9000000001", "CustPass123")
        self.assertTrue(User.objects.get(username="asha_rao").check_password("CustPass123"))

        # Duplicate username blocked
        dup = self._register(cust, "Dup", "ASHA_RAO", "dup@test.com", "9000000002", "CustPass123")
        self.assertContains(dup, "already taken")

        # Customer blocked from Admin Login
        bad_admin = self._admin_login(cust, "asha_rao", "CustPass123")
        self.assertContains(bad_admin, "Access denied")
        self.assertFalse(bad_admin.wsgi_request.user.is_authenticated)

        # Unauthenticated redirected from admin dashboard to admin-login
        redir = anon.get(reverse("admin_dashboard"))
        self.assertEqual(redir.status_code, 302)
        self.assertIn("/admin-login/", redir.url)

        # Customer logs in via Customer Login and stays logged in across pages
        login_resp = self._customer_login(cust, "asha_rao", "CustPass123")
        self.assertTrue(login_resp.wsgi_request.user.is_authenticated)
        for p in ["home", "rooms", "dashboard", "my_bookings", "restaurant", "profile"]:
            r = cust.get(reverse(p))
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.wsgi_request.user.is_authenticated)

        # Customer redirected to Admin Login (without forcing customer logout)
        forbidden = cust.get(reverse("admin_dashboard"))
        self.assertEqual(forbidden.status_code, 302)
        self.assertIn("/admin-login/", forbidden.url)
        # Customer session is STILL active
        cust_dash = cust.get(reverse("dashboard"))
        self.assertEqual(cust_dash.status_code, 200)
        self.assertTrue(cust_dash.wsgi_request.customer_user.is_authenticated)

        # Customer logs out -> protected page redirects to login
        cust.get(reverse("logout"))
        after_out = cust.get(reverse("dashboard"))
        self.assertEqual(after_out.status_code, 302)

        # Admin logs in via Admin Login -> accesses Admin Dashboard
        adm_resp = self._admin_login(admin, "hoteladmin", "AdminPassword123")
        self.assertEqual(adm_resp.status_code, 200)
        self.assertContains(adm_resp, "DreamStay Management Dashboard")
        self.assertTrue(adm_resp.wsgi_request.admin_user.is_authenticated)

        # Admin attempting Customer Login is redirected to Admin Login
        adm2 = Client()
        redir_adm = adm2.post(reverse("login"), {"username": "hoteladmin", "password": "AdminPassword123"})
        self.assertEqual(redir_adm.status_code, 302)
        self.assertIn("/admin-login/", redir_adm.url)

    def test_04_end_to_end_booking_location_assignment_checkin_food_and_refund(self):
        c1 = Client()
        c2 = Client()
        admin = Client()

        self._register(c1, "Priya Sharma", "priya_s", "priya@test.com", "9876500001", "Pass12345")
        self._register(c2, "Rahul Verma", "rahul_v", "rahul@test.com", "9876500002", "Pass12345")
        self._customer_login(c1, "priya_s", "Pass12345")
        self._customer_login(c2, "rahul_v", "Pass12345")
        self._admin_login(admin, "hoteladmin", "AdminPassword123")

        # 1. Customer 1 checks booking page & submits booking WITH location
        b_post = c1.post(reverse("booking"), {
            "room_type": "Deluxe Room",
            "check_in": self.check_in.strftime("%Y-%m-%d"),
            "check_out": self.check_out.strftime("%Y-%m-%d"),
            "guests": "2",
            "rooms": "1",
            "first_name": "Priya",
            "last_name": "Sharma",
            "email": "priya@test.com",
            "phone": "9876500001",
            "location": "Mysuru, Karnataka",
            "special_requests": "High floor please",
        }, follow=True)
        self.assertEqual(b_post.status_code, 200)
        b1 = Booking.objects.get(first_name="Priya")
        self.assertEqual(b1.location, "Mysuru, Karnataka")
        self.assertEqual(b1.booking_status, "pending")

        # 2. Customer 1 pays (still Pending until admin confirms)
        pay_resp = c1.post(reverse("payment"), {"payment_method": "upi"}, follow=True)
        b1.refresh_from_db()
        self.assertEqual(b1.payment_status, "paid")
        self.assertEqual(b1.booking_status, "pending")
        self.assertContains(pay_resp, "Mysuru, Karnataka")

        # 3. Customer 2 CANNOT see Customer 1's booking
        c2_bookings = c2.get(reverse("my_bookings"))
        self.assertNotContains(c2_bookings, "Mysuru, Karnataka")
        self.assertEqual(c2.get(reverse("cancel_booking", args=[b1.id])).status_code, 404)

        # 4. Admin Dashboard shows booking + customer location
        adm_dash = admin.get(reverse("admin_dashboard"))
        self.assertContains(adm_dash, "Mysuru, Karnataka")
        self.assertContains(adm_dash, "Priya Sharma")

        # 5. Admin confirms booking & assigns Room 101
        admin.post(reverse("admin_booking_action", args=[b1.id]), {
            "action": "confirm",
            "room_id": str(self.deluxe_101.id),
            "admin_note": "Welcome!",
        }, follow=True)
        b1.refresh_from_db()
        self.assertEqual(b1.booking_status, "confirmed")
        self.assertEqual(b1.assigned_room_id, self.deluxe_101.id)

        # 6. Customer sees assigned room & location in My Bookings & Dashboard
        mb = c1.get(reverse("my_bookings"))
        self.assertContains(mb, "Room 101")
        self.assertContains(mb, "Mysuru, Karnataka")
        self.assertContains(c1.get(reverse("dashboard")), "Mysuru, Karnataka")
        self.assertTrue(Notification.objects.filter(user=b1.user, booking=b1).exists())

        # 7. Customer checks in
        c1.post(reverse("check_in_booking", args=[b1.id]), follow=True)
        b1.refresh_from_db()
        self.assertEqual(b1.booking_status, "checked_in")
        self.assertIsNotNone(b1.checked_in_at)

        # 8. Customer orders food linked to Room 101
        c1.get(reverse("add_to_cart", args=[self.food.id]))
        order_resp = c1.post(reverse("place_order"), {
            "booking_id": str(b1.id),
            "phone": "9876500001",
            "instructions": "Less spicy",
        }, follow=True)
        self.assertEqual(order_resp.status_code, 200)
        order = FoodOrder.objects.get(user=b1.user)
        self.assertEqual(order.room_number, "101")
        self.assertEqual(order.booking_id, b1.id)

        # Pay for food order
        c1.post(reverse("food_payment", args=[order.id]), {"payment_method": "UPI"}, follow=True)
        order.refresh_from_db()
        self.assertEqual(order.payment_status, "Paid")

        # Admin sees food order with Room 101 & updates status to Preparing
        self.assertContains(admin.get(reverse("admin_dashboard")), "Room 101")
        admin.post(reverse("admin_food_order_update", args=[order.id]), {
            "status": "Preparing",
            "payment_status": "Paid",
        }, follow=True)
        order.refresh_from_db()
        self.assertEqual(order.status, "Preparing")

        # Customer tracks live food order status
        status_json = c1.get(reverse("food_order_status", args=[order.id])).json()
        self.assertEqual(status_json["status"], "Preparing")

        # 9. Admin marks Customer 1 checked out
        admin.post(reverse("admin_booking_action", args=[b1.id]), {"action": "check_out"}, follow=True)
        b1.refresh_from_db()
        self.assertEqual(b1.booking_status, "checked_out")

        # 10. Customer 2 books, pays, cancels -> refund workflow
        c2.post(reverse("booking"), {
            "room_type": "Suite Room",
            "check_in": self.check_in.strftime("%Y-%m-%d"),
            "check_out": self.check_out.strftime("%Y-%m-%d"),
            "guests": "2",
            "rooms": "1",
            "first_name": "Rahul",
            "last_name": "Verma",
            "email": "rahul@test.com",
            "phone": "9876500002",
            "location": "Chennai, Tamil Nadu",
        })
        b2 = Booking.objects.get(first_name="Rahul")
        c2.post(reverse("payment"), {"payment_method": "card"})
        cancel_resp = c2.post(reverse("cancel_booking", args=[b2.id]), follow=True)
        b2.refresh_from_db()
        self.assertEqual(b2.booking_status, "cancelled")
        refund = BookingRefund.objects.get(booking=b2)
        self.assertEqual(refund.status, "pending")
        self.assertContains(cancel_resp, "Chennai, Tamil Nadu")

        # Customer 1 cannot see Customer 2's refund
        self.assertEqual(c1.get(reverse("refund_status", args=[b2.id])).status_code, 404)

        # Admin processes refund
        admin.post(reverse("admin_refund_action", args=[refund.id]), {
            "action": "process",
            "transaction_reference": "TXN-TEST-001",
        }, follow=True)
        refund.refresh_from_db()
        self.assertEqual(refund.status, "processed")
        self.assertEqual(refund.transaction_reference, "TXN-TEST-001")

        # Live token endpoint returns processed status
        ref_page = c2.get(reverse("refund_status", args=[b2.id]))
        token = ref_page.context["refund_live_token"]
        live_resp = c2.get(f"{reverse('refund_status_live', args=[b2.id])}?token={token}")
        self.assertEqual(live_resp.json()["status"], "processed")

    def test_05_admin_room_review_message_and_transport_management(self):
        c = Client()
        admin = Client()
        self._register(c, "Test Guest", "tguest", "tguest@test.com", "9999999999", "Pass12345")
        self._customer_login(c, "tguest", "Pass12345")
        self._admin_login(admin, "hoteladmin", "AdminPassword123")

        # Room toggle, price update & add room
        admin.post(reverse("admin_room_update"), {"action": "toggle", "room_id": str(self.twin_401.id)})
        self.twin_401.refresh_from_db()
        self.assertFalse(self.twin_401.available)

        admin.post(reverse("admin_room_update"), {"action": "update_price", "room_id": str(self.twin_401.id), "price": "6250"})
        self.twin_401.refresh_from_db()
        self.assertEqual(self.twin_401.price, Decimal("6250.00"))

        admin.post(reverse("admin_room_update"), {
            "action": "add_room", "room_number": "505", "room_type": "Deluxe Room", "price": "5200", "hotel_id": str(self.hotel.id)
        })
        self.assertTrue(Room.objects.filter(room_number="505").exists())

        # Contact message & admin mark read / delete
        c.post(reverse("contact"), {"name": "Sita", "email": "sita@test.com", "subject": "Query", "message": "Pool timing?"})
        msg = ContactMessage.objects.get(email="sita@test.com")
        admin.post(reverse("admin_message_action", args=[msg.id]), {"action": "mark_read"})
        msg.refresh_from_db()
        self.assertTrue(msg.is_read)

        # Review & admin delete
        c.post(reverse("add_review"), {"rating": "5", "review": "Wonderful luxury hotel!"})
        rv = Review.objects.get(review="Wonderful luxury hotel!")
        admin.post(reverse("admin_review_delete", args=[rv.id]))
        self.assertFalse(Review.objects.filter(id=rv.id).exists())

        # Transport request & admin status update
        c.post(reverse("airport_van_booking"), {
            "name": "Sita", "email": "sita@test.com", "phone": "9111111111",
            "service_type": "Airport Pickup", "pickup_location": "BLR Airport",
            "drop_location": "DreamStay", "travel_date": self.check_in.strftime("%Y-%m-%d"),
            "travel_time": "10:00", "vehicle": "SUV", "passengers": "3",
        })
        tb = TransportBooking.objects.get(email="sita@test.com")
        admin.post(reverse("admin_transport_update", args=[tb.id]), {"status": "Confirmed"})
        tb.refresh_from_db()
        self.assertEqual(tb.status, "Confirmed")

    def test_06_blank_register_form_and_repeated_login_logout_persistence(self):
        c = Client()
        reg_get = c.get(reverse("register"))
        self.assertEqual(reg_get.status_code, 200)
        self.assertIn("no-store", reg_get.get("Cache-Control", ""))
        self.assertNotContains(reg_get, "Madhuprabha")
        self.assertNotContains(reg_get, "madhuprabha")
        self.assertContains(reg_get, 'autocomplete="new-password"')
        self.assertContains(reg_get, 'data-fresh="1"')

        # Register, login, logout, login again — account persists
        self._register(c, "Kiran Kumar", "kiran_k", "kiran@test.com", "9800000001", "KiranPass1")
        self._customer_login(c, "kiran_k", "KiranPass1")
        c.get(reverse("logout"))
        self.assertTrue(User.objects.filter(username="kiran_k").exists())

        # Wrong password does NOT create an account
        c.post(reverse("login"), {"username": "nonexistent_user", "password": "wrong"})
        self.assertFalse(User.objects.filter(username="nonexistent_user").exists())

        # Repeated login works
        r2 = self._customer_login(c, "kiran_k", "KiranPass1")
        self.assertTrue(r2.wsgi_request.user.is_authenticated)

        # Customer sidebar must NOT show Admin Dashboard link
        dash = c.get(reverse("dashboard"))
        self.assertEqual(dash.status_code, 200)
        self.assertNotContains(dash, "ADMIN DASHBOARD")
        self.assertNotContains(dash, reverse("admin_dashboard"))
        # Customer gets redirected to Admin Login on admin payment action (no forced logout)
        self.assertEqual(c.post(reverse("admin_mark_payment_paid", args=[1])).status_code, 302)
        self.assertIn("/admin-login/", c.post(reverse("admin_mark_payment_paid", args=[1])).url)

    def test_07_three_demo_payment_options_duplicate_guard_and_go_to_dashboard(self):
        c1 = Client()
        c2 = Client()
        admin = Client()
        self._register(c1, "Meera Nair", "meera_n", "meera@test.com", "9811111111", "MeeraPass1")
        self._register(c2, "Vikram Rao", "vikram_r", "vikram@test.com", "9822222222", "VikramPass1")
        self._customer_login(c1, "meera_n", "MeeraPass1")
        self._customer_login(c2, "vikram_r", "VikramPass1")
        self._admin_login(admin, "hoteladmin", "AdminPassword123")

        # Create booking for Meera
        c1.post(reverse("booking"), {
            "room_type": "Deluxe Room",
            "check_in": self.check_in.strftime("%Y-%m-%d"),
            "check_out": self.check_out.strftime("%Y-%m-%d"),
            "guests": "2", "rooms": "1",
            "first_name": "Meera", "last_name": "Nair",
            "email": "meera@test.com", "phone": "9811111111",
            "location": "Kochi, Kerala",
        })
        b_upi = Booking.objects.get(first_name="Meera")

        # Payment page has ONLY 3 options and NO card number/CVV inputs
        pay_get = c1.get(reverse("payment_for_booking", args=[b_upi.id]))
        self.assertEqual(pay_get.status_code, 200)
        self.assertContains(pay_get, 'value="upi"')
        self.assertContains(pay_get, 'value="card"')
        self.assertContains(pay_get, 'value="hotel"')
        self.assertContains(pay_get, "DEMO PAYMENT MODE")
        self.assertNotContains(pay_get, "1234 5678 9012 3456")
        self.assertNotContains(pay_get, 'placeholder="•••"')
        self.assertNotContains(pay_get, 'name="card_number"')
        self.assertNotContains(pay_get, 'name="cvv"')
        self.assertNotContains(pay_get, "C-UPI")
        self.assertContains(pay_get, "PAY AT HOTEL")

        # 1. Demo UPI failure -> Retry -> Demo UPI success
        fail_resp = c1.post(reverse("payment_for_booking", args=[b_upi.id]), {
            "payment_method": "upi", "demo_outcome": "fail"
        }, follow=True)
        b_upi.refresh_from_db()
        self.assertEqual(b_upi.payment_status, "failed")
        self.assertContains(fail_resp, "FAILED (DEMO)")
        self.assertContains(fail_resp, "RETRY PAYMENT")
        self.assertContains(fail_resp, "Go to Dashboard")

        succ_resp = c1.post(reverse("payment_for_booking", args=[b_upi.id]), {
            "payment_method": "upi", "demo_outcome": "success"
        }, follow=True)
        b_upi.refresh_from_db()
        self.assertEqual(b_upi.payment_status, "paid")
        self.assertContains(succ_resp, "PAID (DEMO)")
        self.assertContains(succ_resp, "Go to Dashboard")
        self.assertNotContains(succ_resp, "₹₹")

        # Duplicate payment blocked
        paid_count_before = Payment.objects.filter(booking=b_upi, status="paid").count()
        dup_resp = c1.post(reverse("payment_for_booking", args=[b_upi.id]), {
            "payment_method": "card", "demo_outcome": "success"
        }, follow=True)
        self.assertContains(dup_resp, "already been paid")
        self.assertEqual(Payment.objects.filter(booking=b_upi, status="paid").count(), paid_count_before)

        # 2. Demo Card payment for Vikram
        c2.post(reverse("booking"), {
            "room_type": "Executive Room",
            "check_in": self.check_in.strftime("%Y-%m-%d"),
            "check_out": self.check_out.strftime("%Y-%m-%d"),
            "guests": "2", "rooms": "1",
            "first_name": "Vikram", "last_name": "Rao",
            "email": "vikram@test.com", "phone": "9822222222",
            "location": "Hyderabad",
        })
        b_card = Booking.objects.get(first_name="Vikram")
        card_resp = c2.post(reverse("payment_for_booking", args=[b_card.id]), {
            "payment_method": "card", "demo_outcome": "success"
        }, follow=True)
        b_card.refresh_from_db()
        self.assertEqual(b_card.payment_method, "card")
        self.assertEqual(b_card.payment_status, "paid")
        self.assertContains(card_resp, "Go to Dashboard")

        # 3. Pay at Hotel remains Pending / Pay at Hotel until admin marks Paid
        c1.post(reverse("booking"), {
            "room_type": "Suite Room",
            "check_in": self.check_in.strftime("%Y-%m-%d"),
            "check_out": self.check_out.strftime("%Y-%m-%d"),
            "guests": "3", "rooms": "1",
            "first_name": "Meera", "last_name": "Nair",
            "email": "meera@test.com", "phone": "9811111111",
            "location": "Kochi, Kerala",
        })
        b_hotel = Booking.objects.filter(first_name="Meera", room_type="Suite Room").first()
        hotel_resp = c1.post(reverse("payment_for_booking", args=[b_hotel.id]), {
            "payment_method": "hotel"
        }, follow=True)
        b_hotel.refresh_from_db()
        self.assertEqual(b_hotel.payment_method, "hotel")
        self.assertEqual(b_hotel.payment_status, "pending")
        self.assertContains(hotel_resp, "PENDING / PAY AT HOTEL")
        self.assertContains(hotel_resp, "Go to Dashboard")

        # Customer 2 cannot open Customer 1's booking details
        self.assertEqual(c2.get(reverse("booking_confirmation_detail", args=[b_upi.id])).status_code, 404)

        # Admin confirms & assigns room + marks Pay at Hotel paid
        admin.post(reverse("admin_booking_action", args=[b_upi.id]), {
            "action": "confirm", "room_id": str(self.deluxe_102.id)
        })
        detail_after = c1.get(reverse("booking_confirmation_detail", args=[b_upi.id]))
        self.assertContains(detail_after, "Room 102")
        self.assertContains(detail_after, "Go to Dashboard")
        self.assertContains(detail_after, reverse("dashboard"))

        admin.post(reverse("admin_mark_payment_paid", args=[b_hotel.id]))
        b_hotel.refresh_from_db()
        self.assertEqual(b_hotel.payment_status, "paid")

        # Admin dashboard Payments tab shows transaction records
        adm_pay = admin.get(f"{reverse('admin_dashboard')}?tab=payments")
        self.assertContains(adm_pay, "DS-DEMO-")

    def test_08_transport_all_services_customer_dashboard_and_admin_reject(self):
        c = Client()
        admin = Client()
        self._register(c, "Ananya S", "ananya_s", "ananya@test.com", "9833333333", "AnanyaPass1")
        self._customer_login(c, "ananya_s", "AnanyaPass1")
        self._admin_login(admin, "hoteladmin", "AdminPassword123")

        page = c.get(reverse("airport_van_booking"))
        for svc in [
            "Airport Pickup", "Airport Drop", "Hotel Pickup",
            "Hotel Drop", "Van Service", "Transportation Booking",
        ]:
            self.assertContains(page, svc)

        resp = c.post(reverse("airport_van_booking"), {
            "name": "Ananya S", "email": "ananya@test.com", "phone": "9833333333",
            "service_type": "Hotel Drop",
            "pickup_location": "DreamStay Hotel",
            "drop_location": "BLR Terminal 2",
            "travel_date": self.check_in.strftime("%Y-%m-%d"),
            "travel_time": "14:30",
            "vehicle": "Van",
            "passengers": "6",
            "notes": "Flight UK-812, 4 bags",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Go to Dashboard".upper())
        tb = TransportBooking.objects.get(service_type="Hotel Drop")
        self.assertEqual(tb.user.username, "ananya_s")
        self.assertEqual(tb.notes, "Flight UK-812, 4 bags")

        # Customer sees transport booking on their dashboard
        dash = c.get(reverse("dashboard"))
        self.assertContains(dash, "Hotel Drop")
        self.assertContains(dash, "BLR Terminal 2")
        self.assertContains(dash, "Pending Bookings")
        self.assertContains(dash, "Confirmed Bookings")
        self.assertContains(dash, "Cancelled Bookings")
        self.assertContains(dash, "Completed Bookings")
        self.assertContains(dash, "Complete Service History")

        # Admin rejects transport booking -> customer notified & sees Rejected
        admin.post(reverse("admin_transport_update", args=[tb.id]), {
            "status": "Rejected", "admin_note": "Van under maintenance"
        })
        tb.refresh_from_db()
        self.assertEqual(tb.status, "Rejected")
        self.assertTrue(Notification.objects.filter(user=tb.user, title__icontains="Rejected").exists())
        dash_after = c.get(reverse("dashboard"))
        self.assertContains(dash_after, "Rejected")
        self.assertContains(dash_after, "Van under maintenance")

    def test_09_ai_assistant_ui_and_new_hotel_topics(self):
        c = Client()
        home = c.get(reverse("home"))
        self.assertContains(home, "<textarea id=\"dsAiInput\"")
        self.assertContains(home, "dsAiClear")
        for q, expected in [
            ("What are the payment options?", "pay at hotel"),
            ("Do you offer hotel pickup and van service?", "van service"),
            ("Where is my dashboard?", "my dashboard"),
            ("What facilities do you have?", "swimming pool"),
        ]:
            resp = c.post(
                reverse("ai_assistant_chat"),
                data=json.dumps({"messages": [{"role": "user", "content": q}]}),
                content_type="application/json",
            )
            self.assertEqual(resp.status_code, 200)
            self.assertIn(expected, resp.json()["reply"].lower())

    def test_10_independent_dual_sessions_go_to_website_and_no_admin_nav_on_customer_site(self):
        same_browser = Client()
        self._register(same_browser, "Neha Patel", "neha_p", "neha@test.com", "9844444444", "NehaPass1")

        # 1. Customer logs in
        cust_resp = self._customer_login(same_browser, "neha_p", "NehaPass1")
        self.assertEqual(cust_resp.status_code, 200)
        self.assertTrue(cust_resp.wsgi_request.customer_user.is_authenticated)
        self.assertFalse(cust_resp.wsgi_request.admin_user.is_authenticated)

        # 2. While logged in as Customer, Customer CAN open Admin Login page without logging out
        adm_login_page = same_browser.get(reverse("admin_login"))
        self.assertEqual(adm_login_page.status_code, 200)
        self.assertContains(adm_login_page, "Admin Login")
        self.assertTrue(adm_login_page.wsgi_request.customer_user.is_authenticated)

        # 3. Customer selects a room & creates a booking (Pending)
        same_browser.get(reverse("rooms"))
        booking_get = same_browser.get(reverse("booking"), {
            "room": "Deluxe Room",
            "check_in": self.check_in.strftime("%Y-%m-%d"),
            "check_out": self.check_out.strftime("%Y-%m-%d"),
            "guests": "2",
            "rooms": "1",
        })
        self.assertEqual(booking_get.status_code, 200)
        token = booking_get.context["booking_token"]

        same_browser.post(reverse("booking"), {
            "booking_token": token,
            "room_type": "Deluxe Room",
            "check_in": self.check_in.strftime("%Y-%m-%d"),
            "check_out": self.check_out.strftime("%Y-%m-%d"),
            "guests": "2",
            "rooms": "1",
            "first_name": "Neha",
            "last_name": "Patel",
            "email": "neha@test.com",
            "phone": "9844444444",
            "location": "Bengaluru",
            "special_requests": "Quiet floor",
        })
        # Double-submit the exact same booking token -> NO duplicate created!
        same_browser.post(reverse("booking"), {
            "booking_token": token,
            "room_type": "Deluxe Room",
            "check_in": self.check_in.strftime("%Y-%m-%d"),
            "check_out": self.check_out.strftime("%Y-%m-%d"),
            "guests": "2",
            "rooms": "1",
            "first_name": "Neha",
            "last_name": "Patel",
            "email": "neha@test.com",
            "phone": "9844444444",
            "location": "Bengaluru",
            "special_requests": "Quiet floor",
        })
        self.assertEqual(Booking.objects.filter(first_name="Neha").count(), 1)
        b_neha = Booking.objects.get(first_name="Neha")

        # Customer completes Pay at Hotel and lands on booking confirmation page
        conf_url = reverse("booking_confirmation_detail", args=[b_neha.id])
        same_browser.post(reverse("payment_for_booking", args=[b_neha.id]), {"payment_method": "hotel"})
        conf_before = same_browser.get(conf_url)
        self.assertEqual(conf_before.status_code, 200)
        self.assertContains(conf_before, "PENDING")

        # 4. In the SAME browser, Admin logs in via Admin Login (Customer stays logged in!)
        adm_dash = self._admin_login(same_browser, "hoteladmin", "AdminPassword123")
        self.assertEqual(adm_dash.status_code, 200)
        self.assertContains(adm_dash, "DreamStay Management Dashboard")
        self.assertContains(adm_dash, "Operations")
        self.assertContains(adm_dash, "Go to Website")
        self.assertTrue(adm_dash.wsgi_request.admin_user.is_authenticated)
        self.assertTrue(adm_dash.wsgi_request.customer_user.is_authenticated)

        # 5. Admin confirms the booking & assigns Room 101
        same_browser.post(reverse("admin_booking_action", args=[b_neha.id]), {
            "action": "confirm",
            "room_id": str(self.deluxe_101.id),
        })
        b_neha.refresh_from_db()
        self.assertEqual(b_neha.booking_status, "confirmed")
        self.assertEqual(b_neha.assigned_room_id, self.deluxe_101.id)

        # 6. Admin clicks "Go to Website" -> returns to EXACT same booking confirmation page
        #    with UPDATED status, NO admin navigation, Admin STILL logged in!
        return_resp = same_browser.get(reverse("go_to_website"), follow=True)
        self.assertEqual(return_resp.redirect_chain[-1][0], conf_url)
        self.assertContains(return_resp, "CONFIRMED")
        self.assertContains(return_resp, "Room 101")
        self.assertContains(return_resp, "Bengaluru")
        self.assertContains(return_resp, "Quiet floor")
        self.assertNotContains(return_resp, "ADMIN DASHBOARD")
        self.assertNotContains(return_resp, "ADMIN CONSOLE")

        # Admin is STILL logged in without re-authenticating!
        adm_again = same_browser.get(reverse("admin_dashboard"))
        self.assertEqual(adm_again.status_code, 200)
        self.assertTrue(adm_again.wsgi_request.admin_user.is_authenticated)

        # Customer-facing website preserves customer menu ONLY (no admin links)
        for page in ["home", "rooms", "dashboard", "my_bookings", "restaurant", "bangalore_guide"]:
            p = same_browser.get(reverse(page))
            self.assertEqual(p.status_code, 200)
            self.assertContains(p, "My Dashboard" if page == "bangalore_guide" else "MY DASHBOARD")
            self.assertNotContains(p, "ADMIN DASHBOARD")
            self.assertNotContains(p, "Admin Dashboard")
            self.assertNotContains(p, "ADMIN CONSOLE")
            # AI assistant still present everywhere!
            self.assertContains(p, "dsAiPanel")

        # 7. While logged in as Admin, Customer Login is still accessible directly
        cust_login_page = same_browser.get(reverse("login"))
        self.assertEqual(cust_login_page.status_code, 200)
        self.assertContains(cust_login_page, "Customer Login")
        self.assertTrue(cust_login_page.wsgi_request.admin_user.is_authenticated)

        # 8. Admin logout does NOT log out Customer!
        same_browser.get(reverse("admin_logout"))
        after_adm_out_cust = same_browser.get(reverse("dashboard"))
        self.assertEqual(after_adm_out_cust.status_code, 200)
        self.assertTrue(after_adm_out_cust.wsgi_request.customer_user.is_authenticated)
        self.assertFalse(after_adm_out_cust.wsgi_request.admin_user.is_authenticated)

        # 9. Admin Django Console (/admin/) works independently while Customer is logged in!
        self._admin_login(same_browser, "hoteladmin", "AdminPassword123")
        dj_admin = same_browser.get("/admin/")
        self.assertEqual(dj_admin.status_code, 200)
        self.assertTrue(dj_admin.wsgi_request.admin_user.is_authenticated)
        self.assertTrue(dj_admin.wsgi_request.customer_user.is_authenticated)

        # 10. Customer logout does NOT log out Admin!
        same_browser.get(reverse("logout"))
        after_cust_out_adm = same_browser.get(reverse("admin_dashboard"))
        self.assertEqual(after_cust_out_adm.status_code, 200)
        self.assertTrue(after_cust_out_adm.wsgi_request.admin_user.is_authenticated)
        self.assertFalse(after_cust_out_adm.wsgi_request.customer_user.is_authenticated)

        # Visiting /dashboard/ as Admin (without customer session) redirects to Customer Login
        admin_tries_cust_dash = same_browser.get(reverse("dashboard"))
        self.assertEqual(admin_tries_cust_dash.status_code, 302)
        self.assertIn("/login/", admin_tries_cust_dash.url)

        # AI assistant chat still responds properly with active Admin session
        ai_resp = same_browser.post(
            reverse("ai_assistant_chat"),
            data=json.dumps({"messages": [{"role": "user", "content": "How to book a room?"}]}),
            content_type="application/json",
        )
        self.assertEqual(ai_resp.status_code, 200)
        self.assertIn("check availability", ai_resp.json()["reply"].lower())

    def test_11_footer_emergency_login_and_rooms_heading_font_size(self):
        client = Client()
        for url_name in ["home", "rooms", "about", "services", "gallery", "restaurant", "contact", "bangalore_guide"]:
            resp = client.get(reverse(url_name))
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, "EMERGENCY LOGIN")
            self.assertContains(resp, reverse("admin_login"))
            self.assertContains(resp, reverse("login"))

        avail = client.get(reverse("availability_search"))
        self.assertEqual(avail.status_code, 200)
        self.assertContains(avail, "Rooms for your stay")
        self.assertContains(avail, "font-size:clamp(22px,2.8vw,30px)")
        self.assertNotContains(avail, "font-size:clamp(28px,4vw,42px)")
