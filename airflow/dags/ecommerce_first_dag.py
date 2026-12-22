from airflow.sdk import dag, task
from airflow.providers.postgres.hooks.postgres import PostgresHook
from pendulum import datetime
from datetime import timedelta

@dag(
    dag_id="ecommerce_first_dag",
    start_date=datetime(2026, 12, 20, tz="UTC"),
    schedule=None,
    catchup=False,
    tags=["ecommerce", "learning"]
)
def ecommerce_first_dag():
    @task
    def count_orders():
        hook = PostgresHook(
            postgres_conn_id="ecommerce_postgres"
        )

        result = hook.get_first(
            "SELECT COUNT(*) FROM public.orders"
        )

        order_count = result[0]

        print(f"Nombre de commandes : {order_count}")

        return order_count

    @task
    def count_customers():
        hook = PostgresHook(
            postgres_conn_id="ecommerce_postgres"
        )

        result = hook.get_first(
            "SELECT COUNT(*) FROM public.customers"
        )

        customer_count = result[0]

        print(f"Nombre de clients : {customer_count}")

        return customer_count
    
    @task(
        retries=2,
        retry_delay=timedelta(seconds=30)
    )
    def validate_data(order_count, customer_count):

        print(f"Commandes : {order_count}")
        print(f"Clients : {customer_count}")

        if order_count == 0:
            raise ValueError(
                "La table orders est vide"
            )

        if customer_count == 0:
            raise ValueError(
                "La table customers est vide"
            )

        print("Data quality checks passed!")

    orders = count_orders()
    customers = count_customers()

    validate_data(orders, customers)


ecommerce_first_dag()