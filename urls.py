from django.urls import path
from . import views

urlpatterns = [

    # =========================
    # AI ASSISTANT
    # =========================
    path('ai-assistant/chat/', views.ai_assistant_chat, name='ai_assistant_chat'),

    # =========================
    # MAIN PAGES
    # =========================
    path('', views.home, name='home'),
    path('rooms/', views.rooms, name='rooms'),
    path('about/', views.about, name='about'),
    path('services/', views.services, name='services'),
    path('contact/', views.contact, name='contact'),
    path('gallery/', views.gallery, name='gallery'),
    path('bangalore-guide/', views.bangalore_guide, name='bangalore_guide'),

    # =========================
    # USER ACCOUNT & DUAL LOGIN
    # =========================
    path('register/', views.register, name='register'),
    path('login/', views.user_login, name='login'),
    path('customer-login/', views.user_login, name='customer_login'),
    path('admin-login/', views.admin_login, name='admin_login'),
    path('admin-logout/', views.admin_logout, name='admin_logout'),
    path('go-to-website/', views.go_to_website, name='go_to_website'),
    path('logout/', views.user_logout, name='logout'),
    path('profile/', views.profile, name='profile'),
    path('notifications/', views.notifications_view, name='notifications'),
    path(
        'notifications/<int:notification_id>/read/',
        views.mark_notification_read,
        name='mark_notification_read',
    ),
    path(
        'notifications/read-all/',
        views.mark_all_notifications_read,
        name='mark_all_notifications_read',
    ),

    # =========================
    # HOTEL BOOKING & REFUNDS
    # =========================
    path('availability/', views.availability_search, name='availability_search'),
    path('booking/', views.booking, name='booking'),
    path(
        'check-availability/<int:room_id>/',
        views.check_availability,
        name='check_availability',
    ),
    path(
        'booking-confirmation/',
        views.booking_confirmation,
        name='booking_confirmation',
    ),
    path(
        'booking-confirmation/<int:booking_id>/',
        views.booking_confirmation_detail,
        name='booking_confirmation_detail',
    ),
    path(
        'booking-details/<int:booking_id>/',
        views.booking_confirmation_detail,
        name='booking_details',
    ),
    path('my-bookings/', views.my_bookings, name='my_bookings'),
    path('check-in/<int:booking_id>/', views.check_in_booking, name='check_in_booking'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('cancel-booking/<int:booking_id>/', views.cancel_booking, name='cancel_booking'),
    path('refund-status/<int:booking_id>/', views.refund_status, name='refund_status'),
    path(
        'refund-status-live/<int:booking_id>/',
        views.refund_status_live,
        name='refund_status_live',
    ),
    path('reviews/', views.reviews, name='reviews'),
    path('add-review/', views.add_review, name='add_review'),

    # =========================
    # ADMIN DASHBOARD & MANAGEMENT
    # =========================
    path('admin-dashboard/', views.admin_dashboard, name='admin_dashboard'),
    path(
        'admin-dashboard/bookings/<int:booking_id>/action/',
        views.admin_booking_action,
        name='admin_booking_action',
    ),
    path(
        'admin-dashboard/food-orders/<int:order_id>/update/',
        views.admin_food_order_update,
        name='admin_food_order_update',
    ),
    path(
        'admin-dashboard/rooms/update/',
        views.admin_room_update,
        name='admin_room_update',
    ),
    path(
        'admin-dashboard/refunds/<int:refund_id>/action/',
        views.admin_refund_action,
        name='admin_refund_action',
    ),
    path(
        'admin-dashboard/reviews/<int:review_id>/delete/',
        views.admin_review_delete,
        name='admin_review_delete',
    ),
    path(
        'admin-dashboard/messages/<int:message_id>/action/',
        views.admin_message_action,
        name='admin_message_action',
    ),
    path(
        'admin-dashboard/transport/<int:transport_id>/update/',
        views.admin_transport_update,
        name='admin_transport_update',
    ),
    path(
        'admin-dashboard/payments/<int:booking_id>/mark-paid/',
        views.admin_mark_payment_paid,
        name='admin_mark_payment_paid',
    ),

    # =========================
    # PAYMENT
    # =========================
    path('payment/', views.payment, name='payment'),
    path('payment/<int:booking_id>/', views.payment, name='payment_for_booking'),
    path('payment-success/', views.payment_success, name='payment_success'),
    path('payment-success/<int:booking_id>/', views.payment_success, name='payment_success_for_booking'),

    # =========================
    # RESTAURANT
    # =========================
    path('restaurant/', views.restaurant, name='restaurant'),
    path('cart/', views.cart, name='cart'),
    path('add-to-cart/<int:food_id>/', views.add_to_cart, name='add_to_cart'),
    path('my-orders/', views.my_orders, name='my_orders'),
    path('order-details/<int:order_id>/', views.order_detail, name='order_detail'),
    path('decrease-cart/<int:food_id>/', views.decrease_cart, name='decrease_cart'),
    path('remove-from-cart/<int:food_id>/', views.remove_from_cart, name='remove_from_cart'),
    path('checkout/', views.checkout, name='checkout'),
    path('place-order/', views.place_order, name='place_order'),
    path('food-payment/<int:order_id>/', views.food_payment, name='food_payment'),
    path('food-payment-success/<int:order_id>/', views.food_payment_success, name='food_payment_success'),
    path('food-order-status/<int:order_id>/', views.food_order_status, name='food_order_status'),

    # =========================
    # TRANSPORT
    # =========================
    path('airport-van-booking/', views.airport_van_booking, name='airport_van_booking'),
]
