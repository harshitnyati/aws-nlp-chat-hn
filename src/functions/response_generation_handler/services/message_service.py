"""
Message Service - Handles message processing and extraction.

This service consolidates message-related functionality from index.py.
"""

import json
from typing import Dict, List
from aws_lambda_powertools import Logger

logger = Logger()


class MessageService:
    """Centralized message processing service."""

    def __init__(self):
        """Initialize the MessageService."""
        pass

    def extract_user_message(self, params: Dict) -> List[Dict]:
        """
        Extract user messages from request parameters.

        Args:
            params: Request parameters containing messages

        Returns:
            List of user message dictionaries
        """
        if not params or "messages" not in params:
            return []

        user_messages = [
            message for message in params["messages"] if message.get("role") == "user"
        ]

        logger.info(f"Extracted {len(user_messages)} user messages")
        return user_messages

    def build_response_content(
        self, user_message: List[Dict], assistant_message: Dict
    ) -> List[Dict]:
        """
        Build response content from user message and assistant response.

        Args:
            user_message: List of user message dictionaries
            assistant_message: Assistant response dictionary

        Returns:
            List containing user message and assistant response
        """
        if not user_message:
            return [{"role": "assistant", "content": assistant_message}]

        return [user_message[0], {"role": "assistant", "content": assistant_message}]

    def extract_agent_props(self, params: Dict, dynamo_record: Dict) -> Dict:
        """
        Extract agent properties from multiple sources.

        Args:
            params: Request parameters
            dynamo_record: DynamoDB record

        Returns:
            Agent properties dictionary
        """
        agent_props = {}

        # First, try to get from params (original location)
        if isinstance(params, dict):
            agent_props = params.get("agentProps", {})

        # If not found in params, try to get from inputData (enhanced by request handler)
        if not agent_props and "inputData" in dynamo_record:
            try:
                input_data_str = dynamo_record["inputData"].get("S", "{}")
                input_data = json.loads(input_data_str)

                # Check for agentProps in the enhanced inputData
                if "agentProps" in input_data:
                    agent_props = input_data["agentProps"]
                    logger.info(f"Found agentProps in inputData: {agent_props}")

                # Also try to get from original_request if available
                elif (
                    "original_request" in input_data
                    and "agentProps" in input_data["original_request"]
                ):
                    agent_props = input_data["original_request"]["agentProps"]
                    logger.info(f"Found agentProps in original_request: {agent_props}")

            except (json.JSONDecodeError, AttributeError) as e:
                logger.warning(f"Failed to parse inputData from dynamo record: {e}")
                agent_props = {}

        return agent_props

    def extract_user_props(self, params: Dict, dynamo_record: Dict) -> Dict:
        """
        Extract user properties from multiple sources.

        Args:
            params: Request parameters
            dynamo_record: DynamoDB record

        Returns:
            User properties dictionary
        """
        user_props = params.get("userProps", {})

        # If not found in params, try to get from enhanced inputData
        if not user_props and "inputData" in dynamo_record:
            try:
                input_data_str = dynamo_record["inputData"].get("S", "{}")
                input_data = json.loads(input_data_str)

                # Check for userProps in the enhanced inputData
                if "userProps" in input_data:
                    user_props = input_data["userProps"]
                    logger.info("Found userProps in inputData")

                # Also try to get from original_request if available
                elif (
                    "original_request" in input_data
                    and "userProps" in input_data["original_request"]
                ):
                    user_props = input_data["original_request"]["userProps"]
                    logger.info("Found userProps in original_request")

            except (json.JSONDecodeError, AttributeError) as e:
                logger.warning(f"Failed to parse userProps from inputData: {e}")
                user_props = {}

        return user_props

    def extract_custom_identifiers(self, dynamo_record: Dict) -> Dict:
        """
        Extract custom identifiers and other agent item fields from DynamoDB record.

        Args:
            dynamo_record: DynamoDB record

        Returns:
            Dictionary containing extracted agent item fields
        """
        agent_item_data = {
            "custom_identifiers": [],
            "user_id": None,
            "district_id": None,
            "product_code": None,
            "scopes": [],
            "metrics": {},
        }

        # Try to extract from inputData first
        if "inputData" in dynamo_record:
            try:
                input_data_str = dynamo_record["inputData"].get("S", "{}")
                logger.info(f"Raw inputData string: {input_data_str}")

                input_data = json.loads(input_data_str)

                # Extract fields
                agent_item_data["custom_identifiers"] = input_data.get(
                    "customIdentifiers", []
                )
                agent_item_data["user_id"] = input_data.get("userId")
                agent_item_data["district_id"] = input_data.get("districtId")
                agent_item_data["product_code"] = input_data.get("productCode")
                agent_item_data["scopes"] = input_data.get("scopes", [])
                agent_item_data["metrics"] = input_data.get("metrics", {})

                logger.info("=== EXTRACTED AGENTITEM FIELDS ===")
                logger.info(
                    f"Custom Identifiers: {agent_item_data['custom_identifiers']}"
                )
                logger.info(f"User ID: {agent_item_data['user_id']}")
                logger.info(f"District ID: {agent_item_data['district_id']}")
                logger.info(f"Product Code: {agent_item_data['product_code']}")
                logger.info(f"Scopes: {agent_item_data['scopes']}")
                logger.info(f"Metrics: {agent_item_data['metrics']}")

            except (json.JSONDecodeError, AttributeError) as e:
                logger.warning(f"Failed to parse inputData for agentItem fields: {e}")
        else:
            logger.info("No inputData field found in DynamoDB record")

        # Also check for customIdentifiers directly in DynamoDB record
        custom_identifiers = (
            dynamo_record.get("customIdentifiers", []).get("L", [])
            if "customIdentifiers" in dynamo_record
            else []
        )

        if custom_identifiers:
            logger.info("=== PARSING CUSTOM IDENTIFIERS FROM DYNAMO ===")
            parsed_identifiers = []
            for custom_identifier in custom_identifiers:
                key = custom_identifier.get("M", {}).get("key", {}).get("S", "")
                value = custom_identifier.get("M", {}).get("value", {}).get("S", "")
                logger.info(f"Custom Identifier - Key: {key}, Value: {value}")
                parsed_identifiers.append({"key": key, "value": value})
            agent_item_data["custom_identifiers"] = parsed_identifiers

        return agent_item_data

    def validate_message_content(self, message: Dict) -> bool:
        """
        Validate message content structure.

        Args:
            message: Message dictionary to validate

        Returns:
            True if message is valid, False otherwise
        """
        if not isinstance(message, dict):
            return False

        if "role" not in message or "content" not in message:
            return False

        if message["role"] not in ["user", "assistant", "system"]:
            return False

        return True
