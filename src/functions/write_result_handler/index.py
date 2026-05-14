import json
import os
import time

import boto3
import botocore.session

# from aws_lambda_powertools import Tracer
from aws_secretsmanager_caching import SecretCache, SecretCacheConfig
from pbagent.openaiFunctions import create_gpt4_client
from pbagent.summary import summarize, buffer_window_size
from pbagent.logger import get_logger

service_name = "write_result_handler"
logger, logger_function, tracer, metrics = get_logger(
    service_name, os.environ["PS_METRICS_NAMESPACE"]
)
# tracer = Tracer(service=service_name)

AWS_REGION = "us-east-1"
session = botocore.session.get_session()
client = session.create_client("secretsmanager", region_name=AWS_REGION)
dynamoClient = boto3.client("dynamodb", region_name=AWS_REGION)
cache_config = SecretCacheConfig()
cache = SecretCache(config=cache_config, client=client)

env_name = os.environ["PS_NAMESPACE"]


# @tracer.capture_lambda_handler
def handler(event, lambda_context):
    # Log complete event and context structures
    logger.info("=== WRITE RESULT HANDLER - EVENT STRUCTURE ===")
    logger.info(f"Event: {json.dumps(event, default=str)}")
    logger.info("=== WRITE RESULT HANDLER - CONTEXT STRUCTURE ===")
    context_info = {
        "function_name": lambda_context.function_name,
        "function_version": lambda_context.function_version,
        "invoked_function_arn": lambda_context.invoked_function_arn,
        "memory_limit_in_mb": lambda_context.memory_limit_in_mb,
        "remaining_time_in_millis": lambda_context.get_remaining_time_in_millis(),
        "aws_request_id": lambda_context.aws_request_id,
        "log_group_name": lambda_context.log_group_name,
        "log_stream_name": lambda_context.log_stream_name,
    }
    logger.info(f"Context: {json.dumps(context_info, default=str)}")
    # get openai and model credentials
    secret_name = os.environ["PS_OPENAI_SECRET"]
    secret = cache.get_secret_string(secret_name)
    secret_dict = json.loads(secret)
    secret_dict["apim_key"] = secret_dict["pbfda_apim_key"]

    engine = secret_dict["pbfda_model_name"]
    # azure-openai client
    gpt_client = create_gpt4_client(secret_dict)
    print(
        "Running write-result-handler with event",
        event,
        "AWS_LAMBDA_FUNCTION_NAME",
        os.environ.get("AWS_LAMBDA_FUNCTION_NAME"),
    )
    tableName = os.environ["PS_TRACKING_TABLE"]
    event = event[0] if type(event) is list else event
    print("Event: ", event)
    payload = event["Payload"]
    print("Payload: ", payload)

    id = payload["id"]
    sort_key = payload["sortKey"]
    is_content_filter_failed = payload.get("is_content_filter_failed", False)
    is_cistore_not_found = payload.get("is_cistore_not_found", False)
    if not (is_content_filter_failed or is_cistore_not_found):
        # Update the data in dynamodb
        update_status(id, sort_key, tableName, "completed")

    # call summarization GPT
    # if sortkey = 9 --> 9>= buffer_window_size-1
    if int(sort_key) >= buffer_window_size - 1:
        summarize(id, sort_key, gpt_client, dynamoClient, tableName, engine)
    else:
        logger.info(
            "SortKey has not reached (buffer_window_size-1) to start summarization."
        )

    return payload


def update_status(id, sort_key, tableName, status):
    dynamoClient.update_item(
        TableName=tableName,
        Key={
            "id": {
                "S": id,
            },
            "sortKey": {"N": sort_key},
        },
        UpdateExpression="set #status=:status, #lastUpdate=:lastUpdate",
        ExpressionAttributeNames={"#status": "status", "#lastUpdate": "lastUpdate"},
        ExpressionAttributeValues={
            ":status": {"S": f"{status}"},
            ":lastUpdate": {"N": f"{int(time.time())}"},
        },
    )
