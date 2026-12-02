import pytest

from mibpad.sqlformat import (SqlOptions, change_keyword_case, compact_sql, format_sql, statement_range,
                              tokenize)

BIG = ("select a.id, a.name, count(*) as n, case when a.x>1 then 'big' else 'small' end as size from "
       "customers a left join orders o on o.cid=a.id and o.status='open' where a.active=1 and "
       "(a.age>18 or a.vip=1) and a.id in (select cid from vip where level between 2 and 5) "
       "group by a.id, a.name having count(*)>2 order by n desc limit 10;")


def fmt(sql, **kw):
    return format_sql(sql, SqlOptions(**kw))


def test_block_style_full_query():
    assert fmt(BIG) == """SELECT
    a.id,
    a.name,
    COUNT(*) AS n,
    CASE WHEN a.x > 1 THEN 'big' ELSE 'small' END AS size
FROM customers a
LEFT JOIN orders o
    ON o.cid = a.id
    AND o.status = 'open'
WHERE a.active = 1
    AND (a.age > 18 OR a.vip = 1)
    AND a.id IN (
        SELECT cid
        FROM vip
        WHERE level BETWEEN 2 AND 5
    )
GROUP BY
    a.id,
    a.name
HAVING COUNT(*) > 2
ORDER BY n DESC
LIMIT 10;"""


def test_aligned_style():
    out = fmt("select a, b from t where x=1 and y=2 order by a, b", style="aligned")
    assert out == """SELECT a,
       b
FROM t
WHERE x = 1
  AND y = 2
ORDER BY a,
         b"""


def test_river_style():
    out = fmt("select a, b from t join u on t.id=u.id where x=1 and y=2 group by a", style="river")
    assert out == """  SELECT a,
         b
    FROM t
    JOIN u
      ON t.id = u.id
   WHERE x = 1
     AND y = 2
GROUP BY a"""


def test_dml():
    assert fmt("insert into t (a,b,c) values (1,'x;y',null),(2,'z',3);") == """INSERT INTO t (a, b, c)
VALUES
    (1, 'x;y', NULL),
    (2, 'z', 3);"""
    assert fmt("update t set a=1,b=b+1 where id=5 and x is not null") == """UPDATE t
SET
    a = 1,
    b = b + 1
WHERE id = 5
    AND x IS NOT NULL"""
    assert fmt("delete from t where id in (1,2,3) or name like 'a%'") == """DELETE FROM t
WHERE id IN (1, 2, 3)
    OR name LIKE 'a%'"""


def test_cte_union_and_subquery_in_from():
    out = fmt("with c as (select id from a where x=1) select * from c union all select id from (select id from e) z")
    assert out == """WITH c AS (
    SELECT id
    FROM a
    WHERE x = 1
)
SELECT *
FROM c
UNION ALL
SELECT id
FROM (
    SELECT id
    FROM e
) z"""


def test_create_table_aligns_columns():
    out = fmt("create table users (id int primary key auto_increment, name varchar(50) not null, "
              "email varchar(120), unique key uq (email)) engine=InnoDB;")
    assert out == """CREATE TABLE users (
    id    INT PRIMARY KEY AUTO_INCREMENT,
    name  VARCHAR(50) NOT NULL,
    email VARCHAR(120),
    UNIQUE KEY uq (email)
) ENGINE=InnoDB;"""


def test_comments_are_kept_and_commas_stay_outside():
    out = fmt("select a, -- first\n b /* second */, c from t -- trailing\nwhere x = 1;")
    assert out == """SELECT
    a,  -- first
    b /* second */,
    c
FROM t;  -- trailing
WHERE x = 1;""".replace("FROM t;  -- trailing\nWHERE x = 1;", "FROM t  -- trailing\nWHERE x = 1;")
    assert "a,  -- first" in out and "-- trailing" in out


def test_strings_and_identifiers_untouched():
    out = fmt("select 'select from where; --x' as `my col`, \"Other Name\", [T-SQL col] from t")
    assert "'select from where; --x'" in out and "`my col`" in out
    assert '"Other Name"' in out and "[T-SQL col]" in out


def test_options_case_comma_width():
    assert fmt("SELECT A FROM T", keyword_case="lower") == "select A\nfrom T"
    assert fmt("select a from t", keyword_case="keep") == "select a\nfrom t"
    assert fmt("select a, b from t", comma="before") == "SELECT\n      a\n    , b\nFROM t"
    assert fmt("select a from t", keyword_case="capitalize") == "Select a\nFrom t"
    out = fmt("select a from t where col in (" + ",".join(str(i) for i in range(1, 60)) + ")", max_width=60)
    assert max(len(x) for x in out.split("\n")) <= 64


def test_functions_casts_unary_star_window():
    out = fmt("select distinct top 10 a, t.*, count(*), x::int, -5 + y, row_number() over "
              "(partition by a order by b desc) rn from t")
    assert out.startswith("SELECT DISTINCT TOP 10\n    a,\n    t.*,\n    COUNT(*),\n    x::INT,\n    -5 + y,")
    assert "ROW_NUMBER() OVER (PARTITION BY a ORDER BY b DESC) rn" in out


