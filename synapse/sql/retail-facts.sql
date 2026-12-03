CREATE OR ALTER VIEW curated.order_facts AS
SELECT o.order_id, o.category, o.region, o.order_date, c.segment, d.country, o.order_amount,
       COALESCE(r.refund_amount, 0) AS refund_amount,
       o.order_amount - COALESCE(r.refund_amount, 0) AS net_amount,
       CASE WHEN r.order_id IS NULL THEN 0 ELSE 1 END AS returned_flag,
       COALESCE(r.return_count, 0) AS return_count
FROM curated.orders AS o
JOIN curated.customers AS c ON c.customer_id = o.customer_id AND c.region = o.region
JOIN curated.regions AS d ON d.region_name = o.region
LEFT JOIN (
    SELECT order_id, region, SUM(refund_amount) AS refund_amount, COUNT_BIG(*) AS return_count
    FROM curated.returns GROUP BY order_id, region
) AS r ON r.order_id = o.order_id AND r.region = o.region;
GO
CREATE OR ALTER VIEW curated.return_facts AS
SELECT r.return_id, r.order_id, r.return_date, r.reason, r.refund_amount, r.region,
       o.category, c.segment, d.country
FROM curated.returns AS r
JOIN curated.orders AS o ON o.order_id = r.order_id AND o.region = r.region
JOIN curated.customers AS c ON c.customer_id = o.customer_id AND c.region = o.region
JOIN curated.regions AS d ON d.region_name = o.region;
GO
CREATE OR ALTER VIEW curated.model_training AS
SELECT order_id, category, region, order_date, order_amount, returned_flag
FROM curated.order_facts WHERE order_date < '20261101';
GO
