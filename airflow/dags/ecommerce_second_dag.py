"""DAG manuel de test. Les sources doivent rester stables pendant les contrôles."""
import subprocess
import sys

import pendulum
from airflow.sdk import Connection, dag, task

CONN_ID = "ecommerce_postgres_test"
TEST_DB = "ecommerce_airflow_test"


def test_config():
    # Résolution uniquement pendant une task. Aucun secret dans les XCom.
    c = Connection.get(CONN_ID)
    if (c.host, c.port, c.schema) != ("postgres_db", 5432, TEST_DB):
        raise ValueError("Connexion refusée. Vérifier le serveur et la base de test.")
    if not c.login or not c.password:
        raise ValueError("Identifiants PostgreSQL manquants")
    return dict(host=c.host, port=c.port, dbname=TEST_DB,
                user=c.login, password=c.password)


def read_one(sql):
    import psycopg
    with psycopg.connect(**test_config(), connect_timeout=10) as db:
        return db.execute(sql).fetchone()


@dag(dag_id="ecommerce_second_dag", schedule=None, catchup=False,
     start_date=pendulum.datetime(2026, 12, 21, tz="UTC"),
     max_active_runs=1, tags=["ecommerce", "test"])
def ecommerce_second_dag():
    @task
    def check_source():
        db, orders, items, watermark = read_one("""
            SELECT current_database(),
                   (SELECT COUNT(*) FROM public.orders),
                   (SELECT COUNT(*) FROM public.order_items),
                   (SELECT last_successful_at FROM analytics.etl_watermark
                    WHERE pipeline_name = 'ecommerce_incremental')
        """)
        print(f"Base={db}, commandes={orders}, lignes={items}, watermark={watermark}")
        if db != TEST_DB or not orders or not items or watermark is None:
            raise ValueError("Base, données sources ou watermark invalides")

    @task(retries=0)
    def run_incremental_etl():
        import os
        cfg = test_config()
        # Le script s'exécute dès son chargement. On le lance dans un processus séparé.
        env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG") if k in os.environ}
        env.update(DB_HOST=cfg["host"], DB_PORT=str(cfg["port"]),
                   DB_NAME=cfg["dbname"], DB_USER=cfg["user"],
                   PG_PASSWORD=cfg["password"])
        print(f"Chargement dans {cfg['dbname']}")
        subprocess.run([sys.executable, "-u", "src/incremental_etl.py"],
                       cwd="/opt/ecommerce", env=env, check=True)

    @task
    def check_fact_sales():
        orders, rows, duplicates, missing, extra = read_one("""
            WITH facts AS (
                SELECT order_id, product_id, COUNT(*) AS n
                FROM analytics.fact_sales GROUP BY order_id, product_id
            ), source_keys AS (
                SELECT order_id, product_id FROM public.order_items
            )
            SELECT COUNT(DISTINCT order_id), COALESCE(SUM(n), 0),
                   COALESCE(SUM(n-1), 0),
                   (SELECT COUNT(*) FROM (
                       SELECT * FROM source_keys EXCEPT SELECT order_id, product_id FROM facts
                   ) AS m),
                   (SELECT COUNT(*) FROM (
                       SELECT order_id, product_id FROM facts EXCEPT SELECT * FROM source_keys
                   ) AS e)
            FROM facts
        """)
        print(f"Commandes={orders}, lignes={rows}, doublons={duplicates}, "
              f"clés manquantes={missing}, clés en trop={extra}")
        if not rows or duplicates or missing or extra:
            raise ValueError("Écart dans fact_sales")

    @task
    def check_scd2():
        for entity in ("customer", "product"):
            # Noms issus uniquement de la liste fixe ci-dessus.
            versions, errors = read_one(f"""
                SELECT (SELECT COUNT(*) FROM analytics.dim_{entity}), COUNT(*)
                FROM (
                    SELECT s.{entity}_id
                    FROM public.{entity}s s
                    LEFT JOIN analytics.dim_{entity} d
                      ON d.{entity}_id = s.{entity}_id AND d.is_current = TRUE
                    GROUP BY s.{entity}_id
                    HAVING COUNT(d.{entity}_key) <> 1
                ) AS invalid_versions
            """)
            print(f"{entity} | versions totales={versions}, anomalies={errors}")
            if errors:
                raise ValueError(f"{entity} | Une version active attendue par identifiant")

    @task
    def check_revenue():
        # Même périmètre que le script ETL, tous statuts inclus.
        source, warehouse = read_one("""
            SELECT (SELECT SUM(quantity * unit_price) FROM public.order_items),
                   (SELECT SUM(revenue) FROM analytics.fact_sales)
        """)
        print(f"CA source={source}, CA entrepôt={warehouse}")
        if source is None or source != warehouse:
            raise ValueError("Écart de chiffre d'affaires")
       

    check_source() >> run_incremental_etl() >> [
        check_fact_sales(), check_scd2(), check_revenue()
    ]


dag_instance = ecommerce_second_dag()
