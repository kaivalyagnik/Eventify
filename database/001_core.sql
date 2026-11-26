CREATE TABLE USERS (
    user_id NUMBER(19),
    full_name VARCHAR2(150) NOT NULL,
    email VARCHAR2(254) NOT NULL,
    phone_number VARCHAR2(20),
    password_hash VARCHAR2(255) NOT NULL,
    account_status VARCHAR2(20) NOT NULL,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL,

    CONSTRAINT pk_users PRIMARY KEY (user_id),
    CONSTRAINT uq_users_email UNIQUE (email),
    CONSTRAINT uq_users_phone UNIQUE (phone_number),

    CONSTRAINT ck_users_status
        CHECK (account_status IN (
            'ACTIVE', 'SUSPENDED', 'DEACTIVATED'
        ))
);

CREATE TABLE ATTENDEES (
    attendee_id NUMBER(19),
    date_of_birth DATE,
    preferences CLOB,

    CONSTRAINT pk_attendees PRIMARY KEY (attendee_id),

    CONSTRAINT fk_attendees_user
        FOREIGN KEY (attendee_id)
        REFERENCES USERS(user_id)
        ON DELETE CASCADE,

    CONSTRAINT ck_attendees_preferences
        CHECK (preferences IS JSON)
);

CREATE TABLE ORGANIZERS (
    organizer_id NUMBER(19),
    organization_name VARCHAR2(200),
    organization_description VARCHAR2(1000),
    verification_status VARCHAR2(20) NOT NULL,
    verified_at TIMESTAMP,

    CONSTRAINT pk_organizers PRIMARY KEY (organizer_id),

    CONSTRAINT fk_organizers_user
        FOREIGN KEY (organizer_id)
        REFERENCES USERS(user_id)
        ON DELETE CASCADE,

    CONSTRAINT ck_organizers_status
        CHECK (verification_status IN (
            'PENDING', 'VERIFIED', 'REJECTED'
        ))
);

CREATE TABLE ADMINS (
    admin_id NUMBER(19),
    admin_level VARCHAR2(20) NOT NULL,
    created_at TIMESTAMP NOT NULL,

    CONSTRAINT pk_admins PRIMARY KEY (admin_id),

    CONSTRAINT fk_admins_user
        FOREIGN KEY (admin_id)
        REFERENCES USERS(user_id)
        ON DELETE CASCADE,

    CONSTRAINT ck_admins_level
        CHECK (admin_level IN (
            'SUPER_ADMIN', 'ADMIN', 'SUPPORT'
        ))
);

CREATE TABLE CATEGORIES (
    category_id NUMBER(19),
    parent_category_id NUMBER(19),
    category_name VARCHAR2(100) NOT NULL,
    description VARCHAR2(500),
    is_active NUMBER(1) NOT NULL,

    CONSTRAINT pk_categories PRIMARY KEY (category_id),

    CONSTRAINT fk_categories_parent
        FOREIGN KEY (parent_category_id)
        REFERENCES CATEGORIES(category_id)
        ON DELETE SET NULL,

    CONSTRAINT uq_categories_name
        UNIQUE (parent_category_id, category_name),

    CONSTRAINT ck_categories_active
        CHECK (is_active IN (0, 1)),

    CONSTRAINT ck_categories_not_self
        CHECK (
            parent_category_id IS NULL
            OR parent_category_id <> category_id
        )
);

CREATE TABLE VENUES (
    venue_id NUMBER(19),
    venue_name VARCHAR2(200) NOT NULL,
    address VARCHAR2(500) NOT NULL,
    city VARCHAR2(100) NOT NULL,
    state VARCHAR2(100) NOT NULL,
    postal_code VARCHAR2(15),
    latitude NUMBER(10,7),
    longitude NUMBER(10,7),
    capacity NUMBER(10) NOT NULL,
    contact_number VARCHAR2(20),
    accessibility_info VARCHAR2(1000),

    CONSTRAINT pk_venues PRIMARY KEY (venue_id),

    CONSTRAINT ck_venues_capacity
        CHECK (capacity > 0),

    CONSTRAINT ck_venues_latitude
        CHECK (latitude BETWEEN -90 AND 90),

    CONSTRAINT ck_venues_longitude
        CHECK (longitude BETWEEN -180 AND 180)
);

