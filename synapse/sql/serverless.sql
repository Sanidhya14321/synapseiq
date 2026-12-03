-- infra.deploy substitutes the Lake and MasterKey deployment parameters.
IF NOT EXISTS (SELECT 1 FROM sys.symmetric_keys WHERE name = '##MS_DatabaseMasterKey##')
    CREATE MASTER KEY ENCRYPTION BY PASSWORD = '$(MasterKey)';
GO
IF NOT EXISTS (SELECT 1 FROM sys.database_scoped_credentials WHERE name = 'WorkspaceIdentity')
    CREATE DATABASE SCOPED CREDENTIAL WorkspaceIdentity WITH IDENTITY = 'Managed Identity';
GO
IF NOT EXISTS (SELECT 1 FROM sys.external_data_sources WHERE name = 'RetailLake')
    CREATE EXTERNAL DATA SOURCE RetailLake
      WITH (LOCATION = 'https://$(Lake).dfs.core.windows.net/retail', CREDENTIAL = WorkspaceIdentity);
IF NOT EXISTS (SELECT 1 FROM sys.external_data_sources WHERE name = 'WorkLake')
    CREATE EXTERNAL DATA SOURCE WorkLake
      WITH (LOCATION = 'https://$(Lake).dfs.core.windows.net/work', CREDENTIAL = WorkspaceIdentity);
IF NOT EXISTS (SELECT 1 FROM sys.external_data_sources WHERE name = 'PublishedLake')
    CREATE EXTERNAL DATA SOURCE PublishedLake
      WITH (LOCATION = 'https://$(Lake).dfs.core.windows.net/published', CREDENTIAL = WorkspaceIdentity);
GO
IF NOT EXISTS (SELECT 1 FROM sys.external_file_formats WHERE name = 'RetailParquet')
    CREATE EXTERNAL FILE FORMAT RetailParquet WITH (FORMAT_TYPE = PARQUET);
GO
IF SCHEMA_ID('raw_retail') IS NULL EXEC ('CREATE SCHEMA raw_retail AUTHORIZATION dbo');
IF SCHEMA_ID('access_policy') IS NULL EXEC ('CREATE SCHEMA access_policy AUTHORIZATION dbo');
IF SCHEMA_ID('curated') IS NULL EXEC ('CREATE SCHEMA curated AUTHORIZATION dbo');
IF SCHEMA_ID('copilot_views') IS NULL EXEC ('CREATE SCHEMA copilot_views AUTHORIZATION dbo');
IF SCHEMA_ID('copilot_outputs') IS NULL EXEC ('CREATE SCHEMA copilot_outputs AUTHORIZATION dbo');
GO
IF OBJECT_ID('raw_retail.orders') IS NULL
    CREATE EXTERNAL TABLE raw_retail.orders (
        order_id BIGINT, customer_id BIGINT, order_date DATE,
        category VARCHAR(40) COLLATE Latin1_General_100_BIN2_UTF8,
        region VARCHAR(20) COLLATE Latin1_General_100_BIN2_UTF8, order_amount FLOAT
    ) WITH (LOCATION = 'seed/v1/orders.parquet', DATA_SOURCE = RetailLake, FILE_FORMAT = RetailParquet);
IF OBJECT_ID('raw_retail.returns') IS NULL
    CREATE EXTERNAL TABLE raw_retail.returns (
        return_id BIGINT, order_id BIGINT, return_date DATE,
        reason VARCHAR(40) COLLATE Latin1_General_100_BIN2_UTF8,
        refund_amount FLOAT, region VARCHAR(20) COLLATE Latin1_General_100_BIN2_UTF8
    ) WITH (LOCATION = 'seed/v1/returns.parquet', DATA_SOURCE = RetailLake, FILE_FORMAT = RetailParquet);
IF OBJECT_ID('raw_retail.customers') IS NULL
    CREATE EXTERNAL TABLE raw_retail.customers (
        customer_id BIGINT, segment VARCHAR(20) COLLATE Latin1_General_100_BIN2_UTF8,
        city VARCHAR(40) COLLATE Latin1_General_100_BIN2_UTF8, signup_date DATE,
        email VARCHAR(120) COLLATE Latin1_General_100_BIN2_UTF8,
        phone VARCHAR(30) COLLATE Latin1_General_100_BIN2_UTF8,
        region VARCHAR(20) COLLATE Latin1_General_100_BIN2_UTF8
    ) WITH (LOCATION = 'seed/v1/customers.parquet', DATA_SOURCE = RetailLake, FILE_FORMAT = RetailParquet);
IF OBJECT_ID('raw_retail.regions') IS NULL
    CREATE EXTERNAL TABLE raw_retail.regions (
        region_id BIGINT, region_name VARCHAR(20) COLLATE Latin1_General_100_BIN2_UTF8,
        country VARCHAR(40) COLLATE Latin1_General_100_BIN2_UTF8
    ) WITH (LOCATION = 'seed/v1/regions.parquet', DATA_SOURCE = RetailLake, FILE_FORMAT = RetailParquet);
GO
CREATE OR ALTER VIEW access_policy.scope AS
SELECT CAST('South' AS VARCHAR(20)) AS region WHERE IS_ROLEMEMBER('retail_south') = 1
UNION ALL SELECT 'North' WHERE IS_ROLEMEMBER('retail_north') = 1
UNION ALL SELECT 'East' WHERE IS_ROLEMEMBER('retail_east') = 1
UNION ALL SELECT 'West' WHERE IS_ROLEMEMBER('retail_west') = 1;
GO
CREATE OR ALTER VIEW curated.orders AS
SELECT o.order_id, o.customer_id, o.order_date, o.category, o.region, o.order_amount
FROM raw_retail.orders AS o WHERE o.region IN (SELECT region FROM access_policy.scope);
GO
CREATE OR ALTER VIEW curated.returns AS
SELECT r.return_id, r.order_id, r.return_date, r.reason, r.refund_amount, r.region
FROM raw_retail.returns AS r WHERE r.region IN (SELECT region FROM access_policy.scope);
GO
CREATE OR ALTER VIEW curated.customers AS
SELECT c.customer_id, c.segment, c.city, c.signup_date, c.region,
       CAST('masked' AS VARCHAR(120)) AS email, CAST('masked' AS VARCHAR(30)) AS phone
FROM raw_retail.customers AS c WHERE c.region IN (SELECT region FROM access_policy.scope);
GO
CREATE OR ALTER VIEW curated.regions AS
SELECT region_id, region_name, country, region_name AS region
FROM raw_retail.regions WHERE region_name IN (SELECT region FROM access_policy.scope);
GO
CREATE OR ALTER VIEW curated.orders_nov AS
SELECT order_id, customer_id, order_date, category, region, order_amount
FROM curated.orders WHERE order_date >= '20261101' AND order_date < '20261201';
GO
CREATE OR ALTER VIEW curated.order_reviews AS
SELECT review_id, order_id, region, decision
FROM OPENROWSET(BULK 'order_reviews/*.csv', DATA_SOURCE='PublishedLake', FORMAT='CSV',
                PARSER_VERSION='2.0')
WITH (review_id VARCHAR(36), order_id BIGINT, region VARCHAR(20), decision VARCHAR(10)) AS reviews
WHERE order_id > 0 AND region IN (SELECT region FROM access_policy.scope);
GO
