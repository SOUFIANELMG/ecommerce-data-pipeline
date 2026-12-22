from airflow.sdk import dag, task, get_current_context
from airflow.timetables.interval import CronDataIntervalTimetable
from pendulum import datetime


@dag(
    dag_id="ecommerce_fourth_dag",
    start_date=datetime(2026, 12, 1, tz="UTC"),
    schedule=CronDataIntervalTimetable(
        "0 0 * * *",
        timezone="UTC"
    ),
    catchup=False,
    max_active_runs=1,
    tags=["ecommerce", "learning", "backfill"]
)
def ecommerce_fourth_dag():

    @task
    def process_daily_orders():

        context = get_current_context()

        start = context["data_interval_start"]
        end = context["data_interval_end"]

        print("===== DAILY PROCESSING =====")
        print(f"Start date : {start}")
        print(f"End date   : {end}")

        print(f"Processing orders for {start.date()}")

    process_daily_orders()


ecommerce_fourth_dag()