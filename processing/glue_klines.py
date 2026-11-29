"""Glue ETL job (cs-raw-to-parquet): raw JSON-lines zone -> de-duplicated Parquet tables.

  raw/prices.klines/dt=*/hour=*/*.json  ->  processed/klines/dt=*/   (unique per symbol + minute)
  raw/news.raw/dt=*/hour=*/*.json       ->  processed/news/dt=*/     (unique per URL)

The lake sink commits Kafka offsets only after writing, so a crash can write the same minute
twice: this job is where those duplicates disappear. Only the partitions present in the input
are rewritten (dynamic overwrite), so re-running the job is safe. The crawler cs-processed then
registers both tables in the Glue database for Athena.

Runs on AWS Glue 4.0 (Spark 3.3). Job argument: --BUCKET <data-lake bucket>.
Optional: --DAYS N limits the input to the last N days (default 3; 0 = everything).
"""
import sys
from datetime import datetime, timedelta, timezone

import boto3
from awsglue.utils import getResolvedOptions
from pyspark.sql import SparkSession, functions as F

args = getResolvedOptions(sys.argv, ["BUCKET"])
days = 3
if "--DAYS" in sys.argv:
    days = int(getResolvedOptions(sys.argv, ["DAYS"])["DAYS"])
bucket = args["BUCKET"]

spark = (SparkSession.builder.appName("cs-raw-to-parquet")
         .config("spark.sql.sources.partitionOverwriteMode", "dynamic").getOrCreate())


s3 = boto3.client("s3")


def has_objects(prefix: str) -> bool:
    return s3.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=1).get("KeyCount", 0) > 0


def input_paths(topic: str) -> list[str]:
    """Only folders that exist: Spark fails the whole read on one missing path."""
    prefixes = [f"raw/{topic}/"] if days <= 0 else [
        f"raw/{topic}/dt={datetime.now(timezone.utc).date() - timedelta(days=i):%Y-%m-%d}/"
        for i in range(days)]
    return [f"s3://{bucket}/{p}" for p in prefixes if has_objects(p)]


def read(topic: str):
    paths = input_paths(topic)
    if not paths:
        print(f"skip {topic}: no raw data in the selected days")
        return None
    try:
        # basePath keeps dt (and hour) as columns from the folder names
        return spark.read.option("basePath", f"s3://{bucket}/raw/{topic}/").json(paths)
    except Exception as e:  # no data yet for those days (e.g. right after deployment)
        print(f"skip {topic}: {e}")
        return None


klines = read("prices.klines")
if klines is not None and "open_time_ms" in klines.columns:
    (klines.dropDuplicates(["symbol", "open_time_ms"])
           .withColumn("open_time", F.to_timestamp(F.col("open_time_ms") / 1000))
           .drop("hour")
           .repartition("dt")
           .write.mode("overwrite").partitionBy("dt").parquet(f"s3://{bucket}/processed/klines/"))
    print("klines written")

news = read("news.raw")
if news is not None and "url" in news.columns:
    (news.dropDuplicates(["url"])
         .withColumn("published", F.to_timestamp(F.col("published_ms") / 1000))
         .withColumn("coins", F.concat_ws(",", "coins"))   # array -> "BTCUSDT,ETHUSDT" (simple in SQL)
         .drop("hour")
         .repartition("dt")
         .write.mode("overwrite").partitionBy("dt").parquet(f"s3://{bucket}/processed/news/"))
    print("news written")
