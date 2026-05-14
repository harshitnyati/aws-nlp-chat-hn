"""
Response Generation Service - Main orchestration service for handling response generation.

This service consolidates the main handler logic from index.py.
"""

import json
import time
from typing import Dict, Any
from aws_lambda_powertools import Logger
import openai
from pbagent.contentFilter import ContentFilterException
from pbagent.exceptionUtils import (
    handle_exception,
    handle_bad_request_error,
)
from pbagent.openaiFunctions import GenerationLimitReachedException

logger = Logger()


class ResponseGenerationService:
    """Main orchestration service for response generation."""

    def __init__(
        self,
        config_service,
        database_service,
        ai_service,
        report_service,
        message_service,
    ):
        """
        Initialize the ResponseGenerationService.

        Args:
            config_service: Instance of ConfigService
            database_service: Instance of DatabaseService
            ai_service: Instance of AIService
            report_service: Instance of ReportService
            message_service: Instance of MessageService
        """
        self.config_service = config_service
        self.database_service = database_service
        self.ai_service = ai_service
        self.report_service = report_service
        self.message_service = message_service

    def process_request(self, event: Dict, context: Any) -> Dict:
        """
        Process the incoming request and generate a response.

        Args:
            event: Lambda event dictionary
            context: Lambda context object

        Returns:
            Response payload dictionary
        """
        start_perf = time.perf_counter()
        logger.info("PERF: ResponseGenerationService.process_request started")

        # Log event and context
        logger.info("=== RESPONSE GENERATION HANDLER - EVENT STRUCTURE ===")
        logger.info(f"Event: {json.dumps(event)}")

        logger.info("=== RESPONSE GENERATION HANDLER - CONTEXT STRUCTURE ===")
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
        logger.info(f"Context: {json.dumps(context_info, default=str)}")

        payload = event["Payload"]
        logger.info(f"Payload: {json.dumps(payload, default=str)}")

        contentFilterCause = None

        # Get configurable credentials
        config_start = time.perf_counter()
        openai_config = self.config_service.get_openai_config()
        config_elapsed_ms = (time.perf_counter() - config_start) * 1000
        logger.info(f"PERF: get_openai_config took {config_elapsed_ms:.2f}ms")

        model_name = openai_config["model_name"]
        openai_secret_dict = openai_config["raw_config"].copy()
        openai_secret_dict["apim_key"] = openai_config["apim_key"]
        content_filter_config = json.loads(openai_config["cf_config"])

        # Azure OpenAI client
        client_start = time.perf_counter()
        gpt_client = self.ai_service.create_gpt4_client(openai_secret_dict)
        client_elapsed_ms = (time.perf_counter() - client_start) * 1000
        logger.info(f"PERF: create_gpt4_client took {client_elapsed_ms:.2f}ms")

        # TODO: Remove this once we have a way to get the error message from the payload
        error_message = ""

        try:
            # Get the record from DynamoDB for current id & sortKey
            dynamo_start = time.perf_counter()
            table_names = self.config_service.get_table_names()
            dynamo_record = self.database_service.get_specific_record(
                payload["id"],
                payload["sortKey"],
                table_names["tracking_table"],
            )

            # Also try to get data from the staging table
            try:
                staging_record = self.database_service.get_specific_record(
                    payload["id"],
                    payload["sortKey"],
                    table_names["staging_table"],
                )
                logger.info("=== STAGING TABLE RECORD ===")
                logger.info(
                    f"Staging record: {json.dumps(staging_record, default=str)}"
                )

                # Check for customIdentifiers in staging table
                if "customIdentifiers" in staging_record:
                    logger.info(
                        f"Custom Identifiers found in STAGING table: {staging_record['customIdentifiers']}"
                    )
                else:
                    logger.info("No customIdentifiers found in STAGING table")

            except Exception as e:
                logger.warning(f"Failed to access staging table: {e}")
                staging_record = None

            dynamo_elapsed_ms = (time.perf_counter() - dynamo_start) * 1000
            logger.info(f"PERF: DynamoDB record fetch took {dynamo_elapsed_ms:.2f}ms")

            # Stream update 1: Starting to process question
            try:
                self.database_service.update_data(
                    payload["id"],
                    payload["sortKey"],
                    [
                        {
                            "role": "assistant",
                            "content": {"message": "Understanding your question..."},
                        }
                    ],
                    "token_updated",
                )
                logger.info("Streaming update 1 sent: Understanding your question...")
            except Exception as e:
                logger.warning(f"Failed to send streaming update 1: {e}")

            logger.info(f"Dynamo record: {json.dumps(dynamo_record, default=str)}")

            # Log complete DynamoDB record
            logger.info("=== COMPLETE DYNAMODB RECORD DUMP ===")
            logger.info(
                f"Full DynamoDB Record: {json.dumps(dynamo_record, default=str, indent=2)}"
            )

            # Extract agent item fields
            agent_item_data = self.message_service.extract_custom_identifiers(
                dynamo_record
            )

            logger.info(f"Agent item data: {json.dumps(agent_item_data, default=str)}")

            params = json.loads(dynamo_record["request"]["S"])

            # Extract user messages
            user_messages = self.message_service.extract_user_message(params)
            logger.info(f"User messages: {json.dumps(user_messages, default=str)}")

            response_content = user_messages

            # Get the last user message
            user_question = user_messages[-1]["content"]
            user_question = user_question.replace("'", "''")

            # Update error message, or followup question and if not both, then generate response
            if error_message != "":
                logger.info(f"Error message found: {error_message}")
                assistant_message = {"message": error_message}
            else:
                # Extract agent and user props
                agent_props = self.message_service.extract_agent_props(
                    params, dynamo_record
                )
                user_props = self.message_service.extract_user_props(
                    params, dynamo_record
                )

                assignment_id = agent_props.get("assignmentId") or agent_props.get(
                    "assignment_id"
                )
                filter_values = (
                    agent_props.get("filterValues")
                    or agent_props.get("filter_values")
                    or {}
                )

                # Log the extraction attempt for debugging
                logger.info(
                    f"Agent props extraction - found: {bool(agent_props)}, assignmentId: {assignment_id}"
                )

                user_security_data = user_props.get("userSecurityData", {})
                logger.info(
                    f"User props extraction - found: {bool(user_props)}, has security data: {bool(user_security_data)}"
                )

                if assignment_id:
                    logger.info(
                        f"Using PBFDA Report AI path for assignment_id: {assignment_id}, filter_values: {filter_values}"
                    )
                    logger.info(
                        f"User security data: {json.dumps(user_security_data, default=str)}"
                    )

                    report_start = time.perf_counter()
                    logger.info("PERF: Starting ReportService.answer call")
                    result = self.report_service.answer(
                        assignment_id=assignment_id,
                        filter_values=filter_values,
                        user_question=user_question,
                        chat_history=params.get("messages", []),
                        gpt_client=gpt_client,
                        model_name=model_name,
                        content_filter_config=content_filter_config,
                        user_security_data=user_security_data,
                        payload_id=payload["id"],
                        sort_key=payload["sortKey"],
                    )
                    report_elapsed_ms = (time.perf_counter() - report_start) * 1000
                    logger.info(
                        f"PERF: ReportService.answer call completed in {report_elapsed_ms:.2f}ms"
                    )
                    logger.info(
                        f"ReportService result: {json.dumps(result, default=str)}"
                    )

                    if result.get("status") == "success":
                        assistant_message = {
                            "message": result.get("message", ""),
                            "suggestions": result.get("suggested_questions", []),
                        }
                    else:
                        assistant_message = {
                            "message": "Unable to generate a response right now.",
                            "suggestions": [
                                "Summarize the key insights from this report",
                                "Explain trends in the data",
                                "What patterns stand out in the data?",
                            ],
                        }
                else:
                    # No fallback. Return a message to the user.
                    logger.error(
                        "No assignmentId found in agentProps. Returning a message to the user."
                    )
                    assistant_message = (
                        "Please provide an assignmentId in the agentProps"
                    )

            response_content = self.message_service.build_response_content(
                user_messages, assistant_message
            )

            update_start = time.perf_counter()
            self.database_service.update_data(
                payload["id"],
                payload["sortKey"],
                response_content,
                "generated",
            )
            update_elapsed_ms = (time.perf_counter() - update_start) * 1000
            logger.info(f"PERF: DynamoDB update_data took {update_elapsed_ms:.2f}ms")

            total_elapsed_ms = (time.perf_counter() - start_perf) * 1000
            logger.info(
                f"PERF: ResponseGenerationService.process_request completed successfully in {total_elapsed_ms:.2f}ms ({total_elapsed_ms / 1000:.3f}s)"
            )

        # Exception handling
        except openai.RateLimitError as err:
            status = "ratelimiterror"
            message = "Rate Limit Reached In Generating passage, Please Retry After Sometime!!"
            table_names = self.config_service.get_table_names()
            handle_exception(
                payload,
                response_content,
                contentFilterCause,
                err,
                message,
                status,
                self.database_service._dynamo_client,
                table_names["tracking_table"],
            )
            raise err

        except openai.BadRequestError as e:
            err = json.loads(e.response.text)
            if err["error"]["code"] == "content_filter":
                table_names = self.config_service.get_table_names()
                _ = handle_bad_request_error(
                    e,
                    payload,
                    response_content,
                    self.database_service._dynamo_client,
                    table_names["tracking_table"],
                )
                payload["is_content_filter_failed"] = True
            else:
                status = "responsegenerationfailed"
                self.database_service.update_error_response(
                    e,
                    response_content,
                    payload["id"],
                    payload["sortKey"],
                    contentFilterCause,
                    status,
                )
                raise e

        except ContentFilterException as cfe:
            logger.error(
                json.dumps(
                    {"message": "GPT Content filter Exception", "error": str(cfe)},
                    default=str,
                )
            )
            status = "contentfilterfailed"
            message = f"Content filter Exception from GPT. Error: {cfe}"
            table_names = self.config_service.get_table_names()
            handle_exception(
                payload,
                response_content,
                cfe.details,
                cfe,
                message,
                status,
                self.database_service._dynamo_client,
                table_names["tracking_table"],
            )
            payload["is_content_filter_failed"] = True

        except GenerationLimitReachedException as gle:
            logger.error(
                {
                    "message": "Generation Limit Exceeded when generating response, Please ask a different question",
                    "error": gle.details,
                }
            )
            response = {
                "message": "The answer to the question you asked is too long for me to answer. Please ask a different question."
            }
            response_content = self.message_service.build_response_content(
                user_messages, response
            )
            self.database_service.update_data(
                payload["id"], payload["sortKey"], response_content, "generated"
            )

        except json.JSONDecodeError as jsonerr:
            status = "responsegenerationfailed"
            message = "JSON Decode Error Caught Inappropriate Inputs, Check The Inputs And Please Retry!!"
            table_names = self.config_service.get_table_names()
            handle_exception(
                payload,
                response_content,
                contentFilterCause,
                jsonerr,
                message,
                status,
                self.database_service._dynamo_client,
                table_names["tracking_table"],
            )
            raise jsonerr

        except ValueError as ve:
            status = "valueerror"
            message = "Value Error Caught In Generating Response, Please Retry!!"
            table_names = self.config_service.get_table_names()
            handle_exception(
                payload,
                response_content,
                contentFilterCause,
                ve,
                message,
                status,
                self.database_service._dynamo_client,
                table_names["tracking_table"],
            )
            raise ve

        except Exception as err:
            logger.error(
                json.dumps(
                    {"message": "GPT Call failed!", "error": str(err)}, default=str
                )
            )
            if isinstance(err, ValueError):
                status = "valueerror"
            else:
                status = "responsegenerationfailed"
            self.database_service.update_error_response(
                err,
                response_content,
                payload["id"],
                payload["sortKey"],
                contentFilterCause,
                status,
            )
            raise err

        return payload
