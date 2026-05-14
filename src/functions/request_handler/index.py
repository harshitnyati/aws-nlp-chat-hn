import json
import os
import re
from time import time
import botocore.session
import openai
from aws_secretsmanager_caching import SecretCache, SecretCacheConfig
from pbagent.contentFilter import ContentFilterException
from pbagent.exceptionUtils import (
    handle_exception,
    handle_bad_request_error,
)
from pbagent.logger import get_logger
from pbagent.dbUtils import (
    update_contentFilterCause_data,
    get_specific_record,
)

service_name = "request_handler"
AWS_REGION = "us-east-1"

logger, logger_function, tracer, metrics = get_logger(
    service_name, os.environ["PS_METRICS_NAMESPACE"]
)

session = botocore.session.get_session()
client = session.create_client("secretsmanager", region_name=AWS_REGION)
cache_config = SecretCacheConfig()
cache = SecretCache(config=cache_config, client=client)
dynamo_client = session.create_client("dynamodb", region_name=AWS_REGION)
PS_OPENAI_SECRET = os.environ["PS_OPENAI_SECRET"]
PS_TRACKING_TABLE = os.environ["PS_TRACKING_TABLE"]
PS_STAGING_TABLE = os.environ.get("PS_STAGING_TABLE", "staging-table-not-configured")
PS_CI_SECRET = os.environ["PS_CI_SECRET"]


def get_openai_config():
    """Get OpenAI configuration with configurable keys."""
    openai_secret = cache.get_secret_string(PS_OPENAI_SECRET)
    config = json.loads(openai_secret)

    return {
        "model_name": config.get("pbfda_model_name"),
        "apim_key": config.get("pbfda_apim_key"),
        "cf_config": config.get("pbfda_cf_config"),
        "raw_config": config,
    }


def get_ci_config():
    """Get CI configuration with configurable keys."""
    ci_secret = cache.get_secret_string(PS_CI_SECRET)
    return json.loads(ci_secret)


def field_value_check(assistant_message):
    if "inappropriate" in assistant_message:
        if assistant_message["inappropriate"] != "":
            contentFilterCause = {
                "category": "general",
                "severity": "low",
                "details": assistant_message["inappropriate"],
            }
            raise ContentFilterException(
                assistant_message["inappropriate"], contentFilterCause
            )
        else:
            # If `inappropriate` field is empty, then remove it from the response
            assistant_message.pop("inappropriate")
    if "message" in assistant_message:
        if (
            assistant_message["message"] == ""
            and assistant_message["inappropriate"] == ""
        ):
            raise ValueError("message field value is empty, retry.")
        else:
            logger.info("message field value is populated")
    return assistant_message


def get_data(id, PS_TRACKING_TABLE, dynamo_client):
    query_params = {
        "TableName": PS_TRACKING_TABLE,
        "KeyConditionExpression": "#id = :id_value",
        "ExpressionAttributeNames": {
            "#id": "id",
            "#status": "status",
        },
        "FilterExpression": "#status IN (:status_generated, :status_completed, :status_summary_updated)",
        "ExpressionAttributeValues": {
            ":id_value": {"S": id},
            ":status_completed": {"S": "completed"},
            ":status_generated": {"S": "generated"},
            ":status_summary_updated": {"S": "summary_updated"},
        },
        "ScanIndexForward": True,  # Sort in ascending order of records
    }

    read_data = dynamo_client.query(**query_params)
    count_of_messages = read_data["Count"]
    return read_data, count_of_messages


def update_error_response(
    err, response_content, id, sort_key, contentFilterCause, status
):
    assistant_message = {
        "role": "assistant",
        "content": str(err),
    }  # response from GPT , when exception is caught is `err`
    response_content.append(assistant_message)
    update_contentFilterCause_data(
        id,
        sort_key,
        response_content,
        contentFilterCause,
        status,
        dynamo_client,
        PS_TRACKING_TABLE,
    )


def update_data(id, sort_key, input_data):
    # update_message = response_content + [assistant_message] # user message + assistant_message
    logger.info(
        json.dumps(
            {
                "message": "update_data",
                "id": id,
                "sort_key": sort_key,
                "input_data": input_data,
            },
            default=str,
        )
    )
    dynamo_client.update_item(
        TableName=PS_TRACKING_TABLE,
        Key={
            "id": {
                "S": id,
            },
            "sortKey": {"N": sort_key},
        },
        ExpressionAttributeNames={
            "#lastUpdate": "lastUpdate",
            "#inputData": "inputData",
        },
        ExpressionAttributeValues={
            ":lastUpdate": {"N": f"{int(time())}"},
            ":inputData": {
                "S": json.dumps(input_data) if input_data is not None else ""
            },
        },
        UpdateExpression="SET #lastUpdate = :lastUpdate, #inputData = :inputData",
    )