CREATE TABLE EVENTS (
    event_id NUMBER(19),
    organizer_id NUMBER(19) NOT NULL,
    category_id NUMBER(19) NOT NULL,
    venue_id NUMBER(19) NOT NULL,
    reviewed_by_admin_id NUMBER(19),

    event_title VARCHAR2(200) NOT NULL,
    description CLOB NOT NULL,
    event_image_url VARCHAR2(1000),

    start_datetime TIMESTAMP NOT NULL,
    end_datetime TIMESTAMP NOT NULL,
    booking_start_datetime TIMESTAMP NOT NULL,
    booking_end_datetime TIMESTAMP NOT NULL,

    event_status VARCHAR2(25) NOT NULL,
    cancellation_reason VARCHAR2(1000),
    rejection_reason VARCHAR2(1000),
    reviewed_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL,

    CONSTRAINT pk_events PRIMARY KEY (event_id),

    CONSTRAINT fk_events_organizer
        FOREIGN KEY (organizer_id)
        REFERENCES ORGANIZERS(organizer_id),

    CONSTRAINT fk_events_category
        FOREIGN KEY (category_id)
        REFERENCES CATEGORIES(category_id),

    CONSTRAINT fk_events_venue
        FOREIGN KEY (venue_id)
        REFERENCES VENUES(venue_id),

    CONSTRAINT fk_events_admin
        FOREIGN KEY (reviewed_by_admin_id)
        REFERENCES ADMINS(admin_id)
        ON DELETE SET NULL,

    CONSTRAINT ck_events_dates
        CHECK (end_datetime > start_datetime),

    CONSTRAINT ck_events_booking_dates
        CHECK (
            booking_end_datetime > booking_start_datetime
        ),

    CONSTRAINT ck_events_status
        CHECK (event_status IN (
            'DRAFT',
            'PENDING_APPROVAL',
            'PUBLISHED',
            'ONGOING',
            'COMPLETED',
            'CANCELLED',
            'POSTPONED',
            'REJECTED'
        )),

    CONSTRAINT ck_events_cancellation
        CHECK (
            event_status <> 'CANCELLED'
            OR cancellation_reason IS NOT NULL
        ),

    CONSTRAINT ck_events_rejection
        CHECK (
            event_status <> 'REJECTED'
            OR rejection_reason IS NOT NULL
        )
);

CREATE TABLE TICKET_TYPES (
    ticket_type_id NUMBER(19),
    event_id NUMBER(19) NOT NULL,
    ticket_type_name VARCHAR2(100) NOT NULL,
    description VARCHAR2(500),
    price NUMBER(12,2) NOT NULL,
    total_quantity NUMBER(10) NOT NULL,
    max_per_booking NUMBER(5) NOT NULL,
    sales_start_datetime TIMESTAMP NOT NULL,
    sales_end_datetime TIMESTAMP NOT NULL,
    is_active NUMBER(1) NOT NULL,

    CONSTRAINT pk_ticket_types
        PRIMARY KEY (ticket_type_id),

    CONSTRAINT fk_ticket_types_event
        FOREIGN KEY (event_id)
        REFERENCES EVENTS(event_id)
        ON DELETE CASCADE,

    CONSTRAINT uq_ticket_types_name
        UNIQUE (event_id, ticket_type_name),

    CONSTRAINT ck_ticket_types_price
        CHECK (price >= 0),

    CONSTRAINT ck_ticket_types_quantity
        CHECK (total_quantity > 0),

    CONSTRAINT ck_ticket_types_max
        CHECK (
            max_per_booking > 0
            AND max_per_booking <= total_quantity
        ),

    CONSTRAINT ck_ticket_types_sales
        CHECK (
            sales_end_datetime > sales_start_datetime
        ),

    CONSTRAINT ck_ticket_types_active
        CHECK (is_active IN (0, 1))
);

