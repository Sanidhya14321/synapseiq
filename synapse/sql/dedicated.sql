IF SCHEMA_ID('curated') IS NULL EXEC ('CREATE SCHEMA curated AUTHORIZATION dbo');
IF SCHEMA_ID('access_policy') IS NULL EXEC ('CREATE SCHEMA access_policy AUTHORIZATION dbo');
IF DATABASE_PRINCIPAL_ID('$(South)') IS NULL CREATE USER [$(South)] FROM EXTERNAL PROVIDER;
IF DATABASE_PRINCIPAL_ID('$(North)') IS NULL CREATE USER [$(North)] FROM EXTERNAL PROVIDER;
IF OBJECT_ID('curated.customers') IS NULL
    CREATE TABLE curated.customers (
        customer_id BIGINT NOT NULL, segment VARCHAR(20), city VARCHAR(40), signup_date DATE,
        email VARCHAR(120) MASKED WITH (FUNCTION = 'email()'),
        phone VARCHAR(30) MASKED WITH (FUNCTION = 'default()'), region VARCHAR(20) NOT NULL
    ) WITH (DISTRIBUTION = ROUND_ROBIN, HEAP);
IF OBJECT_ID('curated.orders') IS NULL
    CREATE TABLE curated.orders (
        order_id BIGINT NOT NULL, customer_id BIGINT, order_date DATE, category VARCHAR(40),
        region VARCHAR(20) NOT NULL, order_amount FLOAT
    ) WITH (DISTRIBUTION = ROUND_ROBIN, HEAP);
IF OBJECT_ID('curated.returns') IS NULL
    CREATE TABLE curated.returns (
        return_id BIGINT NOT NULL, order_id BIGINT, return_date DATE, reason VARCHAR(40),
        refund_amount FLOAT, region VARCHAR(20) NOT NULL
    ) WITH (DISTRIBUTION = ROUND_ROBIN, HEAP);
IF OBJECT_ID('curated.regions') IS NULL
    CREATE TABLE curated.regions (region_id BIGINT, region_name VARCHAR(20) NOT NULL, country VARCHAR(40))
    WITH (DISTRIBUTION = REPLICATE, HEAP);
GO
IF OBJECT_ID('access_policy.regional_access') IS NULL
    CREATE TABLE access_policy.regional_access (principal NVARCHAR(128) NOT NULL, region VARCHAR(20) NOT NULL)
        WITH (DISTRIBUTION = REPLICATE, HEAP);
IF NOT EXISTS (SELECT 1 FROM access_policy.regional_access WHERE principal = '$(South)' AND region = 'South')
    INSERT INTO access_policy.regional_access VALUES ('$(South)', 'South');
IF NOT EXISTS (SELECT 1 FROM access_policy.regional_access WHERE principal = '$(North)' AND region = 'North')
    INSERT INTO access_policy.regional_access VALUES ('$(North)', 'North');
GO
IF OBJECT_ID('access_policy.region_filter') IS NULL
    EXEC ('CREATE FUNCTION access_policy.region_filter(@region VARCHAR(20))
    RETURNS TABLE WITH SCHEMABINDING AS RETURN
    SELECT 1 AS allowed WHERE USER_NAME() = ''dbo'' OR EXISTS (
        SELECT 1 FROM access_policy.regional_access WHERE principal = USER_NAME() AND region = @region
    )');
GO
IF NOT EXISTS (SELECT 1 FROM curated.customers)
    COPY INTO curated.customers FROM 'https://$(Lake).dfs.core.windows.net/retail/seed/v1/customers.csv'
      WITH (FILE_TYPE = 'CSV', FIRSTROW = 2, CREDENTIAL = (IDENTITY = 'Managed Identity'));
IF NOT EXISTS (SELECT 1 FROM curated.orders)
    COPY INTO curated.orders FROM 'https://$(Lake).dfs.core.windows.net/retail/seed/v1/orders.csv'
      WITH (FILE_TYPE = 'CSV', FIRSTROW = 2, CREDENTIAL = (IDENTITY = 'Managed Identity'));
IF NOT EXISTS (SELECT 1 FROM curated.returns)
    COPY INTO curated.returns FROM 'https://$(Lake).dfs.core.windows.net/retail/seed/v1/returns.csv'
      WITH (FILE_TYPE = 'CSV', FIRSTROW = 2, CREDENTIAL = (IDENTITY = 'Managed Identity'));
IF NOT EXISTS (SELECT 1 FROM curated.regions)
    COPY INTO curated.regions FROM 'https://$(Lake).dfs.core.windows.net/retail/seed/v1/regions.csv'
      WITH (FILE_TYPE = 'CSV', FIRSTROW = 2, CREDENTIAL = (IDENTITY = 'Managed Identity'));
GO
IF NOT EXISTS (SELECT 1 FROM sys.security_policies WHERE name = 'retail_region')
    EXEC ('CREATE SECURITY POLICY access_policy.retail_region
      ADD FILTER PREDICATE access_policy.region_filter(region) ON curated.customers,
      ADD FILTER PREDICATE access_policy.region_filter(region) ON curated.orders,
      ADD FILTER PREDICATE access_policy.region_filter(region) ON curated.returns,
      ADD FILTER PREDICATE access_policy.region_filter(region_name) ON curated.regions WITH (STATE = ON)');
GRANT SELECT ON SCHEMA::curated TO [$(South)];
GRANT SELECT ON SCHEMA::curated TO [$(North)];