def handler(event, context):
    # Log complete event and context structures
    logger.info("=== REQUEST HANDLER - EVENT STRUCTURE ===")
    logger.info(f"Event: {json.dumps(event)}")

    # Check for customIdentifiers and other agentItem fields in the event
    if "customIdentifiers" in event:
        logger.info(f"Custom Identifiers found in event: {event['customIdentifiers']}")
    else:
        logger.info("No customIdentifiers found in event")

    # Check for other agentItem fields
    agent_item_fields = [
        "userId",
        "districtId",
        "completionType",
        "productCode",
        "scopes",
        "metrics",
        "lastUpdate",
    ]
    for field in agent_item_fields:
        if field in event:
            logger.info(f"Found {field} in event: {event[field]}")
        else:
            logger.info(f"Field {field} not found in event")

    logger.info("=== REQUEST HANDLER - CONTEXT STRUCTURE ===")
    context_info = {
        "function_name": context.function_name,
        "function_version": context.function_version,
        "invoked_function_arn": context.invoked_function_arn,
        "memory_limit_in_mb": context.memory_limit_in_mb,
        "remaining_time_in_millis": context.get_remaining_time_in_millis(),
        "aws_request_id": context.aws_request_id,
        "log_group_name": context.log_group_name,
        "log_stream_name": context.log_stream_name,
    }
    logger.info(f"Context: {json.dumps(context_info)}")

    contentFilterCause = None
    status = None

    # Get configurable credentials
    openai_config = get_openai_config()

    openai_secret_dict = openai_config["raw_config"].copy()
    openai_secret_dict["apim_key"] = openai_config["apim_key"]
    event = event[0] if type(event) is list else event
    # Read data from dynamoDB - Get the count of messages
    read_data, _ = get_data(event["id"], PS_TRACKING_TABLE, dynamo_client)
    read_data = read_data["Items"]

    # Get the record from DynamoDB for current id & sortKey
    dynamo_record = get_specific_record(
        event["id"], event["sortKey"], dynamo_client, PS_TRACKING_TABLE
    )
    logger.info(f"Dynamo Record: {json.dumps(dynamo_record, default=str)}")

    # COMPLETE DYNAMODB RECORD DUMP
    logger.info("=== COMPLETE DYNAMODB RECORD DUMP ===")
    logger.info(
        f"Full DynamoDB Record: {json.dumps(dynamo_record, default=str, indent=2)}"
    )

    # Individual field breakdown
    logger.info("=== DYNAMODB RECORD FIELDS BREAKDOWN ===")
    for field_name, field_value in dynamo_record.items():
        logger.info(f"Field: '{field_name}'")
        logger.info(f"  Type: {type(field_value)}")
        logger.info(f"  Value: {json.dumps(field_value, default=str)}")
        logger.info("  ---")

    # Check for agentItem fields in DynamoDB record
    logger.info("=== AGENTITEM FIELDS CHECK ===")
    agent_item_fields = [
        "customIdentifiers",
        "userId",
        "districtId",
        "completionType",
        "productCode",
        "scopes",
        "metrics",
        "lastUpdate",
        "status",
    ]
    for field in agent_item_fields:
        if field in dynamo_record:
            logger.info(
                f"✅ Found agentItem field '{field}': {json.dumps(dynamo_record[field], default=str)}"
            )
        else:
            logger.info(f"❌ Missing agentItem field '{field}'")

    # Access customIdentifiers directly from DynamoDB record (like staff chatbot)
    custom_identifiers = (
        dynamo_record.get("customIdentifiers", []).get("L", [])
        if "customIdentifiers" in dynamo_record
        else []
    )
    logger.info(
        f"Custom Identifiers from DynamoDB: {json.dumps(custom_identifiers, default=str)}"
    )

    # Parse each custom identifier
    if custom_identifiers:
        logger.info("=== PARSING CUSTOM IDENTIFIERS ===")
        for custom_identifier in custom_identifiers:
            key = custom_identifier.get("M", {}).get("key", {}).get("S", "")
            value = custom_identifier.get("M", {}).get("value", {}).get("S", "")
            logger.info(f"Custom Identifier - Key: {key}, Value: {value}")
    else:
        logger.info("No customIdentifiers found in DynamoDB record")

    params = json.loads(dynamo_record["request"]["S"])
    logger.info(f"Request Params: {json.dumps(params)}")

    user_persona = params.get("userProps", {}).get("persona", "DEFAULTPERSONASTAFF")
    logger.info(f"User Persona: {json.dumps(user_persona)}")

    user_message = [
        message if message["role"] == "user" else None for message in params["messages"]
    ]
    response_content = user_message
    logger.info(f"User Question: {json.dumps(user_message, default=str)}")

    update_contentFilterCause_data(
        event["id"],
        event["sortKey"],
        user_message,
        "",
        "processing",
        dynamo_client,
        PS_TRACKING_TABLE,
    )

    try:
        # Filter out None values from user_message before accessing
        valid_user_messages = [msg for msg in user_message if msg is not None]
        if not valid_user_messages:
            raise ValueError("No valid user messages found")
        user_question = valid_user_messages[-1]["content"]

        # Preserve the original request data including agentProps and userProps
        data = {
            "user_question": user_question,
            "original_request": params,  # Store the full original request
        }

        # Extract and explicitly store agentProps and userProps for easy access
        if "agentProps" in params:
            data["agentProps"] = params["agentProps"]
        if "userProps" in params:
            data["userProps"] = params["userProps"]
        if "completionType" in params:
            data["completionType"] = params["completionType"]
        if "language" in params:
            data["language"] = params["language"]
        if "streaming" in params:
            data["streaming"] = params["streaming"]

        # Store agentItem fields from the event for later access
        if "customIdentifiers" in event:
            data["customIdentifiers"] = event["customIdentifiers"]
        if "userId" in event:
            data["userId"] = event["userId"]
        if "districtId" in event:
            data["districtId"] = event["districtId"]
        if "productCode" in event:
            data["productCode"] = event["productCode"]
        if "scopes" in event:
            data["scopes"] = event["scopes"]
        if "metrics" in event:
            data["metrics"] = event["metrics"]

        logger.info(
            f"Storing enhanced data with agentProps: {data.get('agentProps', 'NOT_FOUND')}"
        )
        logger.info(
            f"Storing enhanced data with userProps: {data.get('userProps', 'NOT_FOUND')}"
        )

        # Log the COMPLETE data structure being stored
        logger.info("=== COMPLETE DATA STRUCTURE BEING STORED ===")
        logger.info(f"Full data object: {json.dumps(data, default=str, indent=2)}")

        # Log each field individually
        logger.info("=== DATA FIELDS BREAKDOWN ===")
        for key, value in data.items():
            logger.info(f"data['{key}']: {json.dumps(value, default=str)}")

        # Check if user question has any inappropriate content
        pattern = r"(?=.*\bSystem:)(?=.*\bContext:)(?:.*\bHistory:.*|.*\bUser:.*)?"
        if re.search(pattern, user_question, re.IGNORECASE | re.DOTALL):
            contentFilterCause = {
                "category": "jailbreak",
                "severity": "high",
                "details": "User Input is malicious and found prompt injection format",
            }
            raise ContentFilterException(
                "User Input is malicious and found prompt injection format, Please retry!!",
                contentFilterCause,
            )

        update_data(event["id"], event["sortKey"], data)

    # Adding exceptions
    except openai.RateLimitError as err:
        status = "ratelimiterror"
        message = (
            "Rate Limit Reached In Generating passage, Please Retry After Sometime!!"
        )
        update_data(event["id"], event["sortKey"], "")
        handle_exception(
            event,
            response_content,
            contentFilterCause,
            err,
            message,
            status,
            dynamo_client,
            PS_TRACKING_TABLE,
        )
        raise err
    except openai.BadRequestError as e:
        err = json.loads(e.response.text)
        if err["error"]["code"] == "content_filter":
            _ = handle_bad_request_error(
                e, event, response_content, dynamo_client, PS_TRACKING_TABLE
            )
            update_data(event["id"], event["sortKey"], "")
            event["is_content_filter_failed"] = True
        else:
            status = "responsegenerationfailed"
            update_data(event["id"], event["sortKey"], "")
            update_error_response(
                e,
                response_content,
                event["id"],
                event["sortKey"],
                contentFilterCause,
                status,
            )
            raise e
    except ContentFilterException as cfe:
        status = "contentfilterfailed"
        message = f"Content filter Exception from GPT. Error: {cfe}"
        handle_exception(
            event,
            response_content,
            cfe.details,
            cfe,
            message,
            status,
            dynamo_client,
            PS_TRACKING_TABLE,
        )
        update_data(event["id"], event["sortKey"], "")
        event["is_content_filter_failed"] = True
    except json.JSONDecodeError as jsonerr:
        status = "responsegenerationfailed"
        message = "JSON Decode Error Caught Inappropriate Inputs, Check The Inputs And Please Retry!!"
        update_data(event["id"], event["sortKey"], "")
        handle_exception(
            event,
            response_content,
            contentFilterCause,
            jsonerr,
            message,
            status,
            dynamo_client,
            PS_TRACKING_TABLE,
        )
        raise jsonerr
    except ValueError as ve:
        status = "valueerror"
        message = "Value Error Caught In Generating Response, Please Retry!!"
        update_data(event["id"], event["sortKey"], "")
        handle_exception(
            event,
            response_content,
            contentFilterCause,
            ve,
            message,
            status,
            dynamo_client,
            PS_TRACKING_TABLE,
        )
        raise ve
    except Exception as err:
        logger.error(
            json.dumps({"message": "GPT Call failed!", "error": str(err)}, default=str)
        )
        ins_error = err
        if isinstance(err, ValueError):
            status = "valueerror"
        else:
            status = "responsegenerationfailed"
        update_data(event["id"], event["sortKey"], "")
        update_error_response(
            ins_error,
            response_content,
            event["id"],
            event["sortKey"],
            contentFilterCause,
            status,
        )
        raise err
    return event
