-- The designer's copy of production (kopija.sh, 6.12.2026): its content
-- stays, its people go. Kept: the staff and the @example.com demo accounts;
-- every other account and what hangs on it goes (bookings, memberships,
-- the karton, gym trainings, messages: ON DELETE CASCADE), and what would
-- outlive it is deleted by hand (a payment's row keeps no user). The staff
-- keep a first name only, the owner (:owner, found by kopija.sh) is
-- trener@qmt.local as in the dev database; no password survives (build.py
-- sets dev ones); the bank account is the test one.
begin;
delete from users where not is_trainer and id <> :owner and email not like '%@example.com';
delete from payments where user_id is null;
delete from messages;
delete from acting_log;
delete from broadcasts;
delete from push_devices;
delete from push_keys;
update users set phone = '', birth_date = null, limitations = '', stripe_customer_id = null, height_cm = null,
       last_name = '', email = 'trener' || id || '@qmt.local'
 where (is_trainer or id = :owner) and email not like '%@example.com';
update users set email = 'trener@qmt.local', name = 'Vlasnik' where id = :owner;
update users set password_hash = null;
update payment_details set iban = 'HR1210010051863000160', recipient = 'Quality Movement Training DEMO';
commit;
