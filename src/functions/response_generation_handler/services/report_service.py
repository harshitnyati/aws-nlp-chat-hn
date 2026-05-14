"""
Report Service - Handles all report-related operations including metadata, SQL generation, execution, and parsing.

This service consolidates report functionality from report_ai_adapter.py.
"""

import json
import re
import sqlparse
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Any, List, Optional, Tuple
from aws_lambda_powertools import Logger

logger = Logger()


class ReportService:
    """Centralized report operations service for metadata, SQL generation, execution, and parsing."""

    def __init__(self, config_service, database_service, ai_service):
        """
        Initialize the ReportService.

        Args:
            config_service: Instance of ConfigService
            database_service: Instance of DatabaseService
            ai_service: Instance of AIService
        """
        self.config_service = config_service
        self.database_service = database_service
        self.ai_service = ai_service

    # ===== Report Metadata Operations =====

    def fetch_report_metadata(self, assignment_id: str) -> Optional[Dict[str, Any]]:
        """
        Fetch report metadata using RBAC approach.

        Args:
            assignment_id: Assignment ID to fetch metadata for

        Returns:
            Report metadata dictionary or None if not found
        """
        start_time = time.perf_counter()
        logger.info(f"PERF: Fetching report metadata for assignment_id={assignment_id}")

        self.database_service.ensure_connection()
        cursor = self.database_service._sf_conn.cursor()
        try:
            # Get configurable parameters
            params = self.config_service.get_connection_params()

            # Use RBAC approach: Join SMART_RBAC_POLICY_ASSIGNMENTS with TTYD_REPORTING
            # No longer use the old REPORT_ROLE_ASSIGNMENTS table
            # Table names are now retrieved from AWS Secrets Manager
            rbac_table = params.get("pbfda_rbac_policy_assignments_table")
            ttyd_table = params.get("reporting_table")

            sql = f"""
                SELECT 
                    r.ASSIGNMENT_ID,
                    t.REPORT_SESSION_ID as REPORT_ID,
                    t.REPORT_TITLE as REPORT_NAME,
                    t.REPORT_TITLE as REPORT_DESCRIPTION,
                    t.SQL_USER_QUERY as EXECUTIVE_SUMMARY,
                    t.SQL as FINAL_SQL_PREVIEW,
                    r.SIMPLIFIED_SQL_APPLIED as SIMPLIFIED_SQL_PREVIEW,
                    t.PRODUCT_CODE,
                    r.ROLE_NAME,
                    NULL as ROLE_ID,
                    NULL as REPORTING_MAPPINGS,
                    NULL as SIMPLIFIED_MAPPINGS,
                    NULL as SIMPLIFIED_TESTING_INFO
                FROM {params["app_db"]}.{params["app_schema"]}.{rbac_table} r
                INNER JOIN {params["app_db"]}.{params["app_schema"]}.{ttyd_table} t 
                    ON r.REPORT_SESSION_ID = t.REPORT_SESSION_ID
                WHERE r.ASSIGNMENT_ID = %s 
                    AND (r.IS_DELETED IS NULL OR r.IS_DELETED = FALSE)
                    AND (t.IS_DELETED IS NULL OR t.IS_DELETED = FALSE)
                    AND r.STATUS = 'ACTIVE'
                    AND r.SIMPLIFIED_SQL_APPLIED IS NOT NULL
                LIMIT 1
            """
            logger.debug(f"Executing RBAC SQL query for assignment_id={assignment_id}")
            logger.debug(f"SQL: {sql.replace(chr(10), ' ').replace(chr(13), ' ')}")
            cursor.execute(sql, (assignment_id,))
            row = cursor.fetchone()
            if not row:
                logger.warning(
                    f"No report found for assignment_id={assignment_id} in RBAC tables"
                )
                return None
            cols = [d[0] for d in cursor.description]
            data = dict(zip(cols, row))

            # Extract SELECTED_VIEWS from SQL using sophisticated parsing
            # Try multiple SQL sources in order of preference for view extraction
            sql_for_views = (
                data.get("FINAL_SQL_PREVIEW")
                or data.get("SIMPLIFIED_SQL_PREVIEW")
                or ""
            )

            if sql_for_views:
                data["SELECTED_VIEWS"] = self.extract_views_from_sql(sql_for_views)
                sql_source = (
                    "FINAL_SQL_PREVIEW"
                    if data.get("FINAL_SQL_PREVIEW")
                    else "SIMPLIFIED_SQL_PREVIEW"
                    if data.get("SIMPLIFIED_SQL_PREVIEW")
                    else "unknown"
                )
                logger.debug(
                    f"Extracted views from {sql_source}: {data['SELECTED_VIEWS']}"
                )
            else:
                data["SELECTED_VIEWS"] = []
                logger.warning("No SQL available for view extraction")

            # Log available SQL options for debugging
            logger.debug(
                f"Available SQL options: FINAL_SQL_PREVIEW={bool(data.get('FINAL_SQL_PREVIEW'))}, "
                f"SIMPLIFIED_SQL_PREVIEW={bool(data.get('SIMPLIFIED_SQL_PREVIEW'))}"
            )

            elapsed_ms = (time.perf_counter() - start_time) * 1000
            logger.info(f"PERF: fetch_report_metadata completed in {elapsed_ms:.2f}ms")

            return data
        finally:
            cursor.close()

    def get_view_metadata(self, product_code: str, view_names: List[str]) -> str:
        """
        Fetch view and column metadata for the specified views from Snowflake metadata table.

        Args:
            product_code: Product code (e.g., 'SIS', 'SGY', 'PM', 'PBLU', 'TALENT')
            view_names: List of view names to get metadata for

        Returns:
            Formatted string with view and column metadata
        """
        start_time = time.perf_counter()
        logger.info(
            f"PERF: Fetching view metadata for {len(view_names)} views in product {product_code}"
        )

        conn = None
        cursor = None
        try:
            # Use consistent connection parameters
            params = self.config_service.get_connection_params()

            # Get configurable metadata table name
            product_metadata_table = params.get("product_metadata_table")

            logger.info(
                f"Using app database: {params['app_db']}, schema: {params['app_schema']}"
            )

            # Connect to app database for metadata access
            conn = self.database_service.connect_to_app_db()

            logger.info(
                f"Connected to Snowflake for metadata lookup - Product: {product_code}, Views: {view_names}"
            )

            # Build the SQL query to fetch metadata
            # Convert view_names to SQL-safe format for IN clause
            if not view_names:
                logger.warning(f"No view names provided for product {product_code}")
                return f"\n*No views specified for product {product_code}*\n"

            # Create placeholders for the IN clause
            view_placeholders = ",".join(["%s"] * len(view_names))

            # Build fully qualified table name using configurable database and schema
            qualified_metadata_table_name = (
                f"{params['app_db']}.{params['app_schema']}.{product_metadata_table}"
            )
            logger.info(
                f"Querying metadata from table: {qualified_metadata_table_name}"
            )

            query = f"""
            SELECT 
                TABLE_NAME,
                COLUMN_NAME,
                DESCRIPTION,
                INSTRUCTION,
                DATATYPE,
                TYPE
            FROM {qualified_metadata_table_name}
            WHERE UPPER(PRODUCT) = UPPER(%s)
            AND UPPER(TABLE_NAME) IN ({view_placeholders})
            AND TYPE = 'Column'
            ORDER BY TABLE_NAME, COLUMN_NAME
            """

            # Execute the query
            cursor = conn.cursor()
            params = [product_code] + view_names
            cursor.execute(query, params)
            results = cursor.fetchall()

            logger.info(
                f"Retrieved {len(results)} metadata records for product {product_code}"
            )

            # Build metadata dictionary from results
            metadata_dict = {}
            for row in results:
                (
                    table_name,
                    column_name,
                    description,
                    instruction,
                    datatype,
                    type_val,
                ) = row

                if table_name not in metadata_dict:
                    metadata_dict[table_name] = []

                metadata_dict[table_name].append(
                    {
                        "column_name": column_name or "",
                        "description": description or "",
                        "instruction": instruction or "",
                        "datatype": datatype or "",
                    }
                )

            query_elapsed_ms = (time.perf_counter() - start_time) * 1000
            logger.info(
                f"PERF: View metadata query completed in {query_elapsed_ms:.2f}ms for {len(results)} columns"
            )

            # Generate metadata string for each view (same format as before)
            metadata_str = ""
            for view_name in view_names:
                metadata_str += f"\n## View: {view_name}\n"

                # Check both exact match and case-insensitive match
                view_key = None
                for key in metadata_dict.keys():
                    if key.upper() == view_name.upper():
                        view_key = key
                        break

                if view_key and view_key in metadata_dict:
                    metadata_str += "**Columns:**\n"
                    # Sort columns by name for consistent output
                    columns = sorted(
                        metadata_dict[view_key], key=lambda x: x["column_name"]
                    )

                    for col in columns:
                        column_name = col["column_name"]
                        description = col["description"]
                        instruction = col["instruction"]
                        datatype = col["datatype"]

                        # Combine description and instruction
                        combined_desc = f"{description} - {instruction}".strip(" -")
                        if combined_desc:
                            if datatype:
                                metadata_str += (
                                    f"- `{column_name}` ({datatype}): {combined_desc}\n"
                                )
                            else:
                                metadata_str += f"- `{column_name}`: {combined_desc}\n"
                        else:
                            if datatype:
                                metadata_str += f"- `{column_name}` ({datatype})\n"
                            else:
                                metadata_str += f"- `{column_name}`\n"
                else:
                    metadata_str += "*No column metadata available for this view*\n"

            return metadata_str

        except Exception as e:
            logger.error(f"Error fetching view metadata from Snowflake: {e}")
            return (
                f"\n*Error retrieving metadata for product {product_code}: {str(e)}*\n"
            )
        finally:
            if cursor is not None:
                try:
                    cursor.close()
                except Exception:
                    pass

    def _generate_response_and_suggestions(
        self,
        *,
        user_question: str,
        sql_query: str,
        query_results_summary: str,
        report: Dict[str, Any],
        chat_history: List[Dict[str, Any]],
        gpt_client: Any,
        model_name: str,
        content_filter_config: Dict[str, Any],
        fallback_msg: Optional[str] = None,
    ) -> Tuple[str, List[str]]:
        """Run natural language response and suggestion generation in parallel."""

        start_time = time.perf_counter()
        with ThreadPoolExecutor(max_workers=2) as executor:
            response_future = executor.submit(
                self.ai_service.generate_natural_language_response,
                user_question,
                sql_query,
                query_results_summary,
                report,
                gpt_client,
                model_name,
                content_filter_config,
                fallback_msg,
            )
            suggestions_future = executor.submit(
                self.ai_service.generate_suggested_questions,
                user_question,
                report,
                chat_history,
                sql_query,
                query_results_summary,
                gpt_client,
                model_name,
                content_filter_config,
            )

            response = response_future.result()
            suggestions = suggestions_future.result()

        elapsed_ms = (time.perf_counter() - start_time) * 1000
        logger.info(
            "PERF: Parallel response/suggestions generation completed in %.2fms",
            elapsed_ms,
        )

        return response, suggestions

    def parse_placeholder_mappings(self, report_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Parse placeholder mapping information from the report data.

        Args:
            report_data: Report metadata dictionary

        Returns:
            Dictionary with placeholder mapping information
        """
        mappings = {
            "column_mappings": {},
            "filter_mappings": {},
            "table_mappings": {},
            "security_groups": [],
        }

        try:
            # Parse consolidated JSON mapping fields
            if report_data.get("REPORTING_MAPPINGS"):
                reporting_mappings = json.loads(report_data["REPORTING_MAPPINGS"])
                mappings["column_mappings"] = reporting_mappings.get(
                    "column_mappings", {}
                )
                mappings["filter_mappings"] = reporting_mappings.get(
                    "filter_mappings", {}
                )
                mappings["table_mappings"] = reporting_mappings.get(
                    "table_mappings", {}
                )
                mappings["security_groups"] = reporting_mappings.get(
                    "security_groups", []
                )

            # Also check SIMPLIFIED_MAPPINGS as a fallback
            elif report_data.get("SIMPLIFIED_MAPPINGS"):
                simplified_mappings = json.loads(report_data["SIMPLIFIED_MAPPINGS"])
                mappings["column_mappings"] = simplified_mappings.get(
                    "column_mappings", {}
                )
                mappings["filter_mappings"] = simplified_mappings.get(
                    "filter_mappings", {}
                )
                mappings["table_mappings"] = simplified_mappings.get(
                    "table_mappings", {}
                )
                mappings["security_groups"] = simplified_mappings.get(
                    "security_groups", []
                )

            logger.debug(
                f"Parsed placeholder mappings: {json.dumps(mappings, default=str)}"
            )

        except json.JSONDecodeError as e:
            logger.warning(f"Failed to parse mapping JSON: {e}")

        return mappings

    # ===== SQL Generation Operations =====

    def build_sql_prompt(
        self,
        user_question: str,
        report: Dict[str, Any],
        filter_values: Dict[str, Any],
        chat_history: List[Dict[str, Any]] = None,
    ) -> str:
        """
        Build SQL generation prompt using the centralized prompt builder.

        Args:
            user_question: User's question
            report: Report metadata
            filter_values: Filter values
            chat_history: Previous conversation context

        Returns:
            Formatted prompt string
        """
        # Update report data with view metadata
        selected_views = report.get("SELECTED_VIEWS", [])
        product_code = report.get("PRODUCT_CODE", "SIS")

        # Get view metadata
        view_metadata = self.get_view_metadata(product_code, selected_views)

        # Create enhanced report data with view metadata
        enhanced_report = report.copy()
        enhanced_report["_view_metadata"] = view_metadata

        # Use AI service to build the prompt
        prompt = self.ai_service.build_sql_generation_prompt(
            user_question=user_question,
            report_data=enhanced_report,
            chat_history=chat_history or [],
        )

        # Replace the placeholder view metadata with actual metadata
        prompt = prompt.replace('view_metadata=""', f'view_metadata="{view_metadata}"')

        return prompt

    # ===== SQL Execution Operations =====

    def replace_simplified_sql_placeholders(
        self,
        simplified_sql: str,
        user_security_data: Dict[str, str],
        filter_values: Dict[str, Any],
        report_data: Dict[str, Any],
    ) -> str:
        """
        Replace direct column name placeholders in curly braces with values from user security data.

        This function filters out array/list values and properly quotes string values for SQL safety.
        Matches the MFE's substitute_placeholders() logic from database_service.py.

        Args:
            simplified_sql: SQL with placeholders like {personid}, {schoolid}, {username}
            user_security_data: Direct mapping of column names to values {"userkey": "12345", "username": "john.doe"}
            filter_values: Filter values from frontend (fallback)
            report_data: Report metadata (ignored for simplicity)

        Returns:
            SQL with placeholders replaced by actual values with proper quoting
        """
        if not simplified_sql:
            logger.warning("No simplified SQL provided for placeholder replacement")
            return simplified_sql

        result_sql = simplified_sql

        # Replace security placeholders from user_security_data
        # Only handle single curly brackets {property} format
        # Filter out array/list values - only process string key-value pairs
        if user_security_data and isinstance(user_security_data, dict):
            for column_name, value in user_security_data.items():
                # Skip if value is a list/array (like rbac_roles)
                if isinstance(value, (list, tuple)):
                    logger.info(
                        f"Skipping key '{column_name}' - value is not a string (type: {type(value).__name__})"
                    )
                    continue

                # Skip if value is None
                if value is None:
                    logger.info(f"Skipping key '{column_name}' - value is None")
                    continue

                placeholder = "{" + str(column_name) + "}"

                # Only replace if placeholder exists in SQL
                if placeholder in result_sql:
                    # Convert value to string, wrapping in single quotes if it's a string value
                    # This ensures SQL syntax is correct: {username} -> 'john.doe' not john.doe
                    if isinstance(value, str):
                        # Escape single quotes in the string value to prevent SQL injection
                        escaped_value = value.replace("'", "''")
                        replacement_value = f"'{escaped_value}'"
                        logger.info(
                            f"Replaced {placeholder} with {replacement_value} (string value, quoted)"
                        )
                    else:
                        # For numbers, booleans, etc., use string representation without quotes
                        replacement_value = str(value)
                        logger.info(
                            f"Replaced {placeholder} with {replacement_value} (numeric value, unquoted)"
                        )

                    result_sql = result_sql.replace(placeholder, replacement_value)

        # Fallback to filter_values if needed (same filtering logic)
        if filter_values and isinstance(filter_values, dict):
            for column_name, value in filter_values.items():
                # Skip if value is a list/array
                if isinstance(value, (list, tuple)):
                    logger.info(
                        f"Skipping filter key '{column_name}' - value is not a string (type: {type(value).__name__})"
                    )
                    continue

                # Skip if value is None
                if value is None:
                    logger.info(f"Skipping filter key '{column_name}' - value is None")
                    continue

                placeholder = "{" + str(column_name) + "}"

                # Only replace if placeholder exists in SQL
                if placeholder in result_sql:
                    # Apply same quoting logic as user_security_data
                    if isinstance(value, str):
                        escaped_value = value.replace("'", "''")
                        replacement_value = f"'{escaped_value}'"
                        logger.info(
                            f"Replaced {placeholder} with {replacement_value} from filter_values (string value, quoted)"
                        )
                    else:
                        replacement_value = str(value)
                        logger.info(
                            f"Replaced {placeholder} with {replacement_value} from filter_values (numeric value, unquoted)"
                        )

                    result_sql = result_sql.replace(placeholder, replacement_value)

        return result_sql

    def format_values_for_sql(self, values) -> str:
        """
        Format filter values for SQL IN clauses.
        Handles both single values and comma-separated lists.

        Args:
            values: String or list of values

        Returns:
            Formatted string for SQL IN clause like "(1001,1002,1003)"
        """
        if isinstance(values, str):
            if "," in values:
                # Multiple values: "1001,1002,1003" -> "(1001,1002,1003)"
                value_list = [v.strip().strip("'\"`)") for v in values.split(",")]
                if all(v.isdigit() for v in value_list):
                    return f"({','.join(value_list)})"
                else:
                    formatted_values = [f"'{v}'" for v in value_list]
                    return f"({','.join(formatted_values)})"
            else:
                # Single value: "1001" -> "(1001)" or "'text'" -> "('text')"
                clean_value = values.strip().strip("'\"`)")
                if clean_value.isdigit():
                    return f"({clean_value})"
                else:
                    return f"('{clean_value}')"
        elif isinstance(values, list):
            # List of values
            if all(str(v).isdigit() for v in values):
                return f"({','.join(map(str, values))})"
            else:
                formatted_values = [f"'{v}'" for v in values]
                return f"({','.join(formatted_values)})"
        else:
            # Single value
            if str(values).isdigit():
                return f"({values})"
            else:
                return f"('{values}')"

    # ===== SQL Parsing Operations =====

    def extract_views_from_sql(self, sql: str) -> List[str]:
        """
        Sophisticated extraction of table/view names from SQL.
        Handles fully qualified names, CTEs, subqueries, etc.

        Args:
            sql: SQL query string

        Returns:
            List of unique table/view names
        """
        if not sql or not sql.strip():
            return []

        # Clean up the SQL
        sql_clean = sql.upper()

        # Remove comments
        sql_clean = re.sub(r"--.*?\n", " ", sql_clean)
        sql_clean = re.sub(r"/\*.*?\*/", " ", sql_clean, flags=re.DOTALL)

        # Remove string literals to avoid false matches
        sql_clean = re.sub(r"'[^']*'", "''", sql_clean)
        sql_clean = re.sub(r'"[^"]*"', '""', sql_clean)

        table_names = set()

        # Pattern to match table references after FROM, JOIN, INTO, UPDATE
        # Handles:
        # - FROM table_name
        # - FROM schema.table_name
        # - FROM database.schema.table_name
        # - JOIN table_name
        # - LEFT JOIN schema.table_name alias
        # - WITH cte_name AS (...) - CTE references

        # Main table reference patterns
        patterns = [
            # FROM/JOIN patterns
            r"(?:FROM|JOIN|INTO|UPDATE)\s+([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)*)",
            # CTE pattern - WITH cte_name AS
            r"WITH\s+([a-zA-Z_][a-zA-Z0-9_]*)\s+AS",
            # Additional CTE references
            r",\s*([a-zA-Z_][a-zA-Z0-9_]*)\s+AS\s*\(",
        ]

        for pattern in patterns:
            matches = re.findall(pattern, sql_clean)
            for match in matches:
                # Handle fully qualified names (database.schema.table)
                table_parts = match.strip().split(".")
                # Take the last part as the table name, or full qualified name
                if len(table_parts) >= 2:
                    # Keep fully qualified name for better identification
                    table_names.add(match.strip())
                else:
                    table_names.add(table_parts[-1])

        # Additional pattern for tables in subqueries
        # Look for patterns like (SELECT ... FROM table_name)
        subquery_pattern = r"\(\s*SELECT[^)]*FROM\s+([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)*)[^)]*\)"
        subquery_matches = re.findall(subquery_pattern, sql_clean)
        for match in subquery_matches:
            table_parts = match.strip().split(".")
            if len(table_parts) >= 2:
                table_names.add(match.strip())
            else:
                table_names.add(table_parts[-1])

        # Filter out common SQL keywords that might be captured
        sql_keywords = {
            "SELECT",
            "FROM",
            "WHERE",
            "GROUP",
            "ORDER",
            "HAVING",
            "LIMIT",
            "UNION",
            "INTERSECT",
            "EXCEPT",
            "AS",
            "ON",
            "USING",
            "NATURAL",
            "LEFT",
            "RIGHT",
            "FULL",
            "INNER",
            "OUTER",
            "CROSS",
            "JOIN",
            "AND",
            "OR",
            "NOT",
            "IN",
            "EXISTS",
            "BETWEEN",
            "LIKE",
            "IS",
            "NULL",
            "TRUE",
            "FALSE",
            "CASE",
            "WHEN",
            "THEN",
            "ELSE",
            "END",
            "WITH",
            "RECURSIVE",
            "CTE",
            "DISTINCT",
            "ALL",
            "ANY",
            "SOME",
        }

        # Remove SQL keywords and empty strings
        filtered_tables = []
        for table in table_names:
            if table and table.upper() not in sql_keywords:
                # Remove common aliases and clean up
                clean_table = table.strip()
                if clean_table and not clean_table.isdigit():
                    filtered_tables.append(clean_table)

        # Remove duplicates and sort
        unique_tables = sorted(list(set(filtered_tables)))

        if unique_tables:
            logger.debug(
                f"Successfully extracted {len(unique_tables)} tables/views: {unique_tables}"
            )
        else:
            logger.debug("No tables/views extracted from SQL")
        return unique_tables

    def extract_columns_from_simplified_sql(self, simplified_sql: str) -> str:
        """
        Extract available columns from the Simplified SQL Preview.

        Args:
            simplified_sql: The simplified SQL query

        Returns:
            Formatted string listing available columns
        """
        return self.ai_service._extract_columns_from_simplified_sql(simplified_sql)

    def get_sql_for_purpose(self, data: Dict[str, Any], purpose: str) -> str:
        """
        Get the appropriate SQL based on the intended purpose.

        Args:
            data: Report metadata dictionary
            purpose: 'prompt' for AI prompts, 'execution' for running queries

        Returns:
            SQL string appropriate for the purpose
        """
        if purpose == "prompt":
            # For AI prompts, use simplified preview first (cleaner for AI understanding)
            return (
                data.get("SIMPLIFIED_SQL_PREVIEW")
                or data.get("FINAL_SQL_PREVIEW")
                or ""
            )
        elif purpose == "execution":
            # For execution, use final preview first (ready for value replacement)
            return (
                data.get("FINAL_SQL_PREVIEW")
                or data.get("SIMPLIFIED_SQL_PREVIEW")
                or ""
            )
        else:
            # Default fallback
            return (
                data.get("FINAL_SQL_PREVIEW")
                or data.get("SIMPLIFIED_SQL_PREVIEW")
                or ""
            )

    # ===== Main Orchestration Method =====

    def _send_streaming_update(self, payload_id: str, sort_key: str, message: str):
        """
        Send a streaming status update to DynamoDB.

        Args:
            payload_id: The request ID
            sort_key: The sort key
            message: User-friendly status message
        """
        if not payload_id or not sort_key:
            logger.warning(
                "Cannot send streaming update: missing payload_id or sort_key"
            )
            return

        try:
            self.database_service.update_data(
                payload_id,
                sort_key,
                [{"role": "assistant", "content": {"message": message}}],
                "token_updated",
            )
            logger.info(f"Streaming update sent: {message}")
        except Exception as e:
            logger.warning(f"Failed to send streaming update: {e}")
            # Don't fail the request if streaming update fails

    def answer(
        self,
        assignment_id: str,
        filter_values: Dict[str, Any],
        user_question: str,
        chat_history: List[Dict[str, Any]],
        gpt_client: Any,
        model_name: str,
        content_filter_config: Dict[str, Any],
        user_security_data: Dict[str, Dict[str, str]] = None,
        payload_id: str = None,
        sort_key: str = None,
    ) -> Dict[str, Any]:
        """
        Main method to answer user questions about reports.

        Args:
            assignment_id: Assignment ID for the report
            filter_values: Filter values to apply
            user_question: User's question
            chat_history: Previous conversation history
            gpt_client: OpenAI client
            model_name: Model name to use
            content_filter_config: Content filter configuration
            user_security_data: User security data for filtering
            payload_id: The request ID for streaming updates
            sort_key: The sort key for streaming updates

        Returns:
            Dictionary with status, message, suggested questions, and response time
        """
        start = time.time()
        start_perf = time.perf_counter()
        logger.info(
            f"PERF: ReportService.answer started for assignment_id={assignment_id}"
        )
        logger.info(
            f"ReportService.answer called with assignment_id={assignment_id}, filter_values={filter_values}, user_question={user_question}"
        )
        logger.info(f"Chat history: {chat_history}")
        logger.info(f"Content filter config: {content_filter_config}")

        # Validate required parameters
        if not assignment_id or not assignment_id.strip():
            logger.error("assignment_id is required but not provided")
            return {
                "status": "error",
                "message": "Assignment ID is required for report access",
            }

        try:
            # Fetch report metadata using configurable database/schema
            params = self.config_service.get_connection_params()
            logger.info(
                f"Fetching report metadata from {params['app_db']}.{params['app_schema']}"
            )
            report = self.fetch_report_metadata(assignment_id)
            logger.info(f"Report metadata result: {report}")

            # Stream update 2: Report structure identified
            self._send_streaming_update(
                payload_id, sort_key, "Getting familiar with your report..."
            )

            if not report:
                logger.error(
                    f"Report with assignment_id {assignment_id} not found in reports metadata"
                )
                return {
                    "status": "error",
                    "message": f"Report with assignment_id {assignment_id} not found or inactive",
                }

            prompt_json = self.build_sql_prompt(
                user_question, report, filter_values, chat_history
            )
            logger.info(f"Built SQL prompt: {json.dumps(prompt_json, default=str)}")

            # Ask model to produce JSON with sql_query
            messages = [
                {
                    "role": "system",
                    "content": (
                        "Respond ONLY with a valid JSON object containing keys 'reasoning' and 'sql_query'."
                    ),
                },
                {"role": "user", "content": prompt_json},
            ]
            logger.info(f"Sending messages to LLM: {messages}")

            # Use non-streaming helper present in env to ensure JSON response
            logger.info(
                f"PERF: Calling LLM for SQL generation with model: {model_name}"
            )
            llm_start = time.perf_counter()
            response_content, _ = self.ai_service.get_openai_non_streaming(
                gpt_client=gpt_client,
                engine=model_name,
                messages=messages,
                user_question=user_question,
                content_filter_config=content_filter_config,
                is_json_response=True,
                temperature=0.1,
            )
            llm_elapsed_ms = (time.perf_counter() - llm_start) * 1000
            logger.info(f"PERF: LLM SQL generation took {llm_elapsed_ms:.2f}ms")
            logger.info(f"LLM response: {response_content}")

            # Parse response_content into sql_query
            try:
                payload = (
                    json.loads(response_content)
                    if isinstance(response_content, str)
                    else response_content
                )
                logger.info(f"Parsed LLM payload: {payload}")
            except (json.JSONDecodeError, TypeError) as parse_err:
                logger.error(f"Failed to parse LLM response as JSON: {parse_err}")
                # response_content might already be a dict-like string stored as content
                payload = response_content
                logger.info(f"Using raw response as payload: {payload}")

            sql_query = ""
            if isinstance(payload, dict):
                sql_query = payload.get("sql_query", "").strip()
            logger.info(
                f"Extracted SQL query: {sql_query.replace(chr(10), ' ').replace(chr(13), ' ')}"
            )

            # Stream update 3: SQL query generated
            if sql_query:  # Only send if we have a SQL query
                self._send_streaming_update(
                    payload_id, sort_key, "Fetching relevant data..."
                )

            # Handle case where no SQL query is needed (e.g., introductions, off-topic questions)
            if not sql_query:
                logger.info(
                    "No SQL query generated - handling as introduction or off-topic message"
                )

                # Generate natural language response without SQL execution
                fallback_msg = "Hello! I'm PowerBuddy, your AI assistant for this report. How can I help you today?"
                msg, suggested_questions = self._generate_response_and_suggestions(
                    user_question=user_question,
                    sql_query="",
                    query_results_summary="No data query was needed for this question.",
                    report=report,
                    chat_history=chat_history,
                    gpt_client=gpt_client,
                    model_name=model_name,
                    content_filter_config=content_filter_config,
                    fallback_msg=fallback_msg,
                )

                return {
                    "status": "success",
                    "message": msg,
                    "suggested_questions": suggested_questions,
                    "response_time": time.time() - start,
                }

            # Format SQL (with fallback if sqlparse fails)
            try:
                sql_query = sqlparse.format(
                    sql_query, reindent=True, keyword_case="upper"
                )
            except Exception:
                # If sqlparse fails, use the query as-is
                pass

            # Get the Simplified SQL Preview and fill its placeholders
            simplified_sql_template = report.get("SIMPLIFIED_SQL_PREVIEW")

            if not simplified_sql_template:
                logger.error("No Simplified SQL Preview available")
                return {
                    "status": "error",
                    "message": "No Simplified SQL Preview found in report configuration",
                    "response_time": time.time() - start,
                }

            logger.info("Processing Simplified SQL Preview template")

            # Replace placeholders in the simplified SQL using security groups and user data
            filled_simplified_sql = self.replace_simplified_sql_placeholders(
                simplified_sql_template, user_security_data or {}, filter_values, report
            )
            logger.info("Applied placeholder replacements to Simplified SQL Preview")

            # Replace SIMPLIFIED_SQL_PLACEHOLDER in the AI-generated query with the filled simplified SQL
            # Remove trailing semicolons and whitespace from simplified SQL to avoid syntax errors in subqueries
            cleaned_simplified_sql = filled_simplified_sql.rstrip().rstrip(";").rstrip()

            # Handle both single and double bracket patterns
            if "{{SIMPLIFIED_SQL_PLACEHOLDER}}" in sql_query:
                executable_sql = sql_query.replace(
                    "{{SIMPLIFIED_SQL_PLACEHOLDER}}", cleaned_simplified_sql
                )
                logger.info(
                    "Replaced {{SIMPLIFIED_SQL_PLACEHOLDER}} in AI-generated query"
                )
            elif "{SIMPLIFIED_SQL_PLACEHOLDER}" in sql_query:
                executable_sql = sql_query.replace(
                    "{SIMPLIFIED_SQL_PLACEHOLDER}", cleaned_simplified_sql
                )
                logger.info(
                    "Replaced {SIMPLIFIED_SQL_PLACEHOLDER} in AI-generated query"
                )
            else:
                logger.warning(
                    "AI-generated query does not contain SIMPLIFIED_SQL_PLACEHOLDER - using filled simplified SQL directly"
                )
                executable_sql = cleaned_simplified_sql

            # Get product code from report for database routing
            product_code = report.get("PRODUCT_CODE", "SIS")
            logger.info(f"Using product code: {product_code}")

            logger.info(
                f"Executing SQL query: {executable_sql.replace(chr(10), ' ').replace(chr(13), ' ')}"
            )
            df, err = self.database_service.execute_sql(executable_sql, product_code)
            logger.info(
                f"SQL execution result - rows: {len(df) if df is not None else 0}, error: {err}"
            )

            if err:
                logger.error(f"SQL execution failed: {err}")
                # Log SQL query for debugging (not shown to user)
                logger.info(
                    f"[DEBUG] Failed SQL Query: {executable_sql.replace(chr(10), ' ').replace(chr(13), ' ')}"
                )

                return {
                    "status": "error",
                    "message": f"Query execution failed: {err}",
                    "response_time": time.time() - start,
                }

            # Generate natural language response using LLM
            if df is not None and not df.empty:
                preview_rows = df.head(5).to_dict("records")
                data_summary = f"Query returned {len(df)} rows. Here are the first {min(5, len(df))} results:\n"
                for idx, row in enumerate(preview_rows):
                    row_str = ", ".join([f"{col}: {val}" for col, val in row.items()])
                    data_summary += f"- {row_str}\n"

                # Add basic statistics if numeric columns exist
                numeric_cols = df.select_dtypes(include=["number"]).columns
                if len(numeric_cols) > 0:
                    data_summary += "\nKey statistics:\n"
                    for col in numeric_cols[:3]:  # Limit to first 3 numeric columns
                        col_data = df[col]
                        data_summary += f"- {col}: Min={col_data.min()}, Max={col_data.max()}, Avg={col_data.mean():.2f}\n"
            else:
                preview_rows = []
                data_summary = "The query returned no results."

            # Stream update 4: Preparing final response
            self._send_streaming_update(
                payload_id, sort_key, "Putting it all together for you..."
            )

            # Generate natural language response and suggested questions in parallel
            msg, suggested_questions = self._generate_response_and_suggestions(
                user_question=user_question,
                sql_query=executable_sql,
                query_results_summary=data_summary,
                report=report,
                chat_history=chat_history,
                gpt_client=gpt_client,
                model_name=model_name,
                content_filter_config=content_filter_config,
                fallback_msg=data_summary,
            )

            # Log SQL query and sample data for debugging (not shown to user)
            logger.info(
                f"[DEBUG] Executed SQL Query: {executable_sql.replace(chr(10), ' ').replace(chr(13), ' ')}"
            )
            logger.info(f"[DEBUG] Sample Data: {preview_rows}")
            logger.info(f"[DEBUG] Data Rows: {len(df) if df is not None else 0}")

            total_elapsed_ms = (time.perf_counter() - start_perf) * 1000
            logger.info(
                f"PERF: ReportService.answer completed successfully in {total_elapsed_ms:.2f}ms"
            )

            return {
                "status": "success",
                "message": msg,
                "suggested_questions": suggested_questions,
                "response_time": time.time() - start,
            }
        except Exception as e:
            total_elapsed_ms = (time.perf_counter() - start_perf) * 1000
            logger.error(
                f"ReportService.answer failed with exception: {str(e)}", exc_info=True
            )
            logger.info(
                f"PERF: ReportService.answer failed after {total_elapsed_ms:.2f}ms"
            )
            return {
                "status": "error",
                "message": str(e),
                "response_time": time.time() - start,
            }
