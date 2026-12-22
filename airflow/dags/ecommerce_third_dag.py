from airflow.sdk import dag, task
from pendulum import datetime
from pathlib import Path
import csv

def notify_failure(context):
    ti = context["task_instance"]

    message = (
        f"ALERT | DAG={ti.dag_id} | "
        f"TASK={ti.task_id} | "
        f"RUN={ti.run_id} | "
        f"STATUS=FAILED\n"
    )

    with open("/opt/airflow/logs/alerts.log", "a",
              encoding="utf-8") as file:
        file.write(message)


@dag(
    dag_id="ecommerce_third_dag",
    start_date=datetime(2026, 12, 21, tz="UTC"),
    schedule=None,
    catchup=False,
    tags=["ecommerce", "learning"]
)
def ecommerce_third_dag():

    @task.sensor(
        poke_interval=15,
        timeout=300,
        mode="reschedule"
    )
    def wait_for_file():
        file_path = Path("/opt/airflow/dags/orders.csv")

        print("Checking file availability...")

        return file_path.is_file()

    @task.branch
    def choose_path():

        file_path = Path("/opt/airflow/dags/orders.csv")

        with file_path.open(
            encoding="utf-8-sig", newline=""
        ) as file:

            reader = csv.DictReader(file)

            if next(reader, None) is not None:
                return "process_file"

            return "no_data"

    @task(
        on_failure_callback=notify_failure,
        retries=0
    )
    def process_file():
        print("Processing customer orders...")

    @task
    def no_data():
        print("No orders to process.")

    @task(trigger_rule="none_failed_min_one_success")
    def finish():
        print("Pipeline completed successfully.")

    sensor = wait_for_file()
    branch = choose_path()
    processing = process_file()
    empty = no_data()
    end = finish()

    sensor >> branch
    branch >> [processing, empty]
    [processing, empty] >> end


ecommerce_third_dag()