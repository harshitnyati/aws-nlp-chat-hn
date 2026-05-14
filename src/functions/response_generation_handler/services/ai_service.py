"""
AI Service - Handles all AI-related operations including OpenAI, content filtering, and prompts.

This service consolidates AI functionality from both report_ai_adapter.py and index.py.
"""

import json
import re
import sqlparse
from typing import Dict, Any, List, Tuple
from aws_lambda_powertools import Logger
from pbagent.openaiFunctions import create_gpt4_client, get_openai_non_streaming
from pbagent.contentFilter import ContentFilterException
from pbda_prompts import (
    SQL_GENERATION_SIMPLIFIED_PROMPT,
    NATURAL_LANGUAGE_PROMPT,
    SUGGESTIONS_PROMPT,
)

logger = Logger()


class AIService:
    """Centralized AI operations service for OpenAI, content filtering, and prompts."""

    def __init__(self, config_service):
        """
        Initialize the AIService.

        Args:
            config_service: Instance of ConfigService for getting configurations
        """
        self.config_service = config_service

    # ===== OpenAI Operations =====

    def create_gpt4_client(self, config: Dict = None) -> Any:
        """
        Create GPT-4 client with configuration.

        Args:
            config: Optional configuration dict. If None, will fetch from config service

        Returns:
            GPT-4 client instance
        """
        if config is None:
            openai_config = self.config_service.get_openai_config()
            openai_secret_dict = openai_config["raw_config"].copy()
            openai_secret_dict["apim_key"] = openai_config["apim_key"]
            config = openai_secret_dict

        return create_gpt4_client(config)

    def get_openai_non_streaming(
        self,
        gpt_client: Any,
        engine: str,
        messages: List,
        user_question: str,
        content_filter_config: Dict,
        is_json_response: bool = False,
        temperature: float = 0.1,
    ) -> Tuple[Any, Any]:
        """
        Get non-streaming response from OpenAI.

        Args:
            gpt_client: GPT client instance
            engine: Model engine name
            messages: List of messages
            user_question: User's question
            content_filter_config: Content filter configuration
            is_json_response: Whether to expect JSON response
            temperature: Temperature for generation

        Returns:
            Tuple of (response content, additional data)
        """
        return get_openai_non_streaming(
            gpt_client=gpt_client,
            engine=engine,
            messages=messages,
            user_question=user_question,
            content_filter_config=content_filter_config,
            is_json_response=is_json_response,
            temperature=temperature,
        )

    def generate_natural_language_response(
        self,
        user_question: str,
        sql_query: str,
        query_results_summary: str,
        report_context: Dict[str, Any],
        gpt_client: Any,
        model_name: str,
        content_filter_config: Dict[str, Any],
        fallback_msg: str = None,
    ) -> str:
        """
        Generate natural language response using LLM.

        Args:
            user_question: Original user question
            sql_query: SQL query (can be empty for introductions)
            query_results_summary: Summary of query results
            report_context: Report metadata
            gpt_client: OpenAI client
            model_name: Model name to use
            content_filter_config: Content filter configuration
            fallback_msg: Fallback message if generation fails

        Returns:
            Generated natural language response
        """
        try:
            nl_prompt = self.build_natural_language_prompt(
                user_question=user_question,
                sql_query=sql_query,
                query_results_summary=query_results_summary,
                report_context=report_context,
            )

            nl_messages = [{"role": "system", "content": nl_prompt}]
            nlresponse, _ = self.get_openai_non_streaming(
                gpt_client=gpt_client,
                engine=model_name,
                messages=nl_messages,
                user_question=user_question,
                content_filter_config=content_filter_config,
                is_json_response=True,
                temperature=0.2,
            )

            return self._parse_llm_jsonresponse(nlresponse, fallback_msg)

        except Exception as e:
            logger.warning(f"Failed to generate natural language response: {e}")
            return fallback_msg or ""

    def generate_suggested_questions(
        self,
        user_question: str,
        report_data: Dict[str, Any],
        chat_history: List[Dict[str, Any]],
        sql_query: str,
        query_results_summary: str,
        gpt_client: Any,
        model_name: str,
        content_filter_config: Dict[str, Any],
    ) -> List[str]:
        """
        Generate suggested follow-up questions using LLM.

        Args:
            user_question: Original user question
            report_data: Report metadata
            chat_history: Previous conversation
            sql_query: SQL query (can be empty for introductions)
            query_results_summary: Summary of query results
            gpt_client: OpenAI client
            model_name: Model name to use
            content_filter_config: Content filter configuration

        Returns:
            List of suggested questions (limited to 3)
        """
        try:
            suggestions_prompt = self.build_suggestions_prompt(
                user_question=user_question,
                report_data=report_data,
                chat_history=chat_history,
                sql_query=sql_query,
                query_results_summary=query_results_summary,
            )

            suggestions_messages = [{"role": "system", "content": suggestions_prompt}]
            suggestionsresponse, _ = self.get_openai_non_streaming(
                gpt_client=gpt_client,
                engine=model_name,
                messages=suggestions_messages,
                user_question=user_question,
                content_filter_config=content_filter_config,
                is_json_response=True,
                temperature=0.2,
            )

            # Parse suggestions response
            try:
                if isinstance(suggestionsresponse, str):
                    suggestions_parsed = json.loads(suggestionsresponse)
                else:
                    suggestions_parsed = suggestionsresponse
                return suggestions_parsed.get("questions", [])[:3]  # Limit to 3
            except (json.JSONDecodeError, TypeError):
                return []

        except Exception as e:
            logger.warning(f"Failed to generate suggested questions: {e}")
            return []

    # ===== Content Filter Operations =====

    def field_value_check(self, assistant_message: Dict) -> Dict:
        """
        Check field values for content filtering.

        Args:
            assistant_message: Assistant message dictionary

        Returns:
            Validated assistant message

        Raises:
            ContentFilterException: If inappropriate content detected
            ValueError: If message field is empty
        """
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
                and assistant_message.get("inappropriate", "") == ""
            ):
                raise ValueError("message field value is empty, retry.")
            else:
                logger.info("message field value is populated")

        return assistant_message

    def validate_content(self, message: str) -> bool:
        """
        Validate content for appropriateness.

        Args:
            message: Message to validate

        Returns:
            True if content is valid, False otherwise
        """
        # This is a placeholder for more sophisticated content validation
        return True

    # ===== Prompt Operations =====

    def format_chat_history(
        self, chat_history: List[Dict[str, Any]], max_messages: int = 6
    ) -> str:
        """
        Format chat history for inclusion in prompts.

        Args:
            chat_history: List of chat messages
            max_messages: Maximum number of recent messages to include

        Returns:
            Formatted chat history string
        """
        chat_context = ""
        if chat_history:
            chat_context = "## Previous Conversation Context:\n"
            for msg in chat_history[-max_messages:]:  # Last N messages for context
                # Handle both dict and object formats
                if hasattr(msg, "role") and hasattr(msg, "content"):
                    # Object format
                    role = msg.role
                    content = msg.content
                else:
                    # Dictionary format (fallback)
                    role = msg.get("role", "user")
                    content = msg.get("content", "")
                chat_context += f"**{role.title()}**: {content}\n"
            chat_context += "\n"

        return chat_context

    def format_sample_data(
        self, data_sample: List[Dict[str, Any]], max_rows: int = 5
    ) -> str:
        """
        Format sample data for inclusion in prompts.

        Args:
            data_sample: List of data rows
            max_rows: Maximum number of rows to include

        Returns:
            Formatted sample data string
        """
        sample_data_str = ""
        if data_sample:
            sample_data_str = "## Sample Data from This Report:\n"
            for i, row in enumerate(data_sample[:max_rows]):
                sample_data_str += f"Row {i + 1}: {row}\n"
            sample_data_str += "\n"

        return sample_data_str

    def build_security_requirements_text(
        self, simplified_sql: str, report_data: Dict[str, Any]
    ) -> str:
        """
        Build text explaining security filter requirements for the AI prompt.

        Args:
            simplified_sql: SQL with placeholders like {{s1}} and {{v1}}
            report_data: Report metadata

        Returns:
            Text explaining required security filters
        """
        if not simplified_sql:
            # Even if not present, make the rule explicit to avoid {{}} in outputs
            return (
                "🔒 CRITICAL SECURITY REQUIREMENTS:\n"
                "Security filters are automatically applied by the system.\n"
                "- Do NOT include any security filter conditions in your SQL.\n"
                "- Do NOT use any template placeholders like '{{...}}' or '[..._values]'.\n"
                "- Your SQL must contain only business logic and may include LIMIT.\n"
            )

        # Extract filter patterns from simplified SQL
        filter_patterns = re.findall(
            r"WHERE\s+\w+\.\{\{(\w+)\}\}\s+IN\s+\{\{(\w+)\}\}",
            simplified_sql,
            re.IGNORECASE,
        )

        if not filter_patterns:
            return "No security filters detected in simplified SQL."

        # Map placeholders to concrete column names, if available
        from .report_service import ReportService

        report_service = ReportService(self.config_service, None, self)
        mappings = report_service.parse_placeholder_mappings(report_data or {})
        column_mappings = mappings.get("column_mappings", {}) or {}
        filter_mappings = mappings.get("filter_mappings", {}) or {}

        resolved_columns = []
        for col_ph, val_ph in filter_patterns:
            col_name = column_mappings.get(col_ph)
            val_name = filter_mappings.get(val_ph)
            if col_name:
                resolved_columns.append(col_name)
            elif val_name:
                resolved_columns.append(val_name)

        resolved_columns = sorted(list(set(resolved_columns)))

        requirements = []
        requirements.append("🔒 CRITICAL SECURITY REQUIREMENTS:")
        requirements.append(
            "Security filters are automatically injected by the system."
        )
        requirements.append(
            "- Do NOT include any security filter conditions in your SQL."
        )
        requirements.append(
            "- Do NOT use any template placeholders like '{{...}}' or '[..._values]'."
        )
        requirements.append(
            "- Your SQL must only include business logic (SELECT/JOIN/GROUP BY/ORDER BY/LIMIT)."
        )
        if resolved_columns:
            requirements.append(
                "- Security will be enforced on these column(s): "
                + ", ".join(resolved_columns)
            )
        requirements.append("")
        requirements.append(
            "Example of acceptable SQL shape (no security placeholders):"
        )
        requirements.append(
            "SELECT ... FROM ... WHERE <your business filters> ORDER BY ... LIMIT 10;"
        )
        return "\n".join(requirements)

    def build_sql_generation_prompt(
        self,
        user_question: str,
        report_data: Dict[str, Any],
        chat_history: List[Dict[str, Any]] = None,
        data_sample: List[Dict[str, Any]] = None,
    ) -> str:
        """
        Build a comprehensive prompt for SQL generation using Simplified SQL Preview + RBAC approach.

        Args:
            user_question: Current user question
            report_data: Report metadata including simplified SQL, etc.
            chat_history: Previous chat messages
            data_sample: Sample data rows from the report

        Returns:
            Formatted prompt string
        """
        # Format components
        chat_context = self.format_chat_history(chat_history or [])
        sample_data_str = self.format_sample_data(data_sample or [])

        # Get Simplified SQL Preview
        simplified_sql_preview = report_data.get("SIMPLIFIED_SQL_PREVIEW", "")
        if not simplified_sql_preview:
            logger.error("No Simplified SQL Preview available for prompt generation")
            return "Error: No Simplified SQL Preview available"

        # Extract available columns from the simplified SQL
        available_columns = self._extract_columns_from_simplified_sql(
            simplified_sql_preview
        )

        # Prepare views warning (not used in simplified approach but kept for compatibility)
        views_warning = ""

        # Get detailed view metadata for the columns
        selected_views = report_data.get("SELECTED_VIEWS", [])
        product_code = report_data.get("PRODUCT_CODE", "SIS")
        logger.info(f"product_code: {product_code}")
        logger.info(f"selected_views: {selected_views}")

        # We need database service instance for view metadata
        # This will be injected properly in the refactored structure
        view_metadata = ""  # Placeholder - will be handled by ReportService

        logger.debug("[AI_SERVICE] Using Simplified SQL Preview for prompt")
        logger.debug(f"[AI_SERVICE] Available columns: {available_columns}")

        # Use the new simplified prompt template
        enhanced_prompt = SQL_GENERATION_SIMPLIFIED_PROMPT.format(
            report_name=report_data.get("REPORT_NAME", "Unknown Report"),
            report_description=report_data.get(
                "REPORT_DESCRIPTION", "No description available"
            ),
            executive_summary=report_data.get(
                "EXECUTIVE_SUMMARY", "No summary available"
            ),
            views_warning=views_warning,
            simplified_sql=simplified_sql_preview,
            available_columns=available_columns,
            view_metadata=view_metadata,
            sample_data_str=sample_data_str,
            chat_context=chat_context,
            user_question=user_question,
        )

        return enhanced_prompt

    def build_natural_language_prompt(
        self,
        user_question: str,
        sql_query: str,
        query_results_summary: str,
        report_context: Dict[str, Any],
    ) -> str:
        """
        Build prompt for generating natural language responses based on SQL results.

        Args:
            user_question: Original user question
            sql_query: The SQL query that was executed
            query_results_summary: Summary of query results
            report_context: Report metadata for context

        Returns:
            Formatted prompt string
        """
        return NATURAL_LANGUAGE_PROMPT.format(
            report_name=report_context.get("REPORT_NAME", "Unknown Report"),
            report_description=report_context.get(
                "REPORT_DESCRIPTION", "No description"
            ),
            user_question=user_question,
            sql_query=sql_query,
            query_results_summary=query_results_summary,
        )

    def build_suggestions_prompt(
        self,
        user_question: str,
        report_data: Dict[str, Any],
        chat_history: List[Dict[str, str]],
        sql_query: str,
        query_results_summary: str,
    ) -> str:
        """
        Build prompt for generating follow-up question suggestions.

        Args:
            user_question: Original user question
            report_data: Report metadata
            chat_history: Previous conversation
            sql_query: Executed SQL query
            query_results_summary: Summary of query results

        Returns:
            Formatted prompt string
        """
        selected_views: List[str] = report_data.get("SELECTED_VIEWS", []) or []
        product_code: str = report_data.get("PRODUCT_CODE", "SIS")
        views_str = (
            ", ".join(selected_views) if selected_views else "No views specified"
        )

        logger.info(f"product_code: {product_code}")

        # Get detailed metadata for suggestions context
        # This will be handled by ReportService in the refactored structure
        view_metadata_details: str = ""  # Placeholder

        # Include brief chat context for continuity
        chat_context = ""
        if chat_history:
            chat_context = "## Previous Conversation Context (last 4):\n"
            for msg in chat_history[-4:]:
                role = (
                    msg.get("role", "user")
                    if isinstance(msg, dict)
                    else getattr(msg, "role", "user")
                )
                content = (
                    msg.get("content", "")
                    if isinstance(msg, dict)
                    else getattr(msg, "content", "")
                )
                chat_context += f"- {role}: {content}\n"

        return SUGGESTIONS_PROMPT.format(
            views_str=views_str,
            report_name=report_data.get("REPORT_NAME", "Unknown Report"),
            report_description=report_data.get(
                "REPORT_DESCRIPTION", "No description available"
            ),
            sql_query=sql_query,
            query_results_summary=query_results_summary,
            view_metadata_details=view_metadata_details,
            chat_context=chat_context,
            user_question=user_question,
        )

    # ===== Helper Methods =====

    def _parse_llm_jsonresponse(
        self, response_content: Any, fallback_msg: str = None
    ) -> str:
        """
        Parse LLM JSON response and extract the message.

        Args:
            response_content: Raw response from LLM
            fallback_msg: Fallback message if parsing fails

        Returns:
            Extracted message or fallback
        """
        try:
            if isinstance(response_content, str):
                parsed = json.loads(response_content)
            else:
                parsed = response_content
            return parsed.get("response", fallback_msg or "")
        except (json.JSONDecodeError, TypeError):
            return fallback_msg or ""

    def _extract_columns_from_simplified_sql(self, simplified_sql: str) -> str:
        """
        Extract available columns from the Simplified SQL Preview.

        Args:
            simplified_sql: The simplified SQL query

        Returns:
            Formatted string listing available columns
        """
        if not simplified_sql:
            return "No columns available"

        try:
            # Parse the SQL to extract column names from the SELECT clause
            parsed = sqlparse.parse(simplified_sql)[0]
            columns = []

            # Look for SELECT statements in the parsed SQL
            for token in parsed.flatten():
                if token.ttype is sqlparse.tokens.Name:
                    # Extract column names (this is a simplified approach)
                    # In a real implementation, you might want more sophisticated parsing
                    token_str = str(token).strip()
                    if token_str and token_str.upper() not in [
                        "SELECT",
                        "FROM",
                        "WHERE",
                        "JOIN",
                        "AS",
                        "ON",
                        "AND",
                        "OR",
                    ]:
                        if "." in token_str:
                            # Extract column name after alias (e.g., c.course_number -> course_number)
                            columns.append(token_str.split(".")[-1])
                        else:
                            columns.append(token_str)

            # Remove duplicates and format
            unique_columns = list(dict.fromkeys(columns))
            if unique_columns:
                return "Available columns: " + ", ".join(unique_columns)
            else:
                return "Column parsing failed - please refer to the Simplified SQL Preview SELECT clause"

        except Exception as e:
            logger.warning(f"Failed to parse simplified SQL for columns: {e}")
            return (
                "Column extraction failed - please refer to the Simplified SQL Preview"
            )
