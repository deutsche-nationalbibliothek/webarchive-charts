from airflow.providers.cncf.kubernetes.operators.pod import KubernetesPodOperator
from airflow.providers.cncf.kubernetes.secret import Secret
from airflow.sdk import dag, task, task_group
from boilerplate import (
    PROV_BASE_IRI,
    get_jobs,
    job_done,
    job_failed_callback,
    job_finish_callback,
    record_file_outputs,
)
from boilerplate import crawl_job_asset as job_asset
from common_context import get_cc

cc, cc_source = get_cc()

## Uses the following connections
# sparql_update_default: sparql-update-connection-secret
# s3_default: s3-connection-secret

JOB_IRI_LOCAL_PART = "CrawlJob"

PROV_IRI = f"<{PROV_BASE_IRI}scoop>"
JOB_TYPE_QNAME = "dalajobs:" + JOB_IRI_LOCAL_PART

# Define secrets - reference k8s secrets by connection ID label
secret_s3_default = Secret("env", "SECRET_S3_DEFAULT", "s3-connection-secret", "value")

target_bucket_name = "webarchive"


@dag(
    schedule=job_asset,  # "@once"
    description="A dag for crawling",
    tags=["wacli"],
    max_active_runs=1,
)
def s3_kubernetes_crawl_job():

    @task_group(group_id="crawl_job_workflow")
    def crawl_job_workflow(job: dict):
        """Task group for a single CrawlJob"""

        @task.kubernetes_cmd(
            args_only=True,
            image="ghcr.io/deutsche-nationalbibliothek/crawler-scoop-image:main",
            do_xcom_push=True,
        )
        def scoop_crawl(job: dict) -> list[str]:

            return [
                "--chromium-sandbox",
                "false",
                str(job["seed"]),
                "-f",
                "warc-gzipped",
                "-o",
                "result.warc.gz",
            ]

        # Define the workflow within the task group
        return job_done(record_file_outputs(scoop_crawl(job=job), PROV_IRI, cc))

    crawl_job_workflow.expand(
        job=get_jobs(["seed"], JOB_TYPE_QNAME, {"wal:seed": "?seed"})
    )


s3_kubernetes_crawl_job()
