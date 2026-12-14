-- Golden intake feed as a SQL source. Derived from invoice_feed.csv by build.py.
CREATE TABLE invoice_feed (INVOICE_ID VARCHAR, CUSTOMER_ID VARCHAR, CURRENCY VARCHAR, ISSUE_DATE VARCHAR, TOTAL_AMOUNT VARCHAR, BILLING_EMAIL VARCHAR, NOTES VARCHAR);
INSERT INTO invoice_feed VALUES
  ('201', '1', 'EUR', '2026-06-01', '120.00', 'ada.example@acme.example', 'Net 30'),
  ('202', '2', 'USD', '2026-06-02', '80.00', 'bo.sample@borealis.example', NULL),
  ('203', '3', 'GBP', '2026-06-03', NULL, 'ops@cobalt.example', 'Amount pending'),
  ('204', '1', '€', '2026-06-04', 'abc', 'ada.example@acme.example', 'Manual entry'),
  ('205', '2', 'USD', '2026-06-05', '45.50', 'bo.sample@borealis.example', 'Call +1-555-0199 about this invoice'),
  ('206', '3', 'GBP', '2026-06-06', '60.00', NULL, 'Contact cy.placeholder@example.org'),
  ('201', '1', 'EUR', '2026-06-01', '120.00', 'ada.example@acme.example', 'Net 30'),
  ('207', '1', 'EUR', 'not-a-date', '10.00', 'ada.example@acme.example', 'Backfill');
