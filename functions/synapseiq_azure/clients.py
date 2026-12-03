"""Azure adapters with ambient managed identity and bounded network operations."""
from contextlib import contextmanager
import json
from functools import cached_property
import os
from threading import Event, Thread
from urllib.parse import urlsplit

from azure.core.exceptions import HttpResponseError, ResourceExistsError, ResourceModifiedError, ResourceNotFoundError
from azure.identity import ManagedIdentityCredential
from azure.storage.blob import BlobLeaseClient, BlobServiceClient
import httpx
import jwt
import pytds
import certifi

from .contracts import Conflict, Forbidden, Missing, fingerprint, identifier, render_view


def required(name):
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Missing Azure configuration setting {name}")
    return value


def resource_scope(value):
    return value.rstrip("/") + "/.default"


class Azure:
    def __init__(self):
        self.workspace = required("SYNAPSE_WORKSPACE_ID").lower()
        self.database = identifier(required("SYNAPSE_SQL_DATABASE"))
        self.credential = ManagedIdentityCredential(client_id=required("NOTIFIER_CLIENT_ID"))
        self.publisher = ManagedIdentityCredential(client_id=required("PUBLISHER_CLIENT_ID"))
        self.job_runner = ManagedIdentityCredential(client_id=required("JOB_CLIENT_ID"))
        self.author = ManagedIdentityCredential(client_id=required("AUTHOR_CLIENT_ID"))
        self.tenant = required("AZURE_TENANT_ID")
        self.audience = required("NOTIFIER_AUDIENCE")
        self.audiences = [self.audience]
        if self.audience.startswith("api://") and "/" not in self.audience[6:]:
            self.audiences.append(self.audience[6:])
        self.http = httpx.Client(timeout=httpx.Timeout(20.0, connect=5.0), follow_redirects=False)

    @cached_property
    def container(self):
        return BlobServiceClient(f"https://{required('LAKE_ACCOUNT')}.blob.core.windows.net", self.credential).get_container_client(
            "state"
        )

    @cached_property
    def lake(self):
        return BlobServiceClient(f"https://{required('LAKE_ACCOUNT')}.blob.core.windows.net", self.credential).get_container_client(
            "retail"
        )

    @cached_property
    def keys(self):
        return jwt.PyJWKClient(
            f"https://login.microsoftonline.com/{self.tenant}/discovery/v2.0/keys", timeout=5
        )

    def auth(self, headers, purpose):
        authorization = headers.get("Authorization", "")
        if not authorization.startswith("Bearer "):
            raise Forbidden("Missing application identity")
        token = authorization[7:]
        try:
            signing_key = self.keys.get_signing_key_from_jwt(token)
            claims = jwt.decode(token, signing_key.key, algorithms=["RS256"], audience=self.audiences,
                                issuer=[f"https://login.microsoftonline.com/{self.tenant}/v2.0",
                                        f"https://sts.windows.net/{self.tenant}/"],
                                options={"require": ["exp", "iat", "iss", "aud", "oid", "tid"]})
        except (jwt.PyJWTError, ValueError):
            raise Forbidden("Invalid application identity") from None
        allowed = os.environ.get(f"{purpose}_CALLER_OIDS", "").lower().split(",")
        if (claims["tid"].lower() != self.tenant.lower() or claims.get("scp")
                or claims.get("idtyp") not in (None, "app")
                or claims["oid"].lower() not in {value.strip() for value in allowed if value.strip()}):
            raise Forbidden("Application identity not allowed")

    def authorized_request(self, method, url, audience, credential=None, **kwargs):
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.username or parsed.password or not parsed.hostname:
            raise RuntimeError("Azure adapter requires an HTTPS endpoint")
        headers = kwargs.pop("headers", {})
        token = (credential or self.credential).get_token(resource_scope(audience)).token
        return self.http.request(method, url, headers={**headers, "Authorization": f"Bearer {token}"}, **kwargs)

    def read(self, path):
        try:
            return json.loads(self.container.get_blob_client(path).download_blob().readall())
        except ResourceNotFoundError:
            return None

    def create(self, path, body):
        try:
            self.container.get_blob_client(path).upload_blob(json.dumps(body), overwrite=False)
        except ResourceExistsError:
            return False
        return True

    def put(self, path, body, lease):
        self.container.get_blob_client(path).upload_blob(json.dumps(body), overwrite=True, lease=lease)

    def paths(self, prefix):
        return (blob.name for blob in self.container.list_blobs(name_starts_with=prefix))

    @contextmanager
    def lock(self, key):
        lease = BlobLeaseClient(self.container.get_blob_client(key))
        try:
            lease.acquire(lease_duration=60)
        except HttpResponseError as exc:
            if exc.status_code in (409, 412):
                raise Conflict("Operation already in progress") from None
            raise

        stop = Event()

        def renew():
            while not stop.wait(20):
                try:
                    lease.renew()
                except HttpResponseError:
                    return

        worker = Thread(target=renew, daemon=True)
        worker.start()
        try:
            yield lease
        finally:
            stop.set()
            worker.join()
            try:
                lease.release()
            except HttpResponseError as exc:
                if exc.status_code not in (404, 409, 412):
                    raise

    def deliver(self, event):
        response = self.authorized_request(
            "POST", required("CATALOG_REFRESH_URL"), required("CATALOG_AUDIENCE"), json=event,
            headers={"Idempotency-Key": event["event_id"], "X-Correlation-ID": event["correlation_id"]},
        )
        return response.status_code

    @contextmanager
    def sql(self):
        endpoint = required("SYNAPSE_SQL_HOST")
        if not endpoint.endswith("-ondemand.sql.azuresynapse.net"):
            raise RuntimeError("Expected the provisioned Synapse serverless SQL hostname")
        connection = pytds.connect(
            server=endpoint, database=self.database, cafile=certifi.where(), validate_host=True,
            access_token_callable=lambda: self.publisher.get_token("https://database.windows.net/.default").token,
            autocommit=True, login_timeout=15, timeout=60,
        )
        try:
            yield connection.cursor()
        finally:
            connection.close()

    def check_view(self, definition):
        with self.sql() as cursor:
            cursor.execute(render_view(definition, preview=True)).fetchall()

    def set_view(self, name, definition):
        with self.sql() as cursor:
            if definition is None:
                cursor.execute(f"DROP VIEW IF EXISTS [copilot_views].[{identifier(name)}]")
            else:
                cursor.execute(f"CREATE OR ALTER VIEW [copilot_views].[{identifier(name)}] AS {render_view(definition)}")

    def set_ingested_dataset(self, present):
        with self.sql() as cursor:
            if not present:
                cursor.execute("DROP VIEW IF EXISTS curated.returns_nov")
                return
            cursor.execute(
                "CREATE OR ALTER VIEW curated.returns_nov AS "
                "SELECT new_data.return_id, new_data.order_id, new_data.return_date, new_data.reason, "
                "new_data.refund_amount FROM OPENROWSET(BULK 'retail/returns_nov/*.parquet', "
                "DATA_SOURCE='synapseiq_lake', FORMAT='PARQUET') "
                "WITH (return_id bigint, order_id bigint, return_date date, reason varchar(64), "
                "refund_amount float) AS new_data JOIN curated.orders AS o ON new_data.order_id=o.order_id"
            )

    def catalog_exists(self, schema, name):
        with self.sql() as cursor:
            return bool(cursor.execute("SELECT 1 FROM INFORMATION_SCHEMA.VIEWS "
                                       "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s", (schema, name)).fetchone())

    def storage(self, name):
        return BlobServiceClient(f"https://{required('LAKE_ACCOUNT')}.blob.core.windows.net",
                                 self.credential).get_container_client(name)

    def read_work(self, path):
        try:
            return json.loads(self.storage("work").get_blob_client(path).download_blob().readall())
        except ResourceNotFoundError:
            return None

    def create_work(self, path, value):
        try:
            self.storage("work").get_blob_client(path).upload_blob(json.dumps(value), overwrite=False)
        except ResourceExistsError:
            return False
        return True

    def read_artifact(self, path):
        if not path.startswith("artifacts/return_risk/"):
            raise Forbidden("Unexpected model artifact")
        service = BlobServiceClient(f"https://{required('LAKE_ACCOUNT')}.blob.core.windows.net", self.publisher)
        return json.loads(service.get_blob_client("artifacts", path.split("/", 1)[1]).download_blob().readall())

    def copy_landing(self, name, etag, target):
        from azure.core import MatchConditions
        source = self.storage("landing").get_blob_client(name + ".parquet")
        try:
            props = source.get_blob_properties()
            if props.etag.strip('"') != etag.strip('"') or props.size > 25_000_000:
                return False
            data = source.download_blob(etag=props.etag, match_condition=MatchConditions.IfNotModified).readall()
        except (ResourceNotFoundError, ResourceModifiedError):
            return False
        try:
            self.lake.get_blob_client(target).upload_blob(data, overwrite=False)
        except ResourceExistsError:
            pass
        return True

    def publish_landing(self, name, path):
        with self.sql() as cursor:
            spec = (
                f"FROM OPENROWSET(BULK '{path}', DATA_SOURCE='RetailLake', FORMAT='PARQUET') "
                "WITH (vendor_id BIGINT, region VARCHAR(20), units BIGINT) AS feed "
            )
            cursor.execute(f"SELECT TOP (1) vendor_id, region, units {spec}").fetchone()
            cursor.execute(
                f"CREATE OR ALTER VIEW [curated].[{identifier(name)}] AS "
                f"SELECT vendor_id, region, units {spec} "
                "WHERE region IN (SELECT region FROM access_policy.scope)"
            )

    def increment(self, name, keep):
        if name != "returns_nov":
            raise Forbidden("Incremental view has not been reviewed")
        with self.sql() as cursor:
            if not keep:
                cursor.execute("DROP VIEW IF EXISTS curated.returns_nov")
                return
            cursor.execute("""
                CREATE OR ALTER VIEW curated.returns_nov AS
                SELECT r.return_id, r.order_id, r.return_date, r.reason, r.refund_amount, r.region
                FROM curated.returns r JOIN curated.orders_nov o ON r.order_id = o.order_id AND r.region = o.region
            """)

    def publish_scores(self, job_id, attempt):
        name = "return_risk_" + job_id.replace("-", "")
        path = f"jobs/{job_id}/{attempt}/scores/*.parquet"
        with self.sql() as cursor:
            cursor.execute(f"""CREATE OR ALTER VIEW copilot_outputs.[{identifier(name)}] AS
                SELECT order_id, region, return_probability
                FROM OPENROWSET(BULK '{path}', DATA_SOURCE='WorkLake', FORMAT='PARQUET')
                WITH (order_id BIGINT, region VARCHAR(20), return_probability FLOAT) AS scores
                WHERE region IN (SELECT region FROM access_policy.scope)""")
        return name

    def lock_before_read(self, path):
        require_record(self.read(path))
        return self.lock(path)

    def order_matches(self, order_id, region):
        with self.sql() as cursor:
            cursor.execute("SELECT 1 FROM raw_retail.orders WHERE order_id=%s AND region=%s", (order_id, region))
            return bool(cursor.fetchone())

    def publish_review(self, operation, order_id, region, decision):
        # All fields have validated, CSV-safe domains. A blob is the native lake write unit.
        client = self.storage("published").get_blob_client(f"order_reviews/{operation}.csv")
        try:
            client.upload_blob(f"{operation},{order_id},{region},{decision}\n", overwrite=False)
        except ResourceExistsError:
            pass

    def pipeline(self, tail, method="GET", author=False, **kwargs):
        endpoint = f"https://{required('SYNAPSE_WORKSPACE')}.dev.azuresynapse.net"
        response = self.authorized_request(
            method, f"{endpoint}/{tail}?api-version=2020-12-01", "https://dev.azuresynapse.net",
            credential=self.author if author else self.job_runner, **kwargs,
        )
        response.raise_for_status()
        return response.json() if response.content else {}


def same_request(saved, body):
    if saved["request_hash"] != fingerprint(body):
        raise Conflict("Idempotency key reused with a different request")


def require_record(record):
    if record is None:
        raise Missing("Record was not found")
    return record