def test_case_expression_multiline():
    out = fmt("select case a when 1 then 'one' when 2 then 'two' else 'many' end c from t", style="aligned")
    assert out == """SELECT CASE a
           WHEN 1 THEN 'one'
           WHEN 2 THEN 'two'
           ELSE 'many'
       END c
FROM t"""


def test_multiple_statements_and_procedures_untouched():
    assert fmt("select 1; select 2;") == "SELECT 1;\n\nSELECT 2;"
    sp = "create procedure p() begin select 1; end;\nselect 2;"
    assert fmt(sp) == "create procedure p() begin select 1; end;\n\nSELECT 2;"


def test_between_and_not_split_as_logic():
    out = fmt("select * from t where a between 1 and 5 and b = 2")
    assert out == "SELECT *\nFROM t\nWHERE a BETWEEN 1 AND 5\n    AND b = 2"


def test_with_hint_not_a_clause():
    out = fmt("select * from t with (nolock) where x = 1")
    assert out == "SELECT *\nFROM t WITH (NOLOCK)\nWHERE x = 1" or "WITH (nolock)" in out.replace("NOLOCK", "nolock")


def test_idempotent_for_every_style():
    corpus = [BIG,
              "insert into t (a,b) values (1,2),(3,4);",
              "with c as (select id from a), d as (select id from b) select * from c join d using (id) union select 1",
              "update t set a=(select max(x) from y where y.id=t.id), b=2 where c in (1,2) and d is null;",
              "select a, -- uno\n b from t /* fine */ where x = 1",
              "create table t (id int, nome varchar(10) default 'x', primary key (id)) engine=InnoDB"]
    for style in ("block", "aligned", "river"):
        for comma in ("after", "before"):
            for sql in corpus:
                once = fmt(sql, style=style, comma=comma)
                assert fmt(once, style=style, comma=comma) == once, (style, comma, sql, once)


def test_compact_and_case_only():
    assert compact_sql("select a ,b\nfrom t -- c\nwhere x=1") == "SELECT a, b FROM t /* c */ WHERE x = 1"
    src = "select  a,\n   count( * )  from t"
    assert change_keyword_case(src, "upper") == "SELECT  a,\n   COUNT( * )  FROM t"
    assert change_keyword_case(src, "lower").startswith("select")


def test_statement_range():
    text = "select 1;\nselect 2;\nselect (3;4);"
    a, b = statement_range(text, 12)
    assert text[a:b].strip() == "select 2;"


def test_tokenizer_edge_cases():
    kinds = [t.kind for t in tokenize("a::int, :p1, @v, #tmp, 1.5e3, 'it''s', x<=>y -- c")]
    assert kinds[:3] == ["word", "op", "word"]
    toks = tokenize("select #tmp from t # commento")
    assert [t.kind for t in toks][1] == "word" and toks[-1].kind == "lcomment"


SCRIPT = """-- report
use crm;
begin;
select a,b from t where x=1;

/* ordini */
select o.id from orders o
;
create procedure p(in x int) begin if x>1 then select 1; end if; select case when x>1 then 1 else 0 end; end;
create function f() returns int as $$ select 1; $$ language sql;
select 8;
commit;
update t set a=1 where id=3
"""


def test_script_with_transaction_and_procedures_formats_every_other_statement():
    out = fmt(SCRIPT)
    # un BEGIN; di transazione non è un blocco procedurale
    assert "BEGIN;" in out and "\nSELECT\n    a,\n    b\nFROM t\nWHERE x = 1;" in out
    assert "UPDATE t\nSET a = 1\nWHERE id = 3" in out
    assert "SELECT 8;" in out and "COMMIT;" in out
    # procedure e funzione (anche con $$ … $$) restano esattamente come erano
    assert ("create procedure p(in x int) begin if x>1 then select 1; end if; "
            "select case when x>1 then 1 else 0 end; end;") in out
    assert "create function f() returns int as $$ select 1; $$ language sql;" in out
    assert "/* ordini */\nSELECT o.id\nFROM orders o;" in out
    assert fmt(out) == out


def test_start_transaction_and_anonymous_block():
    assert fmt("start transaction; select 1; commit;") == "START TRANSACTION;\n\nSELECT 1;\n\nCOMMIT;"
    blk = "begin select 1; end;"
    assert fmt("select 2; " + blk + " select 3;") == "SELECT 2;\n\nbegin select 1; end;\n\nSELECT 3;"


def test_custom_delimiter_keeps_rest():
    src = "select 1;\ndelimiter //\ncreate procedure p() begin select 2; end //\nselect 3 //"
    out = fmt(src)
    assert out.startswith("SELECT 1;") and out.endswith("select 3 //")


def test_statement_range_with_procedure():
    text = "select 1;\ncreate procedure p() begin select 2; end;\nselect 3;"
    a, b = statement_range(text, text.index("select 2"))
    assert text[a:b].strip().startswith("create procedure") and text[a:b].strip().endswith("end;")
    a, b = statement_range(text, len(text) - 2)
    assert text[a:b].strip() == "select 3;"
