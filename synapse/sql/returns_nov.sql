-- The deployment publishes this approved shape after pipeline load.
CREATE OR ALTER VIEW curated.returns_nov AS
SELECT r.return_id, r.order_id, r.return_date, r.reason, r.refund_amount, r.region
FROM curated.returns r JOIN curated.orders_nov o ON r.order_id = o.order_id AND r.region = o.region;
