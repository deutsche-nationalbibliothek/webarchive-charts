import json
import uuid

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
secret_s3_default = Secret(
    "env", "SECRET_S3_DEFAULT_CFG", "s3-connection-secret-config", "value"
)

# target_bucket_name = "webarchive"
target_bucket_name = "waingest"


@dag(
    schedule=job_asset,  # "@once"
    description="A dag for crawling",
    tags=["wa", "job", "ingest"],
    max_active_runs=1,
)
def job_crawl():

    @task_group(group_id="crawl_job_workflow")
    def crawl_job_workflow(job: dict):
        """Task group for a single CrawlJob"""

        @task.kubernetes_cmd(
            image="ghcr.io/deutsche-nationalbibliothek/crawler-scoop-image:feature-hackTmpPath-s3cmd",
            secrets=[secret_s3_default],
            env_vars={
                "TARGET_BUCKET_NAME": target_bucket_name,
                "TMPDIR": "/tmp",
            },
            do_xcom_push=True,
        )
        def scoop_crawl(job: dict) -> list[str]:

            file_uuid = uuid.uuid4()
            file_name = f"{file_uuid}.warc.gz"

            job["files"] = [{"filename": file_name, "bucket": target_bucket_name}]

            configure_s3cmd = 'echo "$SECRET_S3_DEFAULT_CFG" > /root/.s3cfg'
            print_s3cmd = "cat /root/.s3cfg"
            scoop_command = f"scoop --chromium-sandbox false {job['seed']} -f warc-gzipped -o result.warc.gz"
            s3_mkbucket = "( s3cmd mb s3://$TARGET_BUCKET_NAME || true )"
            s3_upload = f"s3cmd put result.warc.gz s3://$TARGET_BUCKET_NAME/{file_name}"
            xcom_return = f"echo '{json.dumps(job)}' > /airflow/xcom/return.json"
            xcom_cat = f"cat /airflow/xcom/return.json"

            commands = [
                configure_s3cmd,
                scoop_command,
                s3_mkbucket,
                s3_upload,
                xcom_return,
            ]

            return [
                "/bin/sh",
                "-c",
                " && ".join(commands),
            ]

        # Define the workflow within the task group
        return job_done(record_file_outputs(scoop_crawl(job=job), PROV_IRI, cc))

    crawl_job_workflow.expand(
        job=get_jobs(["seed"], JOB_TYPE_QNAME, {"wal:seed": "?seed"})
    )


job_crawl()
