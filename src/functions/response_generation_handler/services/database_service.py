"""
Database Service - Handles all database operations for both Snowflake and DynamoDB.

This service consolidates database functionality with performance optimizations including:
- Connection caching for Lambda container reuse
- Performance timing metrics
- Table name caching to avoid repeated metadata queries
"""

import json
import os
import re
import time
from typing import Dict, Tuple, Optional, List
import botocore.session
import snowflake.connector
import pandas as pd
from aws_lambda_powertools import Logger

logger = Logger()

# Connection cache configuration for Lambda container reuse
_connection_cache = None
_last_connection_time = 0
CONNECTION_MAX_AGE = 600  # 10 minutes - balances performance vs credential rotation

# Module-level cache for table names by product (reused across entire Lambda execution)
_table_names_cache: Dict[str, Tuple[set, float]] = {}

# Module-level cache for product DB config (reused across entire Lambda execution)
_product_db_config_cache: Dict[str, Tuple[Tuple[str, str], float]] = {}

TABLE_NAMES_CACHE_TTL_SECONDS = int(
    os.environ.get("PS_TABLE_NAMES_CACHE_TTL_SECONDS", "1800")
)
PRODUCT_DB_CACHE_TTL_SECONDS = int(
    os.environ.get("PS_PRODUCT_DB_CACHE_TTL_SECONDS", "600")
)


def clear_table_names_cache():
    """Clear the table names cache. Should be called at the start of each Lambda invocation."""
    global _table_names_cache
    _table_names_cache = {}


def clear_product_db_config_cache():
    """Clear the product DB config cache. Should be called at the start of each Lambda invocation."""
    global _product_db_config_cache
    _product_db_config_cache = {}


def _is_cache_valid(timestamp: Optional[float], ttl_seconds: int) -> bool:
    if timestamp is None:
        return False
    if ttl_seconds <= 0:
        return False
    return (time.time() - timestamp) < ttl_seconds


