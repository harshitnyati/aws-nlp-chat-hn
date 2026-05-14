import os
import time

from services import (
    ConfigService,
    DatabaseService,
    AIService,
    ReportService,
    MessageService,
    ResponseGenerationService,
    clear_openai_config_cache,
    clear_ci_config_cache,
    clear_table_names_cache,
    clear_product_db_config_cache,
)

# Import from pbagent - this might show as unresolved in the linter but should work at runtime
from pbagent.logger import get_logger

service_name = "response_generation_handler"
AWS_REGION = "us-east-1"
_is_cold_start = True


def _force_refresh_requested(event) -> bool:
    env_flag = os.environ.get("PS_FORCE_CACHE_REFRESH", "false").lower() == "true"
    event_flag = False
    if isinstance(event, dict):
        event_flag = event.get("forceCacheRefresh") is True
    return env_flag or event_flag


logger, logger_function, tracer, metrics = get_logger(
    service_name, os.environ["PS_METRICS_NAMESPACE"]
)


def handler(event, context):
    """
    Lambda handler function that uses the refactored services architecture.

    Args:
        event: Lambda event dictionary
        context: Lambda context object

    Returns:
        Response payload
    """
    lambda_start_time = time.perf_counter()
    logger.info("=" * 80)
    logger.info("PERF: Lambda handler started")
    logger.info("=" * 80)

    try:
        global _is_cold_start

        force_refresh = _force_refresh_requested(event)

        if _is_cold_start:
            logger.info("PERF: Cold start detected - clearing caches")
        if force_refresh:
            logger.info("PERF: Force cache refresh requested - clearing caches")

        if _is_cold_start or force_refresh:
            clear_ci_config_cache()
            clear_openai_config_cache()
            clear_table_names_cache()
            clear_product_db_config_cache()
        else:
            logger.info("PERF: Retaining warm invocation caches (no clears)")

        _is_cold_start = False

        # Initialize services
        init_start = time.perf_counter()
        config_service = ConfigService(region=AWS_REGION)
        database_service = DatabaseService(config_service)
        ai_service = AIService(config_service)
        report_service = ReportService(config_service, database_service, ai_service)
        message_service = MessageService()

        # Create main orchestration service
        response_generation_service = ResponseGenerationService(
            config_service=config_service,
            database_service=database_service,
            ai_service=ai_service,
            report_service=report_service,
            message_service=message_service,
        )

        init_elapsed_ms = (time.perf_counter() - init_start) * 1000
        logger.info(f"PERF: Service initialization took {init_elapsed_ms:.2f}ms")

        # Process the request using the service
        process_start = time.perf_counter()
        result = response_generation_service.process_request(event, context)
        process_elapsed_ms = (time.perf_counter() - process_start) * 1000
        logger.info(f"PERF: Request processing took {process_elapsed_ms:.2f}ms")

        # Calculate total time
        lambda_elapsed = time.perf_counter() - lambda_start_time
        lambda_elapsed_ms = lambda_elapsed * 1000

        # Print performance summary
        logger.info("=" * 80)
        logger.info("PERF: LAMBDA ELAPSED TIME SUMMARY")
        logger.info("=" * 80)
        logger.info(f"PERF: Service Initialization:    {init_elapsed_ms:>10.2f}ms")
        logger.info(f"PERF: Request Processing:        {process_elapsed_ms:>10.2f}ms")
        logger.info(
            f"PERF: TOTAL Lambda Execution:    {lambda_elapsed_ms:>10.2f}ms ({lambda_elapsed:.3f}s)"
        )
        logger.info("=" * 80)

        return result

    except Exception as e:
        lambda_elapsed = time.perf_counter() - lambda_start_time
        lambda_elapsed_ms = lambda_elapsed * 1000
        logger.error(f"Error in response_generation_handler: {str(e)}")
        logger.info("=" * 80)
        logger.info(
            f"PERF: Lambda execution time before error: {lambda_elapsed_ms:.2f}ms ({lambda_elapsed:.3f}s)"
        )
        logger.info("=" * 80)
        raise
