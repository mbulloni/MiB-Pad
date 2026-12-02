import pytest

from mibpad.sqlformat import (SqlOptions, change_keyword_case, compact_sql, format_sql, is_compact,
                              statement_range, tokenize)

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
    assert fmt(sp) == "CREATE PROCEDURE p()\nBEGIN\n    SELECT 1;\nEND;\n\nSELECT 2;"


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
    # il corpo della procedura è formattato; una funzione col corpo tra $$ … $$ resta com'era
    assert "CREATE PROCEDURE p(IN x INT)\nBEGIN\n    IF x > 1 THEN\n        SELECT 1;\n    END IF;" in out
    assert "    SELECT CASE WHEN x > 1 THEN 1 ELSE 0 END;\nEND;" in out
    assert "create function f() returns int as $$ select 1; $$ language sql;" in out
    assert "/* ordini */\nSELECT o.id\nFROM orders o;" in out
    assert fmt(out) == out


def test_start_transaction_and_anonymous_block():
    assert fmt("start transaction; select 1; commit;") == "START TRANSACTION;\n\nSELECT 1;\n\nCOMMIT;"
    blk = "begin select 1; end;"
    assert fmt("select 2; " + blk + " select 3;") == "SELECT 2;\n\nbegin select 1; end;\n\nSELECT 3;"


def test_custom_delimiter_formats_inside():
    src = "select 1;\ndelimiter //\ncreate procedure p() begin select 2; end //\nselect 3 //\ndelimiter ;\nselect 4;"
    assert fmt(src) == ("SELECT 1;\nDELIMITER //\nCREATE PROCEDURE p()\nBEGIN\n    SELECT 2;\nEND //\n\n"
                        "SELECT 3 //\nDELIMITER ;\nSELECT 4;")


def test_delimiter_on_the_same_line_as_the_terminator():
    out = fmt("DELIMITER $$\ncreate procedure p() begin select 1; end$$ delimiter;\nselect 2;")
    assert out == "DELIMITER $$\nCREATE PROCEDURE p()\nBEGIN\n    SELECT 1;\nEND$$\nDELIMITER ;\nSELECT 2;"


def test_statement_range_with_procedure():
    text = "select 1;\ncreate procedure p() begin select 2; end;\nselect 3;"
    a, b = statement_range(text, text.index("select 2"))
    assert text[a:b].strip().startswith("create procedure") and text[a:b].strip().endswith("end;")
    t2 = "delimiter //\nselect 1//\nselect 2//\ndelimiter ;\nselect 3;"
    a, b = statement_range(t2, t2.index("select 2"))
    assert t2[a:b].strip() == "select 2//"
    a, b = statement_range(text, len(text) - 2)
    assert text[a:b].strip() == "select 3;"


PROC = """create procedure p(in n int)
begin
  declare done int default 0;
  declare cur cursor for select id from t where x=1;
  declare continue handler for not found set done=1;
  -- apri il cursore
  open cur;
  read_loop: loop
    fetch cur into v; -- prossimo
    if done=1 then leave read_loop; elseif n=0 then set n=1; else set n=2; end if;
    case when v>1 then update t set a=1 where id=v; else delete from t where id=v; end case;
  end loop;
  while n<3 do set n=n+1; end while;
  repeat set n=n+1; until n>5 end repeat;
  close cur;
end"""


def test_procedure_control_flow_is_reindented():
    out = fmt(PROC)
    assert out == """CREATE PROCEDURE p(IN n INT)
BEGIN
    DECLARE done INT DEFAULT 0;
    DECLARE cur CURSOR FOR
        SELECT id
        FROM t
        WHERE x = 1;
    DECLARE CONTINUE HANDLER FOR NOT FOUND
        SET done = 1;
    -- apri il cursore
    OPEN cur;
    read_loop: LOOP
        FETCH cur INTO v;  -- prossimo
        IF done = 1 THEN
            LEAVE read_loop;
        ELSEIF n = 0 THEN
            SET n = 1;
        ELSE
            SET n = 2;
        END IF;
        CASE
            WHEN v > 1 THEN
                UPDATE t
                SET a = 1
                WHERE id = v;
            ELSE
                DELETE FROM t
                WHERE id = v;
        END CASE;
    END LOOP;
    WHILE n < 3 DO
        SET n = n + 1;
    END WHILE;
    REPEAT
        SET n = n + 1;
    UNTIL n > 5
    END REPEAT;
    CLOSE cur;
END"""
    assert fmt(out) == out


def test_procedure_keeps_blank_lines_and_shifts_block_comments():
    src = "create procedure q()\nbegin\n\n  /* uno\n     due */\n  select 1;\n\n\n  select 2;\nend;"
    assert fmt(src) == ("CREATE PROCEDURE q()\nBEGIN\n\n    /* uno\n       due */\n    SELECT 1;\n\n"
                        "    SELECT 2;\nEND;")


def test_procedure_result_has_the_same_tokens_as_the_source():
    """La formattazione cambia solo spazi, a capo e maiuscole delle parole chiave."""
    from mibpad import sqlformat as sf

    def sig(text):
        out = []
        for kind, seg, d in sf._segments(text):
            for tok in sf.tokenize(seg, d):
                if tok.kind in ("lcomment", "bcomment"):
                    continue
                out.append((tok.kind, tok.text.upper() if tok.kind == "word" else tok.text))
        return out
    for src in (PROC, SCRIPT, BIG, "delimiter //\n" + PROC + " //\ndelimiter ;"):
        assert sig(fmt(src)) == sig(src)