class DatabaseService:
    """Centralized database operations service for Snowflake and DynamoDB."""

    def __init__(self, config_service):
        """
        Initialize the DatabaseService.

        Args:
            config_service: Instance of ConfigService for getting configurations
        """
        self.config_service = config_service
        self._session = botocore.session.get_session()
        self._dynamo_client = self._session.create_client(
            "dynamodb", region_name="us-east-1"
        )
        self._sf_conn = None

    # ===== Snowflake Operations =====

    def connect_snowflake(
        self, database: str = None, schema: str = None, caller: str = "unknown"
    ):
        """
        Create a flexible Snowflake connection with caching for Lambda container reuse.

        Args:
            database: Optional database name. If None, uses app_db from config
            schema: Optional schema name. If None, uses app_schema from config
            caller: Optional context string indicating who is requesting the connection

        Returns:
            Snowflake connection object

        Reuses cached connection if:
        - Connection exists and is valid (passes SELECT 1 test)
        - Connection age is within CONNECTION_MAX_AGE (10 minutes)
        - Database/schema match defaults (can switch context instead of new connection)

        Creates new connection if:
        - No cached connection exists
        - Cached connection is invalid/closed
        - Cached connection is too old (credential rotation safety)
        """
        global _connection_cache, _last_connection_time

        start_time = time.perf_counter()

        params = self.config_service.get_connection_params()

        # Use provided database/schema or fall back to app defaults
        target_db = database or params["app_db"]
        target_schema = schema or params["app_schema"]

        # Check if we have a cached connection
        if _connection_cache:
            try:
                # Validate connection is still alive with a simple query
                cursor = _connection_cache.cursor()
                cursor.execute("SELECT 1")
                cursor.close()

                # Check if connection is still within max age
                age = time.time() - _last_connection_time
                if age < CONNECTION_MAX_AGE:
                    # Switch context if needed (much faster than new connection)
                    if target_db or target_schema:
                        try:
                            cursor = _connection_cache.cursor()
                            # Combine both USE commands into a single statement to reduce round-trips
                            if target_db and target_schema:
                                cursor.execute(
                                    f"USE DATABASE {target_db}; USE SCHEMA {target_schema};"
                                )
                            elif target_db:
                                cursor.execute(f"USE DATABASE {target_db}")
                            elif target_schema:
                                cursor.execute(f"USE SCHEMA {target_schema}")
                            cursor.close()
                        except Exception as e:
                            logger.warning(f"Failed to switch context: {e}")
                            # Continue to use cached connection anyway

                    elapsed_ms = (time.perf_counter() - start_time) * 1000
                    logger.info(
                        f"PERF: Reused cached Snowflake connection ({age:.1f}s old) for {caller} to {target_db}.{target_schema} in {elapsed_ms:.2f}ms"
                    )
                    return _connection_cache
                else:
                    logger.info(
                        f"Cached connection expired ({age:.1f}s > {CONNECTION_MAX_AGE}s), creating new one"
                    )
                    try:
                        _connection_cache.close()
                    except Exception:
                        pass  # Ignore close errors on expired connections
                    _connection_cache = None
            except Exception as e:
                logger.warning(
                    f"Cached connection validation failed: {e}, creating new one"
                )
                _connection_cache = None

        # Create new connection
        logger.info(f"PERF: Creating NEW Snowflake connection for {caller}")

        try:
            connect_start = time.perf_counter()

            # Prepare connection parameters
            connection_params = {
                "account": params["account"],
                "user": params["user"],
                "role": params["role"],
                "warehouse": params["warehouse"],
                "database": target_db,
                "schema": target_schema,
                # Performance optimizations
                "client_session_keep_alive": True,  # Keep connection alive longer
                "session_parameters": {
                    "QUERY_TAG": "pbfda_reports_handler",  # For monitoring
                    "USE_CACHED_RESULT": "TRUE",  # Enable result caching
                    "QUERY_RESULT_FORMAT": "ARROW",  # Use Arrow format for faster data transfer
                    "BINARY_OUTPUT_FORMAT": "BASE64",  # Optimize binary data transfer
                    "TIMESTAMP_OUTPUT_FORMAT": "YYYY-MM-DD HH24:MI:SS.FF3",  # Optimize timestamp format
                    "MULTI_STATEMENT_COUNT": "0",  # Disable multi-statement for security
                    "AUTOCOMMIT": "TRUE",  # Enable autocommit for read operations
                },
            }

            # Use private key authentication
            if not params.get("sf_private_key") or not params.get("sf_passphrase"):
                raise ValueError(
                    "Private key authentication required. SF_PRIVATE_KEY and SF_PRIVATE_KEY_PASSPHRASE must be set in AWS Secrets Manager"
                )

            logger.info("Using private key authentication for Snowflake connection")
            # Process the private key
            private_key_bytes = self.config_service.process_private_key(
                params["sf_private_key"], params["sf_passphrase"]
            )
            connection_params["private_key"] = private_key_bytes

            conn = snowflake.connector.connect(**connection_params)
            connect_elapsed = (time.perf_counter() - connect_start) * 1000

            # Cache the connection for reuse in subsequent Lambda invocations
            _connection_cache = conn
            _last_connection_time = time.time()

            elapsed_ms = (time.perf_counter() - start_time) * 1000
            logger.info(
                f"PERF: NEW Snowflake connection to {target_db}.{target_schema} TOTAL time {elapsed_ms:.2f}ms (connect: {connect_elapsed:.2f}ms)"
            )
            logger.info("Snowflake connection established successfully")
            return conn
        except Exception as e:
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            logger.error(f"Failed to connect to Snowflake: {e}")
            logger.info(f"PERF: Snowflake connection failed after {elapsed_ms:.2f}ms")
            raise

    def connect_to_app_db(self):
        """Create connection to the app database (for metadata, reports, config)."""
        return self.connect_snowflake(caller="connect_to_app_db")

    def connect_to_product_db(self, product_code: str):
        """Create connection to a product-specific database."""
        product_db, product_schema = self.get_product_db_config(product_code)
        return self.connect_snowflake(
            database=product_db,
            schema=product_schema,
            caller=f"connect_to_product_db:{product_code}",
        )

    def ensure_connection(self):
        """Ensure Snowflake connection is established using the shared cache logic."""
        self._sf_conn = self.connect_snowflake(caller="ensure_connection")

    def get_product_db_config(self, product_code: str) -> Tuple[str, str]:
        """
        Get product-specific database and schema from config table (with caching).

        Args:
            product_code: Product code (e.g., 'SIS', 'SGY', 'PM')

        Returns:
            Tuple of (database, schema) for the product

        Caches results per product code for the entire Lambda execution to avoid
        repeated config table queries (~100ms saved per cached lookup).
        """
        global _product_db_config_cache

        # Return cached result if available
        if product_code in _product_db_config_cache:
            cached_value, cached_at = _product_db_config_cache[product_code]
            if _is_cache_valid(cached_at, PRODUCT_DB_CACHE_TTL_SECONDS):
                logger.info(
                    f"PERF: Reusing cached DB config for product {product_code} (no config query)"
                )
                return cached_value
            logger.info(
                f"PERF: Cached DB config for product {product_code} expired; refreshing"
            )

        start_time = time.perf_counter()
        logger.info(
            f"PERF: Fetching DB config from config table for product {product_code}"
        )

        self.ensure_connection()
        cursor = self._sf_conn.cursor()
        try:
            # Get configurable parameters
            params = self.config_service.get_connection_params()
            config_table = params.get("config_table")

            # Query the config table for product-specific DB/schema
            sql = f"""
                SELECT APPCONFIGKEY, APPCONFIGVALUE 
                FROM {params["app_db"]}.{params["app_schema"]}.{config_table} 
                WHERE APPCONFIGKEY LIKE %s
            """
            cursor.execute(sql, (f"{product_code}_%",))
            config_rows = cursor.fetchall()

            config_dict = {row[0]: row[1] for row in config_rows}

            # Map product codes to expected config keys
            db_key = f"{product_code}_DB"
            schema_key = f"{product_code}_SCHEMA"

            database = config_dict.get(db_key)
            schema = config_dict.get(schema_key)

            if not database or not schema:
                # Fallback to default mappings if not in config
                defaults = {
                    "SIS": ("SIS_DB", "SIS_SCHEMA"),
                    "SGY": ("SGY_DB", "SGY_CORE_SCHEMA"),
                    "PM": ("PM_DB", "PM_SCHEMA"),
                    "UIHN": ("UIHN_DB", "UIHN_SCHEMA"),
                    "PBLU": ("PBLU_DB", "PBLU_SCHEMA"),
                    "TALENT": ("TALENT_DB", "TALENT_SCHEMA"),
                }
                if product_code in defaults:
                    db_key, schema_key = defaults[product_code]
                    database = config_dict.get(db_key)
                    schema = config_dict.get(schema_key)

            params = self.config_service.get_connection_params()
            result = (database or params["app_db"], schema or params["app_schema"])

            # Cache the result for subsequent calls
            _product_db_config_cache[product_code] = (result, time.time())
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            logger.info(
                f"PERF: Cached DB config for product {product_code}: {result[0]}.{result[1]} in {elapsed_ms:.2f}ms"
            )
            return result

        except Exception as e:
            logger.error(f"Error fetching product config for {product_code}: {e}")
            # Return safe defaults from config
            params = self.config_service.get_connection_params()
            return params["app_db"], params["app_schema"]
        finally:
            cursor.close()

    def execute_sql(
        self, sql_query: str, product_code: str
    ) -> Tuple[Optional[pd.DataFrame], Optional[str]]:
        """
        Execute SQL query on product-specific database.

        Args:
            sql_query: SQL query to execute
            product_code: Product code for database routing

        Returns:
            Tuple of (DataFrame with results, error message if any)
        """
        start_time = time.perf_counter()

        if re.search(r";\s*$", sql_query) is None:
            sql_query = sql_query + ";"

        # Create connection to the product-specific database
        conn = self.connect_to_product_db(product_code)

        cursor = conn.cursor()
        try:
            query_start = time.perf_counter()
            cursor.execute(sql_query)
            rows = cursor.fetchall()
            cols = [d[0] for d in cursor.description]
            df = pd.DataFrame(rows, columns=cols)

            query_elapsed = (time.perf_counter() - query_start) * 1000
            total_elapsed = (time.perf_counter() - start_time) * 1000
            logger.info(
                f"PERF: SQL execution returned {len(df)} rows in {query_elapsed:.2f}ms (total: {total_elapsed:.2f}ms)"
            )
            return df, None
        except Exception as e:
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            logger.error(f"PERF: SQL execution failed after {elapsed_ms:.2f}ms: {e}")
            return None, str(e)
        finally:
            cursor.close()
            # Don't close connection - it's cached at module level for reuse

    def get_actual_table_names(self, product_code: str) -> set:
        """
        Get actual table names from metadata table for a product (with caching).

        Caches results per product code for the entire Lambda execution to avoid
        repeated metadata queries (~300ms saved per cached lookup).

        Args:
            product_code: Product code (e.g., 'SIS', 'SGY', 'PM')

        Returns:
            Set of uppercase table names for the product
        """
        global _table_names_cache

        # Return cached result if available
        if product_code in _table_names_cache:
            cached_value, cached_at = _table_names_cache[product_code]
            if _is_cache_valid(cached_at, TABLE_NAMES_CACHE_TTL_SECONDS):
                logger.info(
                    f"PERF: Reusing cached table names for product {product_code} (no metadata query)"
                )
                return cached_value
            logger.info(
                f"PERF: Cached table names for product {product_code} expired; refreshing"
            )

        start_time = time.perf_counter()
        logger.info(
            f"PERF: Fetching table names from metadata for product {product_code}"
        )

        params = self.config_service.get_connection_params()
        app_db = params.get("app_db")
        app_schema = params.get("app_schema")
        metadata_table = params.get("product_metadata_table")

        if not all([app_db, app_schema, metadata_table, product_code]):
            return set()

        conn = self.connect_snowflake(caller=f"get_actual_table_names:{product_code}")
        if not conn:
            return set()

        cursor = conn.cursor()
        try:
            sql = f"""
                SELECT DISTINCT UPPER(TABLE_NAME)
                FROM {app_db}.{app_schema}.{metadata_table}
                WHERE UPPER(PRODUCT) = UPPER(%s) AND UPPER(TYPE) ILIKE 'TABLE'
            """
            cursor.execute(sql, (product_code,))
            rows = cursor.fetchall()
            result_set = {row[0] for row in rows}

            # Cache the result for subsequent calls
            _table_names_cache[product_code] = (result_set, time.time())
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            logger.info(
                f"PERF: Cached {len(result_set)} table names for product {product_code} in {elapsed_ms:.2f}ms"
            )
            return result_set
        except Exception as e:
            logger.warning(f"Failed to get table names for product {product_code}: {e}")
            return set()
        finally:
            cursor.close()
            # Don't close connection - it's cached at module level for reuse

    # ===== DynamoDB Operations =====

    def get_data(self, id: str, table_name: str) -> Tuple[Dict, int]:
        """
        Get data from DynamoDB for a specific id.

        Args:
            id: The id to query
            table_name: Name of the DynamoDB table

        Returns:
            Tuple of (query result, count of messages)
        """
        query_params = {
            "TableName": table_name,
            "KeyConditionExpression": "#id = :id_value",
            "ExpressionAttributeNames": {
                "#id": "id",
                "#status": "status",
            },
            "FilterExpression": "#status <>  :status_contentfilterfailed",
            "ExpressionAttributeValues": {
                ":id_value": {"S": id},
                ":status_contentfilterfailed": {"S": "contentfilterfailed"},
            },
            "ScanIndexForward": True,  # Sort in ascending order of records
        }

        read_data = self._dynamo_client.query(**query_params)
        count_of_messages = read_data["Count"]

        return read_data, count_of_messages

    def update_data(self, id: str, sort_key: str, response_content: List, status: str):
        """
        Update data in DynamoDB.

        Args:
            id: The id to update
            sort_key: The sort key
            response_content: Content to update
            status: Status to set
        """
        table_names = self.config_service.get_table_names()

        logger.info(
            {
                "message": "update_data",
                "id": id,
                "sort_key": sort_key,
                "status": status,
                "response_content": response_content,
            }
        )

        self._dynamo_client.update_item(
            TableName=table_names["tracking_table"],
            Key={
                "id": {"S": id},
                "sortKey": {"N": sort_key},
            },
            ExpressionAttributeNames={
                "#status": "status",
                "#lastUpdate": "lastUpdate",
                "#content": "content",
            },
            ExpressionAttributeValues={
                ":status": {"S": status},
                ":lastUpdate": {"N": f"{int(time.time())}"},
                ":content": {
                    "S": json.dumps(response_content)
                    if response_content is not None
                    else ""
                },
            },
            UpdateExpression="SET #status = :status, #lastUpdate = :lastUpdate, #content = :content",
        )

    def update_error_response(
        self, err, response_content, id, sort_key, contentFilterCause, status
    ):
        """
        Update error response in DynamoDB.

        Args:
            err: Error object
            response_content: Response content to update
            id: The id to update
            sort_key: The sort key
            contentFilterCause: Content filter cause if any
            status: Status to set
        """
        from pbagent.dbUtils import update_contentFilterCause_data

        table_names = self.config_service.get_table_names()

        assistant_message = {
            "role": "assistant",
            "content": str(err),
        }  # response from GPT, when exception is caught is `err`
        response_content.append(assistant_message)

        update_contentFilterCause_data(
            id,
            sort_key,
            response_content,
            contentFilterCause,
            status,
            self._dynamo_client,
            table_names["tracking_table"],
        )

    def get_specific_record(self, id: str, sort_key: str, table_name: str) -> Dict:
        """
        Get a specific record from DynamoDB.

        Args:
            id: The id to query
            sort_key: The sort key
            table_name: Name of the DynamoDB table

        Returns:
            The specific record
        """
        from pbagent.dbUtils import get_specific_record

        return get_specific_record(
            id,
            sort_key,
            self._dynamo_client,
            table_name,
        )
