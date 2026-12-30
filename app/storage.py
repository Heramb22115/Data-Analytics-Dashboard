import io
import os
import boto3

BUCKET = os.environ["OBJECT_STORAGE_BUCKET"]
ENDPOINT = os.environ["OBJECT_STORAGE_ENDPOINT"]
ACCESS_KEY = os.environ["OBJECT_STORAGE_ACCESS_KEY"]
SECRET_KEY = os.environ["OBJECT_STORAGE_SECRET_KEY"]


def get_client():
    return boto3.client(
        "s3",
        endpoint_url=ENDPOINT,
        aws_access_key_id=ACCESS_KEY,
        aws_secret_access_key=SECRET_KEY,
    )


def upload_bytes(key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
    client = get_client()
    client.put_object(Bucket=BUCKET, Key=key, Body=data, ContentType=content_type)
    return key


def download_bytes(key: str) -> bytes:
    client = get_client()
    obj = client.get_object(Bucket=BUCKET, Key=key)
    return obj["Body"].read()


def download_parquet_bytes(key: str) -> io.BytesIO:
    return io.BytesIO(download_bytes(key))