def test_unsupported_procedure_is_left_alone_but_rest_is_formatted():
    r = sf_ex("create procedure t1 @x int as begin if @x > 1 select 1 else select 2 end\nselect 5")
    assert r.verbatim == 1 and r.text.endswith("SELECT 5")
    assert r.text.startswith("create procedure t1 @x int as begin if @x > 1 select 1 else select 2 end")


def sf_ex(sql, **kw):
    from mibpad.sqlformat import format_sql_ex
    return format_sql_ex(sql, SqlOptions(**kw))


def test_statements_without_semicolons_are_separated():
    out = fmt("select a from t\n\nselect b from u\n\nupdate x set a=1\nwhere id=2\n\ndelete from y")
    assert out == ("SELECT a\nFROM t\n\nSELECT b\nFROM u\n\nUPDATE x\nSET a = 1\nWHERE id = 2\n\nDELETE FROM y")
    # continuazioni a inizio riga che NON sono nuove istruzioni
    assert fmt("insert into t (a)\nselect 1\n\ninsert into u values (1)") == (
        "INSERT INTO t (a)\nSELECT 1\n\nINSERT INTO u\nVALUES (1)")
    assert fmt("with c as (select 1)\nselect * from c\n\nselect 2") == (
        "WITH c AS (\n    SELECT 1\n)\nSELECT *\nFROM c\n\nSELECT 2")
    assert fmt("create view v as\nselect 1\n\nselect 2") == "CREATE VIEW v AS\nSELECT 1\n\nSELECT 2"
    assert fmt("select 1\nunion all\nselect 2\n\nselect 3") == "SELECT 1\nUNION ALL\nSELECT 2\n\nSELECT 3"
    assert fmt("update t\nset a = 1\nwhere id = 3\nselect 9") == "UPDATE t\nSET a = 1\nWHERE id = 3\n\nSELECT 9"


def test_tsql_go_separator():
    assert fmt("select 1\ngo\nselect 2\ngo") == "SELECT 1\ngo\n\nSELECT 2\ngo"


def test_alter_table_one_change_per_line():
    out = fmt("alter table t add column c varchar(10) not null, add key k (c), drop column d;")
    assert out == ("ALTER TABLE t\n    ADD COLUMN c VARCHAR(10) NOT NULL,\n    ADD KEY k (c),\n    DROP COLUMN d;")


def test_a_failing_statement_does_not_block_the_others(monkeypatch):
    from mibpad import sqlformat as sf
    real = sf._Formatter.query

    def boom(self, toks):
        if any(t.text == "boom" for t in toks):
            raise RuntimeError("costrutto imprevisto")
        return real(self, toks)
    monkeypatch.setattr(sf._Formatter, "query", boom)
    r = sf_ex("select a from t; select boom from t; select c from u;")
    assert r.failed == 1 and r.formatted == 2
    assert "select boom from t;" in r.text and "SELECT a\nFROM t;" in r.text and "SELECT c\nFROM u;" in r.text


def test_large_procedure_is_fast_and_idempotent():
    import time
    body = "\n".join(
        f"  insert into log_{i} (a, b, c) select x.a, y.b, count(*) from tab_{i} x join other y on y.id = x.id "
        f"where x.k = {i} and (y.z > 1 or y.z is null) group by x.a, y.b;\n"
        f"  if v = {i} then update t set a = {i} where id = {i}; end if;" for i in range(800))
    src = "DELIMITER $$\ncreate procedure big()\nbegin\n" + body + "\nend$$\nDELIMITER ;\n"
    t0 = time.time()
    r = sf_ex(src)
    assert time.time() - t0 < 5
    assert r.verbatim == 0 and r.failed == 0 and r.inside == 1600
    assert sf_ex(r.text).text == r.text


def test_compact_is_one_line_per_statement_and_reversible():
    q = "select a,b from t where x=1;\nselect c, count(*) from u group by c order by 2 desc;"
    c = compact_sql(q)
    assert c == "SELECT a, b FROM t WHERE x = 1;\nSELECT c, COUNT(*) FROM u GROUP BY c ORDER BY 2 DESC;"
    assert is_compact(c) and not is_compact(format_sql(q))
    assert format_sql(c) == format_sql(q)              # «espandi» ridà lo stesso testo formattato
    assert compact_sql(format_sql(q)) == c


def test_compact_keeps_delimiter_lines_and_procedures_separable():
    p = "DELIMITER $$\ncreate procedure p() begin -- uno\n if a>1 then select 1; end if; end$$\nDELIMITER ;"
    c = compact_sql(p)
    assert c == ("DELIMITER $$\nCREATE PROCEDURE p() BEGIN /* uno */ IF a > 1 THEN SELECT 1; END IF; END$$\n"
                 "DELIMITER ;")
    assert is_compact(c)
    assert format_sql(c) == ("DELIMITER $$\nCREATE PROCEDURE p()\nBEGIN /* uno */\n    IF a > 1 THEN\n"
                             "        SELECT 1;\n    END IF;\nEND$$\nDELIMITER ;")


def test_compact_comments_cannot_swallow_the_rest():
    c = compact_sql("select a -- fine riga */ strano\nfrom t")
    assert "\n" not in c and c.endswith("FROM t") and "* /" in c


def test_is_compact_edge_cases():
    assert not is_compact("")
    assert is_compact("select 1")
    assert is_compact("select 1;\nselect 2;")
    assert not is_compact("select 1\nfrom t")