CREATE TABLE DISCOUNT_CODES (
    discount_code_id NUMBER(19),
    event_id NUMBER(19),
    created_by_organizer_id NUMBER(19) NOT NULL,

    code VARCHAR2(50) NOT NULL,
    discount_type VARCHAR2(20) NOT NULL,
    discount_value NUMBER(12,2) NOT NULL,
    minimum_booking_amount NUMBER(12,2) NOT NULL,
    maximum_discount_amount NUMBER(12,2),
    usage_limit NUMBER(10),
    usage_count NUMBER(10) NOT NULL,
    valid_from TIMESTAMP NOT NULL,
    valid_until TIMESTAMP NOT NULL,
    is_active NUMBER(1) NOT NULL,

    CONSTRAINT pk_discount_codes
        PRIMARY KEY (discount_code_id),

    CONSTRAINT fk_discount_codes_event
        FOREIGN KEY (event_id)
        REFERENCES EVENTS(event_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_discount_codes_organizer
        FOREIGN KEY (created_by_organizer_id)
        REFERENCES ORGANIZERS(organizer_id),

    CONSTRAINT uq_discount_codes_code
        UNIQUE (code),

    CONSTRAINT ck_discount_codes_type
        CHECK (
            discount_type IN ('PERCENT', 'FIXED')
        ),

    CONSTRAINT ck_discount_codes_value
        CHECK (
            (
                discount_type = 'PERCENT'
                AND discount_value > 0
                AND discount_value <= 100
            )
            OR
            (
                discount_type = 'FIXED'
                AND discount_value > 0
            )
        ),

    CONSTRAINT ck_discount_codes_min
        CHECK (minimum_booking_amount >= 0),

    CONSTRAINT ck_discount_codes_max
        CHECK (
            maximum_discount_amount IS NULL
            OR maximum_discount_amount > 0
        ),

    CONSTRAINT ck_discount_codes_usage
        CHECK (
            usage_count >= 0
            AND (
                usage_limit IS NULL
                OR (
                    usage_limit > 0
                    AND usage_count <= usage_limit
                )
            )
        ),

    CONSTRAINT ck_discount_codes_dates
        CHECK (valid_until > valid_from),

    CONSTRAINT ck_discount_codes_active
        CHECK (is_active IN (0, 1))
);

CREATE TABLE BOOKINGS (
    booking_id NUMBER(19),
    attendee_id NUMBER(19) NOT NULL,
    event_id NUMBER(19) NOT NULL,
    discount_code_id NUMBER(19),

    booking_reference VARCHAR2(50) NOT NULL,
    booking_datetime TIMESTAMP NOT NULL,
    booking_status VARCHAR2(25) NOT NULL,

    subtotal_amount NUMBER(12,2) NOT NULL,
    discount_amount NUMBER(12,2) NOT NULL,
    platform_fee NUMBER(12,2) NOT NULL,
    tax_amount NUMBER(12,2) NOT NULL,
    currency CHAR(3) NOT NULL,
    expires_at TIMESTAMP,

    CONSTRAINT pk_bookings PRIMARY KEY (booking_id),

    CONSTRAINT fk_bookings_attendee
        FOREIGN KEY (attendee_id)
        REFERENCES ATTENDEES(attendee_id),

    CONSTRAINT fk_bookings_event
        FOREIGN KEY (event_id)
        REFERENCES EVENTS(event_id),

    CONSTRAINT fk_bookings_discount
        FOREIGN KEY (discount_code_id)
        REFERENCES DISCOUNT_CODES(discount_code_id)
        ON DELETE SET NULL,

    CONSTRAINT uq_bookings_reference
        UNIQUE (booking_reference),

    CONSTRAINT ck_bookings_status
        CHECK (booking_status IN (
            'PENDING_PAYMENT',
            'CONFIRMED',
            'CANCELLED',
            'EXPIRED',
            'FAILED',
            'PARTIALLY_REFUNDED',
            'REFUNDED'
        )),

    CONSTRAINT ck_bookings_amounts
        CHECK (
            subtotal_amount >= 0
            AND discount_amount >= 0
            AND discount_amount <= subtotal_amount
            AND platform_fee >= 0
            AND tax_amount >= 0
        ),

    CONSTRAINT ck_bookings_expiry
        CHECK (
            expires_at IS NULL
            OR expires_at > booking_datetime
        )
);

CREATE TABLE TICKETS (
    ticket_id NUMBER(19),
    booking_id NUMBER(19) NOT NULL,
    ticket_type_id NUMBER(19) NOT NULL,
    ticket_code VARCHAR2(60) NOT NULL,
    qr_token VARCHAR2(128),
    ticket_price NUMBER(12,2) NOT NULL,
    ticket_status VARCHAR2(20) NOT NULL,
    issued_at TIMESTAMP,
    cancelled_at TIMESTAMP,

    CONSTRAINT pk_tickets PRIMARY KEY (ticket_id),

    CONSTRAINT fk_tickets_booking FOREIGN KEY (booking_id)
        REFERENCES BOOKINGS(booking_id),

    CONSTRAINT fk_tickets_type FOREIGN KEY (ticket_type_id)
        REFERENCES TICKET_TYPES(ticket_type_id),

    CONSTRAINT uq_tickets_code
        UNIQUE (ticket_code),

    CONSTRAINT uq_tickets_qr
        UNIQUE (qr_token),

    CONSTRAINT ck_tickets_price
        CHECK (ticket_price >= 0),

    CONSTRAINT ck_tickets_status
        CHECK (ticket_status IN (
            'RESERVED',
            'VALID',
            'USED',
            'CANCELLED',
            'REFUNDED',
            'EXPIRED'
        )),

    CONSTRAINT ck_tickets_issued
        CHECK (
            ticket_status NOT IN ('VALID', 'USED')
            OR (
                qr_token IS NOT NULL
                AND issued_at IS NOT NULL
            )
        )
);

CREATE TABLE PAYMENTS (
    payment_id NUMBER(19),
    booking_id NUMBER(19) NOT NULL,
    payment_reference VARCHAR2(60) NOT NULL,
    payment_gateway VARCHAR2(50) NOT NULL,
    gateway_transaction_id VARCHAR2(150),
    amount NUMBER(12,2) NOT NULL,
    currency CHAR(3) NOT NULL,
    payment_method VARCHAR2(50),
    payment_status VARCHAR2(20) NOT NULL,
    initiated_at TIMESTAMP NOT NULL,
    completed_at TIMESTAMP,
    failure_reason VARCHAR2(1000),

    CONSTRAINT pk_payments PRIMARY KEY (payment_id),

    CONSTRAINT fk_payments_booking
        FOREIGN KEY (booking_id)
        REFERENCES BOOKINGS(booking_id),

    CONSTRAINT uq_payments_reference
        UNIQUE (payment_reference),

    CONSTRAINT uq_payments_gateway_transaction
        UNIQUE (payment_gateway, gateway_transaction_id),

    CONSTRAINT ck_payments_amount
        CHECK (amount >= 0),

    CONSTRAINT ck_payments_status
        CHECK (payment_status IN (
            'PENDING',
            'PROCESSING',
            'SUCCESS',
            'FAILED',
            'CANCELLED'
        )),

    CONSTRAINT ck_payments_dates
        CHECK (
            completed_at IS NULL
            OR completed_at >= initiated_at
        )
);

CREATE TABLE REFUNDS (
    refund_id NUMBER(19),
    payment_id NUMBER(19) NOT NULL,
    ticket_id NUMBER(19),
    initiated_by_admin_id NUMBER(19),

    refund_reference VARCHAR2(60) NOT NULL,
    idempotency_key VARCHAR2(128) NOT NULL,
    refund_amount NUMBER(12,2) NOT NULL,
    refund_reason VARCHAR2(1000) NOT NULL,
    refund_status VARCHAR2(25) NOT NULL,
    gateway_refund_id VARCHAR2(150),
    attempt_count NUMBER(5) NOT NULL,
    initiated_at TIMESTAMP NOT NULL,
    completed_at TIMESTAMP,
    failure_reason VARCHAR2(1000),

    CONSTRAINT pk_refunds PRIMARY KEY (refund_id),

    CONSTRAINT fk_refunds_payment
        FOREIGN KEY (payment_id)
        REFERENCES PAYMENTS(payment_id),

    CONSTRAINT fk_refunds_ticket
        FOREIGN KEY (ticket_id)
        REFERENCES TICKETS(ticket_id),

    CONSTRAINT fk_refunds_admin
        FOREIGN KEY (initiated_by_admin_id)
        REFERENCES ADMINS(admin_id)
        ON DELETE SET NULL,

    CONSTRAINT uq_refunds_reference
        UNIQUE (refund_reference),

    CONSTRAINT uq_refunds_idempotency
        UNIQUE (idempotency_key),

    CONSTRAINT uq_refunds_gateway
        UNIQUE (gateway_refund_id),

    CONSTRAINT ck_refunds_amount
        CHECK (refund_amount > 0),

    CONSTRAINT ck_refunds_attempts
        CHECK (attempt_count >= 0),

    CONSTRAINT ck_refunds_status
        CHECK (refund_status IN (
            'PENDING',
            'PROCESSING',
            'COMPLETED',
            'FAILED',
            'ESCALATED',
            'UNDER_REVIEW',
            'REJECTED'
        )),

    CONSTRAINT ck_refunds_dates
        CHECK (
            completed_at IS NULL
            OR completed_at >= initiated_at
        )
);

CREATE TABLE CHECKINS (
    checkin_id NUMBER(19),
    ticket_id NUMBER(19) NOT NULL,
    checked_in_by NUMBER(19),
    checkin_datetime TIMESTAMP NOT NULL,
    checkin_status VARCHAR2(20) NOT NULL,
    checkin_location VARCHAR2(200),
    notes VARCHAR2(500),

    CONSTRAINT pk_checkins PRIMARY KEY (checkin_id),

    CONSTRAINT fk_checkins_ticket
        FOREIGN KEY (ticket_id)
        REFERENCES TICKETS(ticket_id),

    CONSTRAINT fk_checkins_user
        FOREIGN KEY (checked_in_by)
        REFERENCES USERS(user_id)
        ON DELETE SET NULL,

    CONSTRAINT uq_checkins_ticket
        UNIQUE (ticket_id),

    CONSTRAINT ck_checkins_status
        CHECK (checkin_status IN (
            'SUCCESS', 'REVERSED'
        ))
);

CREATE TABLE REVIEWS (
    review_id NUMBER(19),
    attendee_id NUMBER(19) NOT NULL,
    event_id NUMBER(19) NOT NULL,
    rating NUMBER(1) NOT NULL,
    review_title VARCHAR2(200),
    review_text VARCHAR2(2000),
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL,

    CONSTRAINT pk_reviews PRIMARY KEY (review_id),

    CONSTRAINT fk_reviews_attendee
        FOREIGN KEY (attendee_id)
        REFERENCES ATTENDEES(attendee_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_reviews_event
        FOREIGN KEY (event_id)
        REFERENCES EVENTS(event_id)
        ON DELETE CASCADE,

    CONSTRAINT uq_reviews_attendee_event
        UNIQUE (attendee_id, event_id),

    CONSTRAINT ck_reviews_rating
        CHECK (rating BETWEEN 1 AND 5)
);

CREATE TABLE WISHLISTS (
    wishlist_id NUMBER(19),
    attendee_id NUMBER(19) NOT NULL,
    event_id NUMBER(19) NOT NULL,
    added_at TIMESTAMP NOT NULL,

    CONSTRAINT pk_wishlists PRIMARY KEY (wishlist_id),

    CONSTRAINT fk_wishlists_attendee
        FOREIGN KEY (attendee_id)
        REFERENCES ATTENDEES(attendee_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_wishlists_event
        FOREIGN KEY (event_id)
        REFERENCES EVENTS(event_id)
        ON DELETE CASCADE,

    CONSTRAINT uq_wishlists_attendee_event
        UNIQUE (attendee_id, event_id)
);

CREATE TABLE WAITLISTS (
    waitlist_id NUMBER(19),
    attendee_id NUMBER(19),
    guest_email VARCHAR2(254),
    ticket_type_id NUMBER(19) NOT NULL,
    quantity_requested NUMBER(5) NOT NULL,
    joined_at TIMESTAMP NOT NULL,
    waitlist_status VARCHAR2(20) NOT NULL,
    offered_at TIMESTAMP,
    offer_expires_at TIMESTAMP,
    fulfilled_at TIMESTAMP,

    CONSTRAINT pk_waitlists PRIMARY KEY (waitlist_id),

    CONSTRAINT fk_waitlists_attendee
        FOREIGN KEY (attendee_id)
        REFERENCES ATTENDEES(attendee_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_waitlists_ticket_type
        FOREIGN KEY (ticket_type_id)
        REFERENCES TICKET_TYPES(ticket_type_id)
        ON DELETE CASCADE,

    CONSTRAINT ck_waitlists_identity
        CHECK (
            (
                attendee_id IS NOT NULL
                AND guest_email IS NULL
            )
            OR
            (
                attendee_id IS NULL
                AND guest_email IS NOT NULL
            )
        ),

    CONSTRAINT ck_waitlists_quantity
        CHECK (quantity_requested > 0),

    CONSTRAINT ck_waitlists_status
        CHECK (waitlist_status IN (
            'WAITING',
            'OFFERED',
            'FULFILLED',
            'EXPIRED',
            'CANCELLED'
        )),

    CONSTRAINT ck_waitlists_dates
        CHECK (
            offer_expires_at IS NULL
            OR (
                offered_at IS NOT NULL
                AND offer_expires_at > offered_at
            )
        )
);

CREATE TABLE CO_ORGANIZERS (
    co_organizer_id NUMBER(19),
    event_id NUMBER(19) NOT NULL,
    organizer_id NUMBER(19) NOT NULL,
    assigned_by NUMBER(19),
    assigned_role VARCHAR2(50) NOT NULL,
    permissions CLOB,
    assigned_at TIMESTAMP NOT NULL,
    invitation_status VARCHAR2(20) NOT NULL,
    CONSTRAINT pk_co_organizers PRIMARY KEY (co_organizer_id),
    CONSTRAINT uq_co_organizers_pair UNIQUE (event_id, organizer_id),
    CONSTRAINT fk_co_organizers_event FOREIGN KEY (event_id)
        REFERENCES EVENTS(event_id) ON DELETE CASCADE,
    CONSTRAINT fk_co_organizers_organizer FOREIGN KEY (organizer_id)
        REFERENCES ORGANIZERS(organizer_id),
    CONSTRAINT fk_co_organizers_assigner FOREIGN KEY (assigned_by)
        REFERENCES ORGANIZERS(organizer_id) ON DELETE SET NULL,
    CONSTRAINT ck_co_organizers_permissions CHECK (permissions IS JSON),
    CONSTRAINT ck_co_organizers_invitation CHECK
        (invitation_status IN ('PENDING', 'ACCEPTED', 'DECLINED', 'REVOKED'))
);

CREATE TABLE NOTIFICATIONS (
    notification_id NUMBER(19),
    user_id NUMBER(19) NOT NULL,
    event_id NUMBER(19),
    notification_type VARCHAR2(50) NOT NULL,
    title VARCHAR2(200) NOT NULL,
    message CLOB NOT NULL,
    channel VARCHAR2(20) NOT NULL,
    delivery_status VARCHAR2(20) NOT NULL,
    created_at TIMESTAMP NOT NULL,
    sent_at TIMESTAMP,
    read_at TIMESTAMP,
    CONSTRAINT pk_notifications PRIMARY KEY (notification_id),
    CONSTRAINT fk_notifications_user FOREIGN KEY (user_id)
        REFERENCES USERS(user_id) ON DELETE CASCADE,
    CONSTRAINT fk_notifications_event FOREIGN KEY (event_id)
        REFERENCES EVENTS(event_id) ON DELETE SET NULL,
    CONSTRAINT ck_notifications_channel CHECK
        (channel IN ('IN_APP', 'EMAIL', 'SMS', 'PUSH')),
    CONSTRAINT ck_notifications_delivery CHECK
        (delivery_status IN ('PENDING', 'SENT', 'DELIVERED', 'FAILED')),
    CONSTRAINT ck_notifications_sent CHECK
        (sent_at IS NULL OR sent_at >= created_at),
    CONSTRAINT ck_notifications_read CHECK
        (read_at IS NULL OR read_at >= created_at)
);

CREATE TABLE AUDIT_LOGS (
    audit_log_id NUMBER(19),
    actor_user_id NUMBER(19),
    action_type VARCHAR2(50) NOT NULL,
    entity_type VARCHAR2(50) NOT NULL,
    entity_id NUMBER(19) NOT NULL,
    old_values CLOB,
    new_values CLOB,
    ip_address VARCHAR2(45),
    created_at TIMESTAMP NOT NULL,
    CONSTRAINT pk_audit_logs PRIMARY KEY (audit_log_id),
    CONSTRAINT fk_audit_logs_actor FOREIGN KEY (actor_user_id)
        REFERENCES USERS(user_id) ON DELETE SET NULL,
    CONSTRAINT ck_audit_logs_old CHECK (old_values IS JSON),
    CONSTRAINT ck_audit_logs_new CHECK (new_values IS JSON)
);