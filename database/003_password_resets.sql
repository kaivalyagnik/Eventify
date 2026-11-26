CREATE TABLE PASSWORD_RESETS (
 user_id NUMBER(19) CONSTRAINT pk_password_resets PRIMARY KEY,
 token_hash VARCHAR2(64) NOT NULL CONSTRAINT uq_password_resets_hash UNIQUE,
 requested_at TIMESTAMP NOT NULL,
 expires_at TIMESTAMP NOT NULL,
 CONSTRAINT fk_password_resets_user FOREIGN KEY (user_id) REFERENCES USERS(user_id) ON DELETE CASCADE
);
