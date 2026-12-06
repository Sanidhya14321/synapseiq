from agent.sql_explain import explain_result, explain_sql


def test_explains_backend_tsql_without_bracket_noise():
    text = explain_sql("SELECT TOP (10) [region], SUM([net_amount]) AS [net] FROM [curated].[order_facts] "
                       "WHERE [region] = 'South' GROUP BY [region] ORDER BY [net] DESC")
    assert text == ("Reads curated.order_facts, keeps rows where region = 'South', groups by region, "
                    "computes the total of net_amount, sorts by net descending, returns at most 10 rows.")


def test_joins_counts_and_unparseable_sql():
    assert explain_sql("SELECT o.id, c.segment FROM curated.orders AS o JOIN curated.customers AS c ON o.c = c.c") == (
        "Reads curated.orders and curated.customers (1 join), returns o.id and c.segment.")
    assert explain_sql("SELECT COUNT(*) FROM curated.returns") == "Reads curated.returns, computes the number of rows."
    assert explain_sql("not sql (((") is None


def test_result_uses_every_statement_and_ignores_missing_sql():
    result = {"sql_statements": ["SELECT a FROM s.t", "SELECT b FROM s.u"]}
    assert len(explain_result(result)) == 2
    assert explain_result({"rows": []}) == [] and explain_result(None) == []
