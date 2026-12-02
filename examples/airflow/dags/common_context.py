from inspect import getsource
from textwrap import dedent

"""
This common context is a mechanism to share connections among python tasks and kubernetes tasks.

Usage example:

```python
from airflow.sdk import Connection, dag, task
from common_context import get_cc

secret_sparql_query_default = Secret(
    "env", "SECRET_SPARQL_QUERY_DEFAULT", "sparql-query-connection-secret", "value"
)

secret_aws_default = Secret("env", "SECRET_S3_DEFAULT", "s3-connection-secret", "value")

cc, cc_source = get_cc()

@dag(…)
def my_dag():

    @task
    def my_python_task():
        sparql_query_conn = Connection.get("sparql_query_default")
        s3_conn = Connection.get("s3_default")

        # Setup and use SPARQL
        response = cc.sparql_query(
            sparql_query_conn, "SELECT ?s ?p ?o WHERE { ?s ?p ?o } LIMIT 1"
        )
        print(f"SPARQL Query status: {response.status_code}")

        # Setup S3 endpoint
        cc.set_boto_env(s3_conn, os.environ)

        …


    @task.kubernetes(
        image="…",
        secrets=[
            secret_sparql_query_default,
            secret_aws_default,
        ],
    )
    def my_kubernetes_task(cc_source: str):
        import os

        exec_locals = {}
        exec(cc_source, locals=exec_locals)  # noqa: S102
        cc = exec_locals["common_context"]

        sparql_query_conn = cc.Connection.from_json(
            value=os.getenv("SECRET_SPARQL_QUERY_DEFAULT"),
            conn_id="sparql_query_default",
        )
        s3_conn = cc.Connection.from_json(
            value=os.getenv("SECRET_S3_DEFAULT"), conn_id="s3_default"
        )

        # Setup and use SPARQL
        response = cc.sparql_query(
            sparql_query_conn, "SELECT ?s ?p ?o WHERE { ?s ?p ?o } LIMIT 1"
        )
        print(f"SPARQL Query status: {response.status_code}")

        # Setup S3 endpoint
        cc.set_boto_env(s3_conn, os.environ)

    my_python_task()
    my_kubernetes_task(cc_source)


my_dag()

```
"""


class common_context:
    """This is a class to wrap a common context of code to transport it into the KubernetesPodOperator"""

    from dataclasses import dataclass

    @dataclass
    class Connection:
        """Mocking an airflow.sdk.Connection object to be compatble with it in kubernetes code.

        Caution: secrets are not masked
        """

        conn_id: str | None = None
        host: str | None = None
        port: str | None = None
        schema: str | None = None
        login: str | None = None
        password: str | None = None
        extra: dict | None = None

        @property
        def extra_dejson(self) -> dict:
            """returns the extra property which is already deserialized json."""

            return self.extra or {}

        @classmethod
        def from_json(cls, value: str, conn_id=None):
            """Deserialize a secret from json"""
            import json

            config = json.loads(value)
            if config:
                return cls(
                    conn_id=conn_id,
                    host=config.get("host"),
                    port=config.get("port"),
                    schema=config.get("schema"),
                    login=config.get("login"),
                    password=config.get("password"),
                    extra=config.get("extra"),
                )
            return cls(conn_id=conn_id, extra={})

    @classmethod
    def http_connection(cls, conn) -> tuple[str, tuple[str, str] | None]:
        """Get a tuple of http endpoint URL (e.g. sparql endpoint) and auth tuple from a connection object to use it with requests"""
        url_scheme = conn.extra_dejson.get("url_scheme") or "http"
        host_part = conn.host
        if conn.port:
            host_part += f":{conn.port}"
        endpoint_url = f"{url_scheme}://{host_part}/{conn.schema or ''}"
        auth_tuple = None
        if conn.login:
            auth_tuple = (
                conn.login,
                conn.password or "",
            )
        return endpoint_url, auth_tuple

    @classmethod
    def set_boto_env(cls, conn, env):
        """Set the environment variables for a boto aws connection."""
        aws_endpoint_url_s3 = conn.extra_dejson.get("endpoint_url")
        region_name = conn.extra_dejson.get("region_name")

        env["AWS_ENDPOINT_URL_S3"] = aws_endpoint_url_s3 or ""
        env["AWS_DEFAULT_REGION"] = region_name or ""
        env["AWS_REGION"] = region_name or ""
        env["AWS_ACCESS_KEY_ID"] = conn.login or ""
        env["AWS_SECRET_ACCESS_KEY"] = conn.password or ""

    @classmethod
    def sparql_query(
        cls,
        conn,
        query: str,
        headers: dict = {},
        backend_library=None,
    ):
        """Query a SPARQL endpoint defined by a Connection object.

        Requires non sandard python requests or rdflib module to be available.
        """

        endpoint_url, auth_tuple = cls.http_connection(conn)

        if backend_library == "requests":
            import requests
        elif backend_library == "rdflib":
            import rdflib
        else:
            try:
                import requests

                backend_library = "requests"
            except ImportError:
                import rdflib

                backend_library = "rdflib"

        if backend_library == "requests":
            response = requests.post(
                endpoint_url,
                auth=auth_tuple,
                data=query,
                headers={
                    "Accept": "application/sparql-results+json,*/*;q=0.9",
                    "Content-Type": "application/sparql-query",
                    **headers,
                },
            )
            return response
        elif backend_library == "rdflib":
            raise Exception("The rdflib backend needs to be implemented")

    @classmethod
    def sparql_update(
        cls,
        conn,
        update: str,
        headers: dict = {},
        backend_library=None,
    ):
        """Send an update to a SPARQL endpoint defined by a Connection object.

        Requires non sandard python requests or rdflib module to be available.
        """
        return cls.sparql_query(
            conn,
            update,
            {"Content-Type": "application/sparql-update", **headers},
            backend_library,
        )

    @classmethod
    def sparql_update_graph(
        cls, conn, add_graph, identifier, headers: dict = {}, backend_library=None
    ):

        if backend_library == "rdflib":
            from rdflib import Graph
            from rdflib.plugins.stores.sparqlstore import SPARQLUpdateStore
        else:
            from rdflib import Graph
            from rdflib.plugins.stores.sparqlstore import SPARQLUpdateStore

            backend_library = "rdflib"

        endpoint_url, auth_tuple = cls.http_connection(conn)

        store = SPARQLUpdateStore(update_endpoint=endpoint_url, auth=auth_tuple)
        remote_graph = Graph(store=store, identifier=identifier)
        remote_graph += add_graph

    @classmethod
    def report_exception(cls, exception):
        import traceback

        tb = traceback.format_exception(exception)

        return {
            "type": "Exception",
            "exception": str(exception),
            "traceback": "".join(tb),
        }


def get_cc():
    return common_context, dedent(getsource(common_context))